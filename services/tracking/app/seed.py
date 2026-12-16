"""Fills an empty tracking database with made-up vehicles, trips and GPS positions.

Seed the CRM first (`python -m app.cli seed-demo` in the crm container); trips are
made for the CRM's jobs, so this logs in to the CRM to read them:

    docker compose exec tracking python -m app.seed you@example.com

No table gets more than MAX_ROWS rows.
"""

import argparse
import getpass
import math
import random
import sys
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .crm_client import CRM_URL
from .db import SessionLocal
from .models import LocationPing, Trip, TripStatus, Vehicle

MAX_ROWS = 100

# The yard the trucks leave from (Williston, VT).
YARD = (44.4417, -73.0921)
VEHICLES = [
    ("Truck 1 - F-350 plow", "DLW 101"),
    ("Truck 2 - F-350 plow", "DLW 102"),
    ("Truck 3 - Silverado 2500", "DLW 103"),
    ("Skid steer trailer rig", "DLW 104"),
    ("Dump truck", "DLW 105"),
]
JOB_TO_TRIP = {
    "completed": TripStatus.arrived,
    "in_progress": TripStatus.arrived,
    "scheduled": TripStatus.planned,
    "cancelled": TripStatus.cancelled,
}


class SeedError(Exception):
    pass


def _parse(ts: str | None) -> datetime | None:
    return datetime.fromisoformat(ts) if ts else None


def fetch_jobs(email: str, password: str) -> list[dict]:
    """The CRM's newest jobs (at most MAX_ROWS), each with its site."""
    with httpx.Client(base_url=CRM_URL, timeout=10) as crm:
        r = crm.post("/auth/login", json={"email": email, "password": password})
        if r.status_code != 200:
            raise SeedError(f"CRM login failed (HTTP {r.status_code})")
        crm.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        try:
            jobs = crm.get("/jobs", params={"limit": MAX_ROWS}).raise_for_status()
            result = []
            for job in jobs.json():
                site = crm.get(f"/jobs/{job['id']}/site").raise_for_status().json()
                result.append(job | {"site": site})
            return result
        finally:
            crm.post("/auth/logout")


def _heading(a: tuple[float, float], b: tuple[float, float]) -> float:
    dy, dx = b[0] - a[0], (b[1] - a[1]) * math.cos(math.radians(a[0]))
    return round(math.degrees(math.atan2(dx, dy)) % 360, 1)


def _route(
    rng: random.Random,
    start: tuple[float, float],
    end: tuple[float, float],
    leave: datetime,
    arrive: datetime,
    points: int,
    upto: float = 1.0,
) -> list[tuple[float, float, datetime, float, float]]:
    """Positions along a slightly wobbly line from start to end."""
    out = []
    head = _heading(start, end)
    for i in range(1, points + 1):
        f = upto * i / points
        lat = start[0] + (end[0] - start[0]) * f + rng.uniform(-0.002, 0.002)
        lon = start[1] + (end[1] - start[1]) * f + rng.uniform(-0.002, 0.002)
        at = leave + (arrive - leave) * f
        speed = 0.0 if f >= 1 else round(rng.uniform(35, 80), 1)
        out.append((round(lat, 6), round(lon, 6), at, speed, head))
    return out


def seed(db: Session, jobs: list[dict], random_seed: int | None = None) -> dict:
    if db.scalar(select(func.count()).select_from(Vehicle)):
        raise SeedError("The tracking database already has vehicles.")
    if not jobs:
        raise SeedError("The CRM has no jobs. Run the CRM seed-demo command first.")
    rng = random.Random(random_seed)
    now = datetime.now(UTC)

    vehicles = [Vehicle(name=n, license_plate=p) for n, p in VEHICLES]
    db.add_all(vehicles)
    db.flush()

    jobs = sorted(jobs[:MAX_ROWS], key=lambda j: _parse(j["scheduled_at"]) or now)
    trips: list[tuple[Trip, dict]] = []
    busy: set[int] = set()  # vehicles already en route
    for i, job in enumerate(jobs):
        site = job["site"]
        vehicle = vehicles[i % len(vehicles)]
        status = JOB_TO_TRIP[job["status"]]
        start = _parse(job["started_at"]) or _parse(job["scheduled_at"]) or now
        drive = timedelta(minutes=rng.randint(8, 35))
        started = arrived = None
        if status == TripStatus.arrived:
            started, arrived = start - drive, start
        elif (
            status == TripStatus.planned
            and vehicle.id not in busy
            and (start - now < timedelta(hours=8))
        ):
            # The next job for this truck: it is on the way now.
            status, started = TripStatus.en_route, now - drive / 2
            busy.add(vehicle.id)
        trip = Trip(
            vehicle_id=vehicle.id,
            job_id=job["id"],
            property_id=site["property_id"],
            customer_id=site["customer_id"],
            dest_street=site["street"],
            dest_street2=site["street2"],
            dest_city=site["city"],
            dest_state=site["state"],
            dest_postal_code=site["postal_code"],
            dest_latitude=site["latitude"],
            dest_longitude=site["longitude"],
            status=status,
            started_at=started,
            arrived_at=arrived,
            created_at=_parse(job["created_at"]),
        )
        db.add(trip)
        trips.append((trip, job))
    db.flush()

    # GPS positions: trucks on the way now first, then the newest finished trips.
    pings: list[LocationPing] = []
    order = [t for t in trips if t[0].status == TripStatus.en_route]
    order += sorted(
        (t for t in trips if t[0].status == TripStatus.arrived),
        key=lambda t: t[0].arrived_at,
        reverse=True,
    )
    for trip, _ in order:
        dest = (trip.dest_latitude, trip.dest_longitude)
        if dest[0] is None:
            continue
        if trip.status == TripStatus.en_route:
            leave, arrive = (
                trip.started_at,
                trip.started_at + 2 * (now - trip.started_at),
            )
            route = _route(rng, YARD, dest, leave, arrive, 6, upto=0.5)
        else:
            route = _route(rng, YARD, dest, trip.started_at, trip.arrived_at, 4)
        if len(pings) + len(route) > MAX_ROWS:
            break
        pings += [
            LocationPing(
                vehicle_id=trip.vehicle_id,
                trip_id=trip.id,
                latitude=lat,
                longitude=lon,
                speed_kph=speed,
                heading_deg=head,
                recorded_at=at,
                received_at=at + timedelta(seconds=rng.randint(1, 5)),
            )
            for lat, lon, at, speed, head in route
        ]
    db.add_all(pings)
    db.flush()
    return {
        model.__tablename__: db.scalar(select(func.count()).select_from(model))
        for model in (Vehicle, Trip, LocationPing)
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m app.seed",
        description="Add made-up vehicles, trips and GPS positions for the CRM's "
        "jobs. At most 100 rows per table. Refuses if there are vehicles already.",
    )
    parser.add_argument("email", help="A CRM login, used to read the jobs")
    parser.add_argument("--password-stdin", action="store_true")
    parser.add_argument("--random-seed", type=int)
    args = parser.parse_args()
    password = (
        sys.stdin.readline().rstrip("\n")
        if args.password_stdin
        else getpass.getpass("CRM password: ")
    )
    try:
        jobs = fetch_jobs(args.email, password)
        with SessionLocal() as db:
            counts = seed(db, jobs, args.random_seed)
            db.commit()
    except (SeedError, httpx.HTTPError) as exc:
        sys.exit(str(exc))
    print("Added demo data. Rows per table now:")
    for table, count in counts.items():
        print(f"  {table:<16} {count}")


if __name__ == "__main__":
    main()
