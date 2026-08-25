"""Constants and market definitions.

The two markets differ in more than language. Norway settles households per
hour and subsidises the price above a threshold (strømstøtte); Sweden settles
per quarter and adds a fixed energy tax, reduced in 46 northern municipalities.
Both are normalised here into one shape so the rest of the integration never
has to branch on country.
"""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "nordic_price"

CONF_COUNTRY: Final = "country"
CONF_ZONE: Final = "zone"
CONF_GRID: Final = "grid_company"
CONF_REDUCED_TAX: Final = "reduced_tax"

COUNTRY_NO: Final = "no"
COUNTRY_SE: Final = "se"

# One fetch every 30 minutes. The upstream data changes twice a day, so this is
# already far more often than it needs to be, and it keeps us well inside the
# anonymous rate limit (120/hour) even with several entries configured.
UPDATE_INTERVAL_MINUTES: Final = 30

API_BASE: Final = {
    COUNTRY_NO: "https://api.strompriseridag.no",
    COUNTRY_SE: "https://api.elprisernaidag.se",
}

ZONES: Final = {
    COUNTRY_NO: {
        "NO1": "Østlandet (Oslo)",
        "NO2": "Sørlandet (Kristiansand)",
        "NO3": "Midt-Norge (Trondheim)",
        "NO4": "Nord-Norge (Tromsø)",
        "NO5": "Vestlandet (Bergen)",
    },
    COUNTRY_SE: {
        "SE1": "Norra Sverige (Luleå)",
        "SE2": "Norra Mellansverige (Sundsvall)",
        "SE3": "Södra Mellansverige (Stockholm)",
        "SE4": "Södra Sverige (Malmö)",
    },
}

# Field names differ between the two APIs. Rather than sprinkle `if country ==`
# through the code, the mapping lives here once.
#
#   total  – what the household actually pays per kWh
#   spot   – the spot price for comparison, on the same VAT basis as `total`
#   series – the key holding the interval list
#   flag   – the per-interval boolean marking tomorrow's prices
FIELDS: Final = {
    COUNTRY_NO: {
        "series": "series",
        "total": "price_after_support_ore",
        "spot": "price_ore",
        "flag": "tomorrow",
    },
    COUNTRY_SE: {
        "series": "serie",
        "total": "pris_ore",
        "total_reduced": "pris_ore_nedsatt_skatt",
        "spot": "spot_ore_inkl_moms",
        "flag": "imorgon",
    },
}

ATTRIBUTION: Final = {
    COUNTRY_NO: "Data fra strompriseridag.no – Nord Pool via hvakosterstrommen.no",
    COUNTRY_SE: "Data från elprisernaidag.se – Nord Pool via elprisetjustnu.se",
}

UNIT: Final = {COUNTRY_NO: "øre/kWh", COUNTRY_SE: "öre/kWh"}
