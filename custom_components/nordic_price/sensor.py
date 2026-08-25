"""Sensors.

The headline sensor is the one nothing else in the ecosystem provides: what the
household actually pays this interval, with VAT, energy tax and — in Norway —
strømstøtte already applied. The raw spot price is exposed alongside it so the
difference is visible rather than asserted.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .api import PriceData
from .const import ATTRIBUTION, COUNTRY_NO, DOMAIN, UNIT, ZONES
from .coordinator import NordicPriceCoordinator


@dataclass(frozen=True, kw_only=True)
class NordicSensorDescription(SensorEntityDescription):
    """A sensor plus how to derive its value from the fetched data."""

    value: Callable[[PriceData, datetime], float | None]
    extra: Callable[[PriceData, datetime], dict] | None = None
    grid_only: bool = False


def _current_total(data: PriceData, now: datetime) -> float | None:
    slot = data.slot_at(now)
    return round(slot.total, 2) if slot else None


def _current_spot(data: PriceData, now: datetime) -> float | None:
    slot = data.slot_at(now)
    return round(slot.spot, 2) if slot else None


def _today_average(data: PriceData, now: datetime) -> float | None:
    today = data.today()
    if not today:
        return None
    return round(sum(s.total for s in today) / len(today), 2)


def _today_min(data: PriceData, now: datetime) -> float | None:
    today = data.today()
    return round(min(s.total for s in today), 2) if today else None


def _today_max(data: PriceData, now: datetime) -> float | None:
    today = data.today()
    return round(max(s.total for s in today), 2) if today else None


def _grid_now(data: PriceData, now: datetime) -> float | None:
    slot = data.grid_at(now)
    return round(slot.ore, 2) if slot else None


def _total_with_grid(data: PriceData, now: datetime) -> float | None:
    slot = data.slot_at(now)
    grid = data.grid_at(now)
    if slot is None or grid is None:
        return None
    return round(slot.total + grid.ore, 2)


def _series_attr(data: PriceData, now: datetime) -> dict:
    """Today's and tomorrow's intervals, compactly.

    Kept to `start` and `price` only. The full upstream payload runs to ~50 kB
    for Sweden, well past the recorder's 16 kB cap on state attributes — above
    that the recorder logs a warning and stores nothing, costing you history
    and statistics (live state, templates and automations keep working). This
    compact form is a few kB and stays recordable.
    """
    return {
        "today": [
            {"start": s.start.isoformat(), "price": round(s.total, 2)} for s in data.today()
        ],
        "tomorrow": [
            {"start": s.start.isoformat(), "price": round(s.total, 2)} for s in data.tomorrow()
        ],
        "tomorrow_available": bool(data.tomorrow()),
    }


def _grid_change_attr(data: PriceData, now: datetime) -> dict:
    nxt = data.next_grid_change(now)
    current = data.grid_at(now)
    if nxt is None or current is None:
        return {"next_change_at": None, "next_change_to": None, "direction": None}
    return {
        "next_change_at": nxt.start.isoformat(),
        "next_change_to": round(nxt.ore, 2),
        "direction": "cheaper" if nxt.ore < current.ore else "more_expensive",
        "period": nxt.period,
    }


SENSORS: tuple[NordicSensorDescription, ...] = (
    NordicSensorDescription(
        key="current_price",
        translation_key="current_price",
        state_class=SensorStateClass.MEASUREMENT,
        value=_current_total,
        extra=_series_attr,
    ),
    NordicSensorDescription(
        key="current_spot",
        translation_key="current_spot",
        state_class=SensorStateClass.MEASUREMENT,
        value=_current_spot,
    ),
    NordicSensorDescription(
        key="today_average",
        translation_key="today_average",
        state_class=SensorStateClass.MEASUREMENT,
        value=_today_average,
    ),
    NordicSensorDescription(
        key="today_min",
        translation_key="today_min",
        state_class=SensorStateClass.MEASUREMENT,
        value=_today_min,
    ),
    NordicSensorDescription(
        key="today_max",
        translation_key="today_max",
        state_class=SensorStateClass.MEASUREMENT,
        value=_today_max,
    ),
    NordicSensorDescription(
        key="grid_tariff",
        translation_key="grid_tariff",
        state_class=SensorStateClass.MEASUREMENT,
        value=_grid_now,
        extra=_grid_change_attr,
        grid_only=True,
    ),
    NordicSensorDescription(
        key="total_with_grid",
        translation_key="total_with_grid",
        state_class=SensorStateClass.MEASUREMENT,
        value=_total_with_grid,
        grid_only=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: NordicPriceCoordinator = hass.data[DOMAIN][entry.entry_id]
    has_grid = bool(coordinator.grid_company)
    async_add_entities(
        NordicPriceSensor(coordinator, description)
        for description in SENSORS
        if not description.grid_only or has_grid
    )


class NordicPriceSensor(CoordinatorEntity[NordicPriceCoordinator], SensorEntity):
    """One derived value from the fetched price data."""

    _attr_has_entity_name = True
    entity_description: NordicSensorDescription

    def __init__(
        self, coordinator: NordicPriceCoordinator, description: NordicSensorDescription
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{description.key}"
        self._attr_native_unit_of_measurement = UNIT[coordinator.country]
        self._attr_attribution = ATTRIBUTION[coordinator.country]
        self._attr_device_info = {
            "identifiers": {(DOMAIN, coordinator.entry.entry_id)},
            "name": f"{coordinator.zone} – {ZONES[coordinator.country][coordinator.zone]}",
            "manufacturer": "strompriseridag.no"
            if coordinator.country == COUNTRY_NO
            else "elprisernaidag.se",
            "entry_type": "service",
        }

    async def async_added_to_hass(self) -> None:
        """Re-evaluate every minute, not only when new data is fetched.

        The value depends on the clock as much as on the data: we hold both of
        today's and tomorrow's intervals, and which one is "now" changes on the
        hour in Norway and every quarter in Sweden. Refreshing only on the
        30-minute fetch would leave the price visibly stuck past the boundary —
        and an automation waiting for the cheap hour would fire late.
        Recomputing is pure arithmetic over data already in memory.
        """
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(self.hass, self._tick, second=0)
        )

    @callback
    def _tick(self, _now: datetime) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> float | None:
        if self.coordinator.data is None:
            return None
        return self.entity_description.value(self.coordinator.data, dt_util.now())

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        if data is None or self.entity_description.extra is None:
            return {}
        return self.entity_description.extra(data, dt_util.now())

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None
