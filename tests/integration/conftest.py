"""Fixtures for the Home Assistant integration tests.

These run against a real Home Assistant instance in memory, which is the only
way to catch the things hassfest cannot: a config-flow schema that will not
build, an entity that raises during setup, a coordinator that never finishes
its first refresh.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Without this, Home Assistant refuses to load custom_components in tests."""
    return


NO_PAYLOAD = {
    "zone": "NO1",
    "region": "Østlandet",
    "series": [
        {
            "start": "2026-08-26T00:00:00+02:00",
            "end": "2026-08-26T01:00:00+02:00",
            "hour": 0,
            "spot_ore_ex_vat": 100.0,
            "price_ore": 125.0,
            "price_after_support_ore": 90.0,
            "support_ore": 35.0,
            "tomorrow": False,
        },
        {
            "start": "2026-08-26T01:00:00+02:00",
            "end": "2026-08-26T02:00:00+02:00",
            "hour": 1,
            "spot_ore_ex_vat": 80.0,
            "price_ore": 100.0,
            "price_after_support_ore": 70.0,
            "support_ore": 30.0,
            "tomorrow": False,
        },
    ],
}

GRID_PAYLOAD = {
    "id": "elvia",
    "name": "Elvia",
    "today": {
        "date": "2026-08-26",
        "series": [
            {
                "start": "2026-08-26T00:00:00+02:00",
                "end": "2026-08-26T01:00:00+02:00",
                "hour": 0,
                "ore_per_kwh": 16.99,
                "periode": None,
            },
            {
                "start": "2026-08-26T01:00:00+02:00",
                "end": "2026-08-26T02:00:00+02:00",
                "hour": 1,
                "ore_per_kwh": 28.99,
                "periode": "Virkedag",
            },
        ],
    },
    "tomorrow": None,
}

COMPANIES_PAYLOAD = {"companies": [{"id": "elvia", "name": "Elvia"}]}


@pytest.fixture
def mock_api():
    """Serve canned payloads instead of hitting the network."""

    async def fake_get_json(_session, url: str):
        if "/v1/nettleie/" in url:
            return GRID_PAYLOAD
        if url.endswith("/v1/nettleie"):
            return COMPANIES_PAYLOAD
        return NO_PAYLOAD

    with patch(
        "custom_components.nordic_price.api._get_json", side_effect=fake_get_json
    ) as mocked:
        yield mocked
