"""Per-endpoint usage statistics.

Requests are counted in memory and added to gateway.endpoint_stats every few
seconds, so the database isn't written on every request and counts from all
gateway replicas end up in one place.
"""

import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from psycopg_pool import AsyncConnectionPool

log = logging.getLogger("gateway.stats")

# Known routes -> the template they're counted under. Templates keep the number of
# rows bounded: /api/parcels/123 and /api/parcels/456 are both /api/parcels/{id}.
TEMPLATES: list[tuple[re.Pattern, str | None]] = [
    (re.compile(p), t)
    for p, t in [
        (r"^/health$", None),
        (r"^/admin/stats$", None),
        (r"^/auth/(register|login|me|jwks\.json|users)$", None),
        (r"^/auth/users/\d+$", "/auth/users/{id}"),
        (r"^/api/parcels/(search|at)$", None),
        (r"^/api/parcels/\d+$", "/api/parcels/{id}"),
        (r"^/api/public-land/properties/(search|nearby)$", None),
        (r"^/api/public-land/properties/\d+$", "/api/public-land/properties/{id}"),
        (r"^/api/public-land/land/at$", None),
        (r"^/api/wildlife/(identify|cameras)$", None),
        (r"^/api/wildlife/cameras/\d+$", "/api/wildlife/cameras/{id}"),
        (r"^/api/wildlife/cameras/\d+/photos$", "/api/wildlife/cameras/{id}/photos"),
        (r"^/api/wildlife/photos/\d+$", "/api/wildlife/photos/{id}"),
        (r"^/api/wildlife/photos/\d+/image$", "/api/wildlife/photos/{id}/image"),
    ]
]
# Tile source names come from the client, so they're only kept when the source exists.
TILE = re.compile(r"^/tiles/([A-Za-z0-9_]+)/\d+/\d+/\d+$")
TILEJSON = re.compile(r"^/tiles/([A-Za-z0-9_]+)$")


def endpoint_for(path: str, status: int) -> str:
    """The template a request is counted under."""
    for pattern, template in TEMPLATES:
        if pattern.match(path):
            return template or path
    if status < 400 or status in (401, 403):
        if m := TILE.match(path):
            return f"/tiles/{m.group(1)}/{{z}}/{{x}}/{{y}}"
        if m := TILEJSON.match(path):
            return f"/tiles/{m.group(1)}"
    # Anything else is bucketed by prefix: /api/parcels/*, /tiles/*, /*.
    parts = [p for p in path.split("/") if p]
    if parts[:1] == ["api"] and len(parts) >= 2:
        return f"/api/{parts[1]}/*" if parts[1] in ("parcels", "public-land", "wildlife") else "/api/*"
    if parts[:1] in (["tiles"], ["auth"], ["admin"]):
        return f"/{parts[0]}/*"
    return "/*"


@dataclass
class Counter:
    requests: int = 0
    status_2xx: int = 0
    status_3xx: int = 0
    status_4xx: int = 0
    status_5xx: int = 0
    unauthorized: int = 0
    rate_limited: int = 0
    total_ms: float = 0.0
    max_ms: float = 0.0
    first_seen: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_seen: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def add(self, status: int, ms: float) -> None:
        self.requests += 1
        bucket = f"status_{min(max(status // 100, 2), 5)}xx"
        setattr(self, bucket, getattr(self, bucket) + 1)
        if status in (401, 403):
            self.unauthorized += 1
        elif status == 429:
            self.rate_limited += 1
        self.total_ms += ms
        self.max_ms = max(self.max_ms, ms)
        self.last_seen = datetime.now(timezone.utc)


UPSERT = """
INSERT INTO gateway.endpoint_stats AS s
  (method, endpoint, requests, status_2xx, status_3xx, status_4xx, status_5xx, unauthorized,
   rate_limited, total_ms, max_ms, first_seen, last_seen)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (method, endpoint) DO UPDATE SET
  requests     = s.requests + excluded.requests,
  status_2xx   = s.status_2xx + excluded.status_2xx,
  status_3xx   = s.status_3xx + excluded.status_3xx,
  status_4xx   = s.status_4xx + excluded.status_4xx,
  status_5xx   = s.status_5xx + excluded.status_5xx,
  unauthorized = s.unauthorized + excluded.unauthorized,
  rate_limited = s.rate_limited + excluded.rate_limited,
  total_ms     = s.total_ms + excluded.total_ms,
  max_ms       = greatest(s.max_ms, excluded.max_ms),
  first_seen   = least(s.first_seen, excluded.first_seen),
  last_seen    = greatest(s.last_seen, excluded.last_seen)
"""


class StatsRecorder:
    def __init__(self) -> None:
        self._pending: dict[tuple[str, str], Counter] = {}
        self._lock = asyncio.Lock()

    def record(self, method: str, path: str, status: int, ms: float) -> None:
        key = (method, endpoint_for(path, status))
        counter = self._pending.get(key)
        if counter is None:
            counter = self._pending[key] = Counter()
        counter.add(status, ms)

    async def flush(self, pool: AsyncConnectionPool) -> None:
        async with self._lock:
            pending, self._pending = self._pending, {}
            if not pending:
                return
            rows = [
                (method, endpoint, c.requests, c.status_2xx, c.status_3xx, c.status_4xx, c.status_5xx,
                 c.unauthorized, c.rate_limited, c.total_ms, c.max_ms, c.first_seen, c.last_seen)
                for (method, endpoint), c in pending.items()
            ]
            try:
                async with pool.connection() as conn:
                    async with conn.cursor() as cur:
                        await cur.executemany(UPSERT, rows)
            except Exception:
                # Put the counts back so the next flush retries them.
                log.exception("stats flush failed; will retry")
                for key, c in pending.items():
                    if key in self._pending:
                        merged = self._pending[key]
                        for f in ("requests", "status_2xx", "status_3xx", "status_4xx", "status_5xx",
                                  "unauthorized", "rate_limited", "total_ms"):
                            setattr(merged, f, getattr(merged, f) + getattr(c, f))
                        merged.max_ms = max(merged.max_ms, c.max_ms)
                        merged.first_seen = min(merged.first_seen, c.first_seen)
                    else:
                        self._pending[key] = c

    async def run(self, pool: AsyncConnectionPool, interval: float) -> None:
        while True:
            await asyncio.sleep(interval)
            await self.flush(pool)

    def clear(self) -> None:
        self._pending.clear()
