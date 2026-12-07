"""BadgerLand auth service: accounts, login, and RS256-signed JWT access tokens.

Other components verify tokens with the public keys at /auth/jwks.json; only this
service holds the private key. Run locally with `docker compose up -d auth`.
"""

import asyncio
import os
import time
from contextlib import asynccontextmanager
from typing import Annotated, Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg import errors
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .keys import ALGORITHM, KeySet, load_or_create_keys
from .models import Credentials, Health, LoginRequest, RoleUpdate, Token, User

ISSUER = "badgerland-auth"
AUDIENCE = "badgerland"
TOKEN_TTL_SECONDS = int(os.environ.get("TOKEN_TTL_MINUTES", "720")) * 60
# Set ALLOW_REGISTRATION=false to stop new sign-ups (e.g. on a public server once
# everyone who needs an account has one). Admins can still be made with app.manage.
ALLOW_REGISTRATION = os.environ.get("ALLOW_REGISTRATION", "true").lower() not in ("0", "false", "no")

hasher = PasswordHasher()  # argon2id with the library's recommended parameters
# Each argon2 hash or check takes ~64 MB of memory and a CPU core for a moment. Let only
# a couple run at once, so a burst of sign-ins (or someone flooding /auth/login) waits
# in line instead of exhausting a small server's memory.
HASH_SLOTS = asyncio.Semaphore(int(os.environ.get("HASH_CONCURRENCY", "2")))


async def run_hasher(fn, *args):
    async with HASH_SLOTS:
        return await asyncio.to_thread(fn, *args)

# Verified against when the email is unknown, so a login takes as long either way
# and response time doesn't reveal which emails have accounts.
DUMMY_HASH = hasher.hash("not-a-real-password")

USER_COLUMNS = "id, email, role, created_at, last_login_at"


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool = AsyncConnectionPool(
        conninfo=os.environ["DATABASE_URL"],
        min_size=1,
        max_size=int(os.environ.get("DB_POOL_MAX", "10")),
        kwargs={"row_factory": dict_row, "autocommit": True},
        open=False,
    )
    await pool.open(wait=True, timeout=30)
    async with pool.connection() as conn:
        app.state.keys = await load_or_create_keys(conn)
    app.state.pool = pool
    try:
        yield
    finally:
        await pool.close()


app = FastAPI(
    title="BadgerLand auth service",
    version="0.1.0",
    description="Accounts and JWT access tokens (RS256). Send tokens as `Authorization: Bearer <token>`.",
    lifespan=lifespan,
)


def pool(request: Request) -> AsyncConnectionPool:
    return request.app.state.pool


def keys(request: Request) -> KeySet:
    return request.app.state.keys


def issue_token(keyset: KeySet, user: dict[str, Any]) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": str(user["id"]),
        "email": user["email"],
        "role": user["role"],
        "iat": now,
        "exp": now + TOKEN_TTL_SECONDS,
    }
    return jwt.encode(claims, keyset.signing.private_key, algorithm=ALGORITHM, headers={"kid": keyset.signing.kid})


def unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=detail, headers={"WWW-Authenticate": "Bearer"})


bearer = HTTPBearer(auto_error=False)


def token_claims(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
) -> dict[str, Any]:
    if credentials is None:
        raise unauthorized("Missing bearer token")
    token = credentials.credentials
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        key = keys(request).public_key(kid) if kid else None
        if key is None:
            raise unauthorized("Unknown signing key")
        return jwt.decode(token, key, algorithms=[ALGORITHM], audience=AUDIENCE, issuer=ISSUER)
    except jwt.ExpiredSignatureError:
        raise unauthorized("Token expired")
    except jwt.PyJWTError:
        raise unauthorized("Invalid token")


Claims = Annotated[dict[str, Any], Depends(token_claims)]


def require_admin(claims: Claims) -> dict[str, Any]:
    if claims.get("role") != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return claims


AdminClaims = Annotated[dict[str, Any], Depends(require_admin)]


@app.get("/health", response_model=Health, tags=["ops"])
async def health(request: Request):
    try:
        async with pool(request).connection(timeout=2) as conn:
            await conn.execute("SELECT 1")
    except Exception:
        raise HTTPException(status_code=503, detail="database unavailable")
    return Health(status="ok", database="ok")


@app.get("/auth/jwks.json", tags=["tokens"])
async def jwks(request: Request):
    """Public keys for verifying access tokens (JSON Web Key Set)."""
    return {"keys": keys(request).public_jwks}


@app.post("/auth/register", response_model=User, status_code=status.HTTP_201_CREATED, tags=["accounts"])
async def register(request: Request, body: Credentials):
    if not ALLOW_REGISTRATION:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Sign-ups are closed")
    password_hash = await run_hasher(hasher.hash, body.password)
    try:
        async with pool(request).connection() as conn:
            cur = await conn.execute(
                f"INSERT INTO auth.users (email, password_hash) VALUES (%s, %s) RETURNING {USER_COLUMNS}",
                (body.email, password_hash),
            )
            return await cur.fetchone()
    except errors.UniqueViolation:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="An account with that email already exists")


@app.post("/auth/login", response_model=Token, tags=["accounts"])
async def login(request: Request, body: LoginRequest):
    async with pool(request).connection() as conn:
        cur = await conn.execute(
            f"SELECT {USER_COLUMNS}, password_hash FROM auth.users WHERE lower(email) = lower(%s)", (body.email,)
        )
        user = await cur.fetchone()
        try:
            await run_hasher(hasher.verify, user["password_hash"] if user else DUMMY_HASH, body.password)
        except (VerificationError, InvalidHashError):
            user = None
        if user is None:
            raise unauthorized("Invalid email or password")

        updates = "last_login_at = now()"
        params: list[Any] = []
        if hasher.check_needs_rehash(user["password_hash"]):
            updates += ", password_hash = %s"
            params.append(await run_hasher(hasher.hash, body.password))
        cur = await conn.execute(
            f"UPDATE auth.users SET {updates} WHERE id = %s RETURNING {USER_COLUMNS}", (*params, user["id"])
        )
        user = await cur.fetchone()

    return Token(access_token=issue_token(keys(request), user), expires_in=TOKEN_TTL_SECONDS, user=user)


@app.get("/auth/me", response_model=User, tags=["accounts"])
async def me(request: Request, claims: Claims):
    async with pool(request).connection() as conn:
        cur = await conn.execute(f"SELECT {USER_COLUMNS} FROM auth.users WHERE id = %s", (int(claims["sub"]),))
        user = await cur.fetchone()
    if user is None:
        raise unauthorized("Account no longer exists")
    return user


@app.get("/auth/users", response_model=list[User], tags=["admin"])
async def list_users(request: Request, _: AdminClaims):
    async with pool(request).connection() as conn:
        cur = await conn.execute(f"SELECT {USER_COLUMNS} FROM auth.users ORDER BY id")
        return await cur.fetchall()


@app.patch("/auth/users/{user_id}", response_model=User, tags=["admin"])
async def set_role(request: Request, user_id: int, body: RoleUpdate, claims: AdminClaims):
    """Change a user's role. Takes effect at their next login (tokens carry the role)."""
    if str(user_id) == claims["sub"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="You can't change your own role")
    async with pool(request).connection() as conn:
        cur = await conn.execute(
            f"UPDATE auth.users SET role = %s WHERE id = %s RETURNING {USER_COLUMNS}", (body.role, user_id)
        )
        user = await cur.fetchone()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    return user
