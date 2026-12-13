"""The real offline time-zone lookup (no network): launch cities and the open ocean."""

import asyncio

import pytest

from app.integrations.timezones import OfflineTimeZones


@pytest.mark.parametrize(
    ("lat", "lon", "zone"),
    [
        (22.5726, 88.3639, "Asia/Kolkata"),  # Kolkata
        (26.9124, 75.7873, "Asia/Kolkata"),  # Jaipur
        (1.3521, 103.8198, "Asia/Singapore"),  # Singapore
    ],
)
def test_launch_destinations(lat: float, lon: float, zone: str) -> None:
    assert asyncio.run(OfflineTimeZones().at(lat=lat, lon=lon)) == zone


def test_open_ocean_gets_a_nautical_zone_not_a_city() -> None:
    zone = asyncio.run(OfflineTimeZones().at(lat=0.0, lon=-30.0))

    assert zone is not None and zone.startswith("Etc/")
