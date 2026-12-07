"""Load test for BadgerLand Map, run with Locust (https://locust.io).

The simulated users share one sign-in (a real user signs in once and keeps the token
for 12 hours, so sign-ins are rare; argon2 hashing makes them deliberately slow and
the gateway limits them). Each user then uses the map the way a person does: mostly
loading vector tiles while panning around a town, sometimes searching owners,
clicking a parcel or looking for public land nearby, with a pause between actions.
The load steps up in stages (LOAD_STAGES users, STAGE_SECONDS each) so latency can
be compared at each level. See loadtest/README.md for how to run it.

Environment:
  LOADTEST_EMAIL, LOADTEST_PASSWORD   account the users sign in with (required)
  LOAD_STAGES     comma-separated user counts, default 10,25,50,100
  STAGE_SECONDS   seconds per stage, default 120
"""

import math
import os
import random

from gevent.lock import Semaphore
from locust import HttpUser, LoadTestShape, between, task

EMAIL = os.environ.get("LOADTEST_EMAIL", "")
PASSWORD = os.environ.get("LOADTEST_PASSWORD", "")

# Towns across the state (lon, lat); users browse around one of them.
TOWNS = [
    (-89.40, 43.07), (-87.91, 43.04), (-88.02, 44.51), (-89.63, 44.96), (-91.50, 44.81),
    (-91.24, 43.80), (-89.41, 45.64), (-89.57, 44.52), (-92.10, 46.72), (-88.42, 44.26),
    (-89.24, 45.92), (-91.48, 46.01), (-88.55, 43.52), (-90.50, 45.17), (-88.76, 45.47),
]
OWNER_QUERIES = [
    "smith", "johnson", "miller", "anderson", "schmidt", "mueller", "olson", "nelson",
    "peterson", "wagner", "becker", "hansen", "schultz", "larson", "meyer", "jensen",
    "state of wisconsin", "county", "farms llc", "trust",
]
ACTIVITIES = ["hunting", "fishing", "trapping", ""]

_token: str | None = None
_token_lock = Semaphore()


def shared_token(client) -> str:
    """Sign in once per Locust process; every simulated user reuses the token."""
    global _token
    with _token_lock:
        if _token is None:
            r = client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD}, name="/auth/login")
            r.raise_for_status()
            _token = r.json()["access_token"]
    return _token


def tile_for(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 2 ** z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return x, y


class MapUser(HttpUser):
    wait_time = between(1, 3)

    def on_start(self) -> None:
        if not EMAIL or not PASSWORD:
            raise RuntimeError("Set LOADTEST_EMAIL and LOADTEST_PASSWORD")
        self.client.headers["Authorization"] = f"Bearer {shared_token(self.client)}"
        self.town = random.choice(TOWNS)

    def spot(self) -> tuple[float, float]:
        lon, lat = self.town
        return lon + random.uniform(-0.08, 0.08), lat + random.uniform(-0.06, 0.06)

    @task(10)
    def view_map(self) -> None:
        """One screen of map at parcel zoom: a 3x2 block of tiles from each layer."""
        lon, lat = self.spot()
        z = random.choice([14, 15, 16])
        x0, y0 = tile_for(lon, lat, z)
        for source in ("parcels", "parcel_labels", "dnr_public_land"):
            for dx in (-1, 0, 1):
                for dy in (0, 1):
                    self.client.get(f"/tiles/{source}/{z}/{x0 + dx}/{y0 + dy}", name=f"/tiles/{source}/{{z}}/{{x}}/{{y}}")

    @task(3)
    def search_owner(self) -> None:
        self.client.get("/api/parcels/search", params={"q": random.choice(OWNER_QUERIES)}, name="/api/parcels/search")

    @task(3)
    def click_parcel(self) -> None:
        lon, lat = self.spot()
        self.client.get("/api/parcels/at", params={"lon": lon, "lat": lat}, name="/api/parcels/at")

    @task(1)
    def land_at(self) -> None:
        lon, lat = self.spot()
        self.client.get("/api/public-land/land/at", params={"lon": lon, "lat": lat}, name="/api/public-land/land/at")

    @task(1)
    def nearby(self) -> None:
        lon, lat = self.spot()
        params = {"lon": lon, "lat": lat, "radius_km": random.choice([8, 16, 40])}
        if activity := random.choice(ACTIVITIES):
            params["activity"] = activity
        self.client.get("/api/public-land/properties/nearby", params=params, name="/api/public-land/properties/nearby")


class Stages(LoadTestShape):
    """Step load: each user count in LOAD_STAGES for STAGE_SECONDS, then stop."""

    stages = [int(s) for s in os.environ.get("LOAD_STAGES", "10,25,50,100").split(",")]
    seconds = int(os.environ.get("STAGE_SECONDS", "120"))

    def tick(self):
        i = int(self.get_run_time() // self.seconds)
        if i >= len(self.stages):
            return None
        return self.stages[i], max(5, self.stages[i] // 5)
