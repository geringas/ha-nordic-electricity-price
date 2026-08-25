"""Config flow: country, zone, then the country-specific extras."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import NordicPriceError, fetch_grid_companies, fetch_prices
from .const import (
    CONF_COUNTRY,
    CONF_GRID,
    CONF_REDUCED_TAX,
    CONF_ZONE,
    COUNTRY_NO,
    COUNTRY_SE,
    DOMAIN,
    ZONES,
)

NO_GRID = "__none__"


class NordicPriceConfigFlow(ConfigFlow, domain=DOMAIN):
    """Guide the user to a working entry without them reading any docs."""

    VERSION = 1

    def __init__(self) -> None:
        self._country: str | None = None
        self._zone: str | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._country = user_input[CONF_COUNTRY]
            return await self.async_step_zone()

        schema = vol.Schema(
            {
                vol.Required(CONF_COUNTRY): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=COUNTRY_NO, label="Norge"),
                            SelectOptionDict(value=COUNTRY_SE, label="Sverige"),
                        ],
                        mode=SelectSelectorMode.LIST,
                    )
                )
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_zone(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._country
        if user_input is not None:
            self._zone = user_input[CONF_ZONE]
            await self.async_set_unique_id(f"{self._country}_{self._zone}")
            self._abort_if_unique_id_configured()
            if self._country == COUNTRY_NO:
                return await self.async_step_grid()
            return await self.async_step_tax()

        options = [
            SelectOptionDict(value=code, label=f"{code} – {name}")
            for code, name in ZONES[self._country].items()
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_ZONE): SelectSelector(
                    SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN)
                )
            }
        )
        return self.async_show_form(step_id="zone", data_schema=schema)

    async def async_step_grid(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Optional Norwegian grid company.

        Worth offering prominently: under Norgespris the spot price is fixed,
        so the grid tariff is what is left to automate on. Skipping is fine —
        the price sensors do not depend on it.
        """
        session = async_get_clientsession(self.hass)
        try:
            companies = await fetch_grid_companies(session)
        except NordicPriceError:
            companies = {}

        if user_input is not None:
            chosen = user_input.get(CONF_GRID)
            grid = None if not chosen or chosen == NO_GRID else chosen
            return await self._create(grid_company=grid)

        options = [SelectOptionDict(value=NO_GRID, label="Ingen – bare strømpris")]
        options += [
            SelectOptionDict(value=cid, label=name)
            for cid, name in sorted(companies.items(), key=lambda kv: kv[1].lower())
        ]
        schema = vol.Schema(
            {
                vol.Optional(CONF_GRID, default=NO_GRID): SelectSelector(
                    SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN)
                )
            }
        )
        return self.async_show_form(step_id="grid", data_schema=schema)

    async def async_step_tax(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Swedish reduced energy tax.

        The reduction follows the municipality, not the price zone, so it
        cannot be inferred from the zone the user already picked — 46 northern
        kommuner qualify, and several of them sit in the same zone as
        municipalities that do not.
        """
        if user_input is not None:
            return await self._create(reduced_tax=bool(user_input.get(CONF_REDUCED_TAX)))

        schema = vol.Schema({vol.Optional(CONF_REDUCED_TAX, default=False): BooleanSelector()})
        return self.async_show_form(step_id="tax", data_schema=schema)

    async def _create(
        self, *, grid_company: str | None = None, reduced_tax: bool = False
    ) -> ConfigFlowResult:
        """Verify the choice actually returns data before writing the entry."""
        assert self._country and self._zone
        session = async_get_clientsession(self.hass)
        try:
            await fetch_prices(
                session,
                self._country,
                self._zone,
                reduced_tax=reduced_tax,
                grid_company=grid_company,
            )
        except NordicPriceError:
            return self.async_abort(reason="cannot_connect")

        data = {CONF_COUNTRY: self._country, CONF_ZONE: self._zone}
        if grid_company:
            data[CONF_GRID] = grid_company
        if reduced_tax:
            data[CONF_REDUCED_TAX] = True

        return self.async_create_entry(
            title=f"{self._zone} – {ZONES[self._country][self._zone]}", data=data
        )
