"""Polling coordinator."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import NordicPriceError, PriceData, fetch_prices
from .const import (
    CONF_COUNTRY,
    CONF_GRID,
    CONF_REDUCED_TAX,
    CONF_ZONE,
    DOMAIN,
    UPDATE_INTERVAL_MINUTES,
)

_LOGGER = logging.getLogger(__name__)


class NordicPriceCoordinator(DataUpdateCoordinator[PriceData]):
    """Fetches both days of prices, and the grid tariff when configured.

    One fetch every 30 minutes covers both days at once, so the sensors keep
    working across midnight without a fetch at exactly the wrong moment. The
    interval itself does not decide when values change: each sensor picks the
    interval covering `now` out of the data it already holds.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.country: str = entry.data[CONF_COUNTRY]
        self.zone: str = entry.data[CONF_ZONE]
        self.grid_company: str | None = entry.data.get(CONF_GRID)
        self.reduced_tax: bool = entry.data.get(CONF_REDUCED_TAX, False)

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {self.zone}",
            update_interval=timedelta(minutes=UPDATE_INTERVAL_MINUTES),
        )

    async def _async_update_data(self) -> PriceData:
        session = async_get_clientsession(self.hass)
        try:
            return await fetch_prices(
                session,
                self.country,
                self.zone,
                reduced_tax=self.reduced_tax,
                grid_company=self.grid_company,
            )
        except NordicPriceError as err:
            raise UpdateFailed(str(err)) from err
