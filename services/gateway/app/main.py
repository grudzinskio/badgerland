"""BadgerLand API gateway: the single entry point for the web app.

- Routes /auth/*, /api/parcels/*, /api/public-land/*, /api/wildlife/* and /tiles/* to the services.
- Requires a valid JWT (from the auth service) for the APIs and tiles.
- Rate-limits per user, per IP and overall, so nobody can run up the server's load or bill.
- Records usage statistics for every endpoint; admins read them at GET /admin/stats.

Run locally with `docker compose up -d gateway`; http://localhost:8080.
"""

import asyncio
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .ratelimit import RateLimiter
from .stats import StatsRecorder
from .tokens import InvalidToken, TokenVerifier

logging.basicConfig(level=logging.INFO)

# Request bodies are small JSON; refuse anything bigger. Photo uploads to the wildlife
# service get their own, larger limit (Rekognition takes up to 5 MB).
MAX_BODY_BYTES = int(os.environ.get("MAX_BODY_BYTES", str(64 * 1024)))
PHOTO_MAX_BYTES = int(os.environ.get("PHOTO_MAX_BYTES", str(5 * 1024 * 1024)))

# Wildlife routes that take a photo; each one is a paid Rekognition call.
PHOTO_UPLOAD = re.compile(r"^(identify|cameras/\d+/photos)$")

# Headers that describe one hop, not the message; never forwarded.
HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
    "transfer-encoding", "upgrade", "host", "content-length",
}


def upstreams() -> dict[str, str]:
    return {
        "auth": os.environ.get("AUTH_URL", "http://auth:8000").rstrip("/"),
        "parcel": os.environ.get("PARCEL_URL", "http://parcel:8000").rstrip("/"),
        "public-land": os.environ.get("PUBLIC_LAND_URL", "http://public-land:8000").rstrip("/"),
        "wildlife": os.environ.get("WILDLIFE_URL", "http://wildlife:8000").rstrip("/"),
        "tiles": os.environ.get("TILES_URL", "http://martin:3000").rstrip("/"),
    }


def create_app(transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    """`transport` lets tests replace the upstream services with fakes."""
    targets = upstreams()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        http = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(30, connect=5),
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
        )
        pool = AsyncConnectionPool(
            conninfo=os.environ["DATABASE_URL"],
            min_size=1,
            max_size=4,
            kwargs={"row_factory": dict_row, "autocommit": True},
            open=False,
        )
        await pool.open(wait=True, timeout=30)
        verifier = TokenVerifier(http, f"{targets['auth']}/auth/jwks.json")
        await verifier.refresh()  # fine if auth isn't up yet: retried on the first token
        recorder = StatsRecorder()
        flusher = asyncio.create_task(recorder.run(pool, float(os.environ.get("STATS_FLUSH_SECONDS", "5"))))
        app.state.http, app.state.pool, app.state.verifier, app.state.stats = http, pool, verifier, recorder
        app.state.limiter = RateLimiter.from_env()
        try:
            yield
        finally:
            flusher.cancel()
            await recorder.flush(pool)
            await pool.close()
            await http.aclose()

    app = FastAPI(
        title="BadgerLand API gateway",
        version="0.1.0",
        description=(
            "Single entry point. Get a token from `POST /auth/login`, then send it as "
            "`Authorization: Bearer <token>` to `/api/...` and `/tiles/...`."
        ),
        lifespan=lifespan,
    )

    # ---- usage statistics ---------------------------------------------------------

    @app.middleware("http")
    async def record_usage(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        if request.method != "OPTIONS":  # CORS preflights aren't API calls
            ms = (time.perf_counter() - start) * 1000
            request.app.state.stats.record(request.method, request.url.path, response.status_code, ms)
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()],
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    # ---- rate limiting ----------------------------------------------------------------

    # Behind a reverse proxy (Caddy in production) the client's address is the last
    # X-Forwarded-For entry that proxy added; TRUSTED_PROXY_HOPS says how many there are.
    # Entries further left were sent by the client and can't be trusted.
    proxy_hops = int(os.environ.get("TRUSTED_PROXY_HOPS", "0"))

    def client_ip(request: Request) -> str:
        if proxy_hops > 0:
            forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
            if len(forwarded) >= proxy_hops:
                return forwarded[-proxy_hops]
        return request.client.host if request.client else "unknown"

    def limit(request: Request, *checks: tuple[str, str]) -> None:
        """Raise 429 if any (rule, key) is over its limit. Every check takes a token."""
        limiter: RateLimiter = request.app.state.limiter
        wait = max(limiter.hit(rule, key) for rule, key in checks)
        if wait > 0:
            retry = max(1, round(wait))
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"Too many requests; try again in {retry} s",
                {"Retry-After": str(retry)},
            )

    # ---- access control -------------------------------------------------------------

    async def claims(request: Request) -> dict[str, Any]:
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token", {"WWW-Authenticate": "Bearer"})
        try:
            return await request.app.state.verifier.verify(token.strip())
        except InvalidToken as exc:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc), {"WWW-Authenticate": "Bearer"})

    Claims = Annotated[dict[str, Any], Depends(claims)]

    async def admin_claims(c: Claims) -> dict[str, Any]:
        if c.get("role") != "admin":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin role required")
        return c

    AdminClaims = Annotated[dict[str, Any], Depends(admin_claims)]

    # ---- proxying ---------------------------------------------------------------------

    async def proxy(
        request: Request,
        upstream: str,
        path: str,
        user: dict[str, Any] | None,
        forward_authorization: bool = False,
        max_body: int = MAX_BODY_BYTES,
    ) -> Response:
        headers = {
            k: v
            for k, v in request.headers.items()
            if k not in HOP_BY_HOP
            and k not in ("authorization", "cookie", "origin")
            and not k.startswith("x-user-")  # only the gateway may set these
        }
        if forward_authorization and "authorization" in request.headers:
            headers["authorization"] = request.headers["authorization"]
        # Pass the body through still compressed, so only ask for what the client accepts.
        headers["accept-encoding"] = request.headers.get("accept-encoding", "identity")
        if user:
            headers.update({"x-user-id": user["sub"], "x-user-email": user.get("email", ""), "x-user-role": user.get("role", "")})

        if int(request.headers.get("content-length") or 0) > max_body:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Request body too large")
        body = await request.body()
        if len(body) > max_body:  # sent without a Content-Length
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Request body too large")
        url = f"{targets[upstream]}{path}"
        if request.url.query:
            url += f"?{request.url.query}"
        http: httpx.AsyncClient = request.app.state.http
        upstream_request = http.build_request(request.method, url, headers=headers, content=body)
        try:
            res = await http.send(upstream_request, stream=True)
            try:
                body = b"".join([chunk async for chunk in res.aiter_raw()])
            finally:
                await res.aclose()
        except httpx.TimeoutException:
            raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, f"{upstream} service timed out")
        except httpx.TransportError:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"{upstream} service unavailable")

        out_headers = {
            k: v
            for k, v in res.headers.items()
            if k.lower() not in HOP_BY_HOP and not k.lower().startswith("access-control-")
        }
        return Response(content=body, status_code=res.status_code, headers=out_headers)

    methods = ["GET", "POST", "PATCH", "DELETE"]

    @app.api_route("/auth/{path:path}", methods=methods, tags=["auth"], include_in_schema=False)
    async def auth_routes(request: Request, path: str):
        # Public: register, login and the JWKS. The auth service checks tokens itself
        # for /auth/me and its admin endpoints, so the token is passed through.
        ip = client_ip(request)
        if request.method == "POST" and path == "login":
            try:
                account = str(json.loads(await request.body()).get("email", "")).strip().lower()
            except (ValueError, AttributeError):
                account = ""
            limit(request, ("login-ip", ip), ("login-account", account or ip))
        elif request.method == "POST" and path == "register":
            limit(request, ("register-ip", ip))
        else:
            limit(request, ("auth-other", ip))
        return await proxy(request, "auth", f"/auth/{path}", None, forward_authorization=True)

    @app.api_route("/api/parcels/{path:path}", methods=methods, tags=["parcels"], include_in_schema=False)
    async def parcel_routes(request: Request, path: str, user: Claims):
        limit(request, ("api", user["sub"]), ("global", "all"))
        return await proxy(request, "parcel", f"/parcels/{path}", user)

    @app.api_route("/api/public-land/{path:path}", methods=methods, tags=["public-land"], include_in_schema=False)
    async def public_land_routes(request: Request, path: str, user: Claims):
        limit(request, ("api", user["sub"]), ("global", "all"))
        return await proxy(request, "public-land", f"/{path}", user)

    @app.api_route("/api/wildlife/{path:path}", methods=methods, tags=["wildlife"], include_in_schema=False)
    async def wildlife_routes(request: Request, path: str, user: Claims):
        # Each photo is a paid Rekognition call, so uploads have their own, tighter limits;
        # the cameras and saved photos are ordinary API calls.
        if request.method == "POST" and PHOTO_UPLOAD.match(path):
            limit(request, ("photos", user["sub"]), ("photos-global", "all"))
            return await proxy(request, "wildlife", f"/{path}", user, max_body=PHOTO_MAX_BYTES)
        limit(request, ("api", user["sub"]), ("global", "all"))
        return await proxy(request, "wildlife", f"/{path}", user)

    @app.get("/tiles/{path:path}", tags=["tiles"], include_in_schema=False)
    async def tile_routes(request: Request, path: str, user: Claims):
        limit(request, ("tiles", user["sub"]), ("global", "all"))
        return await proxy(request, "tiles", f"/{path}", user)

    # ---- the gateway's own endpoints ----------------------------------------------------

    @app.get("/health", tags=["ops"])
    async def health(request: Request):
        try:
            async with request.app.state.pool.connection(timeout=2) as conn:
                await conn.execute("SELECT 1")
        except Exception:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "database unavailable")
        return {"status": "ok", "database": "ok"}

    @app.get("/admin/stats", tags=["admin"])
    async def admin_stats(request: Request, admin: AdminClaims):
        """Usage per endpoint since the last reset, across all gateway replicas (admin only)."""
        limit(request, ("api", admin["sub"]))
        await request.app.state.stats.flush(request.app.state.pool)
        async with request.app.state.pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT method, endpoint, requests, status_2xx, status_3xx, status_4xx, status_5xx, unauthorized,
                       rate_limited,
                       round((total_ms / nullif(requests, 0))::numeric, 2)::float AS avg_ms,
                       round(max_ms::numeric, 2)::float AS max_ms, first_seen, last_seen
                FROM gateway.endpoint_stats
                ORDER BY requests DESC, endpoint, method
                """
            )
            rows = await cur.fetchall()
        total = sum(r["requests"] for r in rows)
        return {
            "generated_at": datetime.now(timezone.utc),
            "since": min((r["first_seen"] for r in rows), default=None),
            "total_requests": total,
            "endpoints": rows,
        }

    @app.delete("/admin/stats", status_code=status.HTTP_204_NO_CONTENT, tags=["admin"])
    async def reset_stats(request: Request, _: AdminClaims):
        """Clear the statistics, e.g. before a load test (admin only)."""
        request.app.state.stats.clear()
        async with request.app.state.pool.connection() as conn:
            await conn.execute("TRUNCATE gateway.endpoint_stats")

    return app


app = create_app()
