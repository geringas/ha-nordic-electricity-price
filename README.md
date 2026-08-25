# Nordic Electricity Price

Home Assistant sensors for Norwegian and Swedish electricity prices — showing
**what the household actually pays**, not the raw spot price.

No API key. No registration. No account.

> **Disclosure:** parts of this integration were written with AI assistance
> (Claude). Home Assistant's posting rules require that this be said, and you
> should know regardless.
>
> What that means for trust: 18 tests run on every push, and 7 of them load the
> integration into a real Home Assistant instance — config flow, entity setup,
> sensor states — because `hassfest` validates the manifest without ever
> importing the code. A further 13 opt-in tests hit the live APIs and confirm
> all nine price zones resolve, that Norway's after-subsidy price never exceeds
> spot, and that Sweden's reduced rate comes out exactly 12 öre below the full
> one — the actual difference between the two energiskatt rates.
>
> What has *not* happened is someone running it in their own house across a full
> day, including a midnight rollover. If you are the first, please open an issue
> with anything that looks off.

## Why another electricity price integration

There are several, and the good ones are genuinely good. They all have the same
gap, and it is stated plainly in their own documentation.

Home Assistant's official Nord Pool integration:

> Only the base energy price is shown. VAT and other additional costs are not
> included.

elprisetjustnu.se, which serves much of the Swedish ecosystem:

> Alla priser är utan moms, tillägg och skatter.

That is correct for a market data source and wrong for an automation. A water
heater deciding when to run should compare **the number on your bill**, not the
number before tax. Doing that arithmetic in Jinja is where it goes subtly wrong:
Norwegian strømstøtte is 90 % of the amount above a threshold, applied hour by
hour, not to a daily average; Swedish energiskatt is a flat öre/kWh on top of
25 % VAT, reduced in 46 northern municipalities that do not line up with the
price zones.

This integration does that arithmetic server-side and gives you the result.

| | Norway | Sweden |
|---|---|---|
| Resolution | hourly — how households are settled | quarter-hourly (96/day) |
| Included | spot + VAT − **strømstøtte** | spot + VAT + **energiskatt** |
| Also available | **grid tariff (nettleie)**, 73 companies | — |

## Install

**HACS** → Integrations → ⋮ → Custom repositories → add
`https://github.com/geringas/ha-nordic-electricity-price` as an *Integration* →
install → restart Home Assistant.

Then **Settings → Devices & services → Add integration → Nordic Electricity
Price**. Pick your country and price zone. Norwegian users are offered their
grid company; Swedish users are asked whether their municipality has the
reduced tax rate.

Manual install: copy `custom_components/nordic_price/` into your `config/`
folder and restart.

## Sensors

| Entity | What it is |
|---|---|
| `Current price` | What you pay this interval, all taxes and subsidies applied |
| `Current spot price` | Spot on the same VAT basis, for comparison |
| `Today average` / `lowest` / `highest` | Over today's intervals |
| `Grid tariff now` | Nettleie this hour (Norway, if a grid company is set) |
| `Total incl. grid tariff` | Price + nettleie — the whole variable cost |

`Current price` carries today's and tomorrow's intervals as attributes, as
`{start, price}` pairs, for charting.

`Grid tariff now` carries `next_change_at`, `next_change_to` and `direction`.
The search for the next change continues into tomorrow's plan — without that,
the field would be empty for the whole last hour of the day, which is exactly
when an automation is waiting for the night rate to begin at midnight.

### Why the grid tariff matters in Norway now

Under Norgespris the spot price is fixed, so there is nothing left to gain by
shifting load to cheap spot hours. The grid tariff is what still varies: 51 of
73 Norwegian grid companies, covering about 2.5 million customers, charge
different rates by time of day.

## Example automation

```yaml
automation:
  - alias: Heat water when electricity is genuinely cheap
    trigger:
      - platform: state
        entity_id: sensor.no1_ostlandet_oslo_current_price
    condition:
      - condition: numeric_state
        entity_id: sensor.no1_ostlandet_oslo_current_price
        below: 60          # øre/kWh, after strømstøtte
    action:
      - action: switch.turn_on
        target:
          entity_id: switch.water_heater
```

## Notes and limitations

- **Updates every 30 minutes**, but the sensors re-evaluate every minute, so
  the price changes on the hour (Norway) or the quarter (Sweden) rather than
  whenever the last fetch happened.
- **DST is handled by comparing timestamps, never by indexing hours.** The two
  nights a year the clocks change have 23 or 25 hours — 92 or 100 quarters —
  and index arithmetic quietly picks the wrong interval on exactly those
  nights. Timestamps carry their UTC offset throughout.
- **Grid tariffs distinguish weekdays from weekends, but not public holidays.**
  A holiday falling on a weekday is priced as a weekday. That is a limitation
  of the source data, not an assumption made here, and it is stated in the API
  response too.
- **Tomorrow's prices** appear after roughly 13:00 CET, when the day-ahead
  auction publishes. Before that, `tomorrow` is empty rather than guessed.
- **Attribute size.** The interval lists are kept compact deliberately. Home
  Assistant's recorder refuses to store state attributes over 16 kB — it logs a
  warning and stores nothing, costing you history and statistics, though live
  state and automations keep working. The compact form stays well under that.

## Data sources, credited

Prices come from two free, open APIs:

- 🇳🇴 [strompriseridag.no/api](https://strompriseridag.no/api/) — Nord Pool
  day-ahead via [hvakosterstrommen.no](https://www.hvakosterstrommen.no)
- 🇸🇪 [elprisernaidag.se/api](https://elprisernaidag.se/api/) — Nord Pool
  day-ahead via [elprisetjustnu.se](https://www.elprisetjustnu.se)

Norwegian grid tariffs come from
[Fri Nettleie](https://github.com/kraftsystemet/fri-nettleie) (CC BY 4.0), with
the effective energy component weighted against a real Norwegian consumption
profile from Elhub rather than against the number of hours — several companies
quote a "base price" that is actually their night rate, so an unweighted
comparison compares figures that measure different things.

I run the two API sites. They are ad-supported; the APIs themselves carry no
ads and no tracking, and this integration sends nothing anywhere except the
price requests.

## Contributing

Issues and pull requests welcome — particularly corrections to grid tariffs,
which change more often than anyone would like. If a number here disagrees with
your invoice, that is a bug worth reporting, and the invoice is right.

```bash
# price arithmetic — no Home Assistant needed, runs in a second
pip install pytest pytest-asyncio aiohttp && pytest tests/test_api.py

# everything, including inside a real Home Assistant instance
pip install pytest-homeassistant-custom-component && pytest tests

# against the live APIs; needs an env WITHOUT Home Assistant, whose
# test plugin disables sockets outright
pytest tests/test_live.py -m live
```

The first deliberately works without Home Assistant installed, so a tariff
correction can be checked in seconds.

MIT licensed.
