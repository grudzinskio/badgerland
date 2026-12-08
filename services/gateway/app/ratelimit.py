"""Rate limiting: token buckets kept in memory.

Limits protect the server (and the AWS bill: data transfer and CPU) from one
user, one IP or everyone together sending far more than the map needs. Each
gateway worker keeps its own buckets, so with N workers a client can get up to
N times a limit; fine for this purpose.
"""

import os
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    name: str
    per_minute: float     # sustained rate
    burst: float          # bucket size: how many at once

    def scaled(self, factor: float) -> "Rule":
        return Rule(self.name, self.per_minute * factor, self.burst * factor)


# Defaults, sized from what the map actually does: a screen of map loads ~60 tiles
# (5 layers x ~12), panning and zooming keep loading more; searches are occasional.
RULES = {
    "tiles": Rule("tiles", per_minute=1200, burst=400),          # per user
    "api": Rule("api", per_minute=120, burst=40),                # per user: search, lookups, admin
    "global": Rule("global", per_minute=6000, burst=2000),       # all users' API + tile requests together
    "login-ip": Rule("login-ip", per_minute=30, burst=30),       # per IP (a classroom shares one)
    "login-account": Rule("login-account", per_minute=5, burst=5),  # per account: stops password guessing
    "register-ip": Rule("register-ip", per_minute=20 / 60, burst=20),  # per IP: 20 accounts an hour
    "auth-other": Rule("auth-other", per_minute=120, burst=60),  # per IP: /auth/me, JWKS, admin user calls
    "photos": Rule("photos", per_minute=6, burst=10),            # per user: trail-cam photos (~$0.001 each)
    "photos-global": Rule("photos-global", per_minute=30, burst=30),  # all users' photos together
}


class RateLimiter:
    def __init__(self, scale: float = 1.0, enabled: bool = True) -> None:
        self.enabled = enabled
        self.rules = {k: r.scaled(scale) for k, r in RULES.items()}
        self._buckets: dict[tuple[str, str], tuple[float, float]] = {}  # (rule, key) -> (tokens, updated)
        self._hits = 0

    @classmethod
    def from_env(cls) -> "RateLimiter":
        return cls(
            scale=float(os.environ.get("RATE_LIMIT_SCALE", "1")),
            enabled=os.environ.get("RATE_LIMIT_ENABLED", "true").lower() not in ("0", "false", "no"),
        )

    def hit(self, rule_name: str, key: str) -> float:
        """Take one token. Returns 0 if allowed, else seconds until a token is available."""
        if not self.enabled:
            return 0.0
        rule = self.rules[rule_name]
        now = time.monotonic()
        tokens, updated = self._buckets.get((rule_name, key), (rule.burst, now))
        tokens = min(rule.burst, tokens + (now - updated) * rule.per_minute / 60)
        if tokens >= 1:
            self._buckets[(rule_name, key)] = (tokens - 1, now)
            self._maybe_prune(now)
            return 0.0
        self._buckets[(rule_name, key)] = (tokens, now)
        return (1 - tokens) * 60 / rule.per_minute

    def _maybe_prune(self, now: float) -> None:
        # Drop buckets idle for 10+ minutes (they'd be full again anyway) so memory stays bounded.
        self._hits += 1
        if self._hits % 10_000 == 0:
            self._buckets = {k: v for k, v in self._buckets.items() if now - v[1] < 600}
