"""End-to-end tests against a real Home Assistant instance.

These are the ones that matter for "does it actually work". hassfest checks
that the manifest and translations are well formed; it never imports the code
or builds the config-flow schema. Everything below does.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nordic_price.const import (
    CONF_COUNTRY,
    CONF_GRID,
    CONF_ZONE,
    DOMAIN,
)

NOW_IN_FIRST_SLOT = "2026-08-26T00:30:00+02:00"
NOW_IN_SECOND_SLOT = "2026-08-26T01:30:00+02:00"


def _state(hass: HomeAssistant, key: str):
    """Look the sensor up by its stable key, not by its display name.

    unique_id is f"{entry_id}_{key}", so this survives translation changes.
    Matching on entity_id would tie the tests to the English strings — and did:
    "current_spot" renders as ..._current_spot_price, "today_min" as
    ..._today_lowest.
    """
    registry = er.async_get(hass)
    for entity in registry.entities.values():
        if entity.unique_id.endswith(f"_{key}"):
            state = hass.states.get(entity.entity_id)
            assert state is not None, f"{key} registered but has no state"
            return state
    raise AssertionError(
        f"no sensor with key {key!r}; got "
        f"{[e.unique_id for e in registry.entities.values()]}"
    )


def _keys(hass: HomeAssistant) -> set[str]:
    registry = er.async_get(hass)
    return {e.unique_id.split("_", 1)[1] for e in registry.entities.values()}


async def _setup(hass: HomeAssistant, **data) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_COUNTRY: "no", CONF_ZONE: "NO1", **data},
        unique_id=f"no_{data.get(CONF_ZONE, 'NO1')}",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_config_flow_norway_creates_entry(hass: HomeAssistant, mock_api) -> None:
    """The whole flow must build without a schema error and end in an entry."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_COUNTRY: "no"}
    )
    assert result["step_id"] == "zone"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ZONE: "NO1"}
    )
    # Norway is offered the grid company; Sweden is not.
    assert result["step_id"] == "grid"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_GRID: "elvia"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_GRID] == "elvia"


async def test_config_flow_sweden_asks_about_tax_not_grid(
    hass: HomeAssistant, mock_api
) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_COUNTRY: "se"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ZONE: "SE3"}
    )
    assert result["step_id"] == "tax"


async def test_setup_creates_price_sensors(hass: HomeAssistant, mock_api, freezer) -> None:
    freezer.move_to(NOW_IN_FIRST_SLOT)
    entry = await _setup(hass)
    assert entry.state is ConfigEntryState.LOADED

    # price_after_support_ore of the interval covering 00:30
    assert _state(hass, "current_price").state == "90.0"
    assert _state(hass, "current_spot").state == "125.0"
    assert _state(hass, "today_average").state == "80.0"
    assert _state(hass, "today_min").state == "70.0"
    assert _state(hass, "today_max").state == "90.0"


async def test_grid_sensors_only_exist_when_a_company_is_configured(
    hass: HomeAssistant, mock_api, freezer
) -> None:
    freezer.move_to(NOW_IN_FIRST_SLOT)
    await _setup(hass)
    keys = _keys(hass)
    assert "grid_tariff" not in keys
    assert "total_with_grid" not in keys
    # ...but the price sensors must still be there
    assert "current_price" in keys


async def test_grid_tariff_and_combined_total(
    hass: HomeAssistant, mock_api, freezer
) -> None:
    freezer.move_to(NOW_IN_FIRST_SLOT)
    await _setup(hass, **{CONF_GRID: "elvia"})

    assert _state(hass, "grid_tariff").state == "16.99"
    # 90.0 price after support + 16.99 nettleie
    assert _state(hass, "total_with_grid").state == "106.99"


async def test_next_grid_change_is_exposed_as_attributes(
    hass: HomeAssistant, mock_api, freezer
) -> None:
    freezer.move_to(NOW_IN_FIRST_SLOT)
    await _setup(hass, **{CONF_GRID: "elvia"})

    attrs = _state(hass, "grid_tariff").attributes
    assert attrs["next_change_to"] == 28.99
    assert attrs["direction"] == "more_expensive"
    assert attrs["period"] == "Virkedag"


async def test_price_series_is_small_enough_for_the_recorder(
    hass: HomeAssistant, mock_api, freezer
) -> None:
    """The recorder drops state attributes over 16 kB. The compact form must
    stay well under that even for Sweden's 96 quarter-hour intervals."""
    import json

    freezer.move_to(NOW_IN_FIRST_SLOT)
    await _setup(hass)
    attrs = _state(hass, "current_price").attributes
    assert "today" in attrs
    encoded = len(json.dumps(dict(attrs), default=str).encode())
    assert encoded < 16384, f"attributes are {encoded} bytes"
