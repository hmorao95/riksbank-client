# Test fixtures: source and terms

## Recorded answers (real, trimmed)

These files are answers of the Sveriges Riksbank's open APIs
(`https://api.riksbank.se`), recorded on 11 December 2026 for this package's
tests. Values are unchanged; only rows were left out, as noted.

| File | Request | Trimmed |
|---|---|---|
| `series_en.json` | `/swea/v1/Series?language=en` | 6 of 117 series kept, all produced by the Riksbank |
| `groups_en.json` | `/swea/v1/Groups?language=en` | the tree cut to groups 1, 11, 130, 131, 137 and 2 |
| `obs_sekeurpmi.json` | `/swea/v1/Observations/SEKEURPMI/2026-11-25/2026-12-11` | no |
| `cross_usd_eur.json` | `/swea/v1/CrossRates/SEKUSDPMI/SEKEURPMI/2026-12-01/2026-12-11` | no |
| `agg_sekeurpmi_m.json` | `/swea/v1/ObservationAggregates/SEKEURPMI/M/2026-09-01/2026-12-11` | no |
| `latest_sekeurpmi.json` | `/swea/v1/Observations/Latest/SEKEURPMI` | no |
| `forecasts_gdp.json` | `/monetary_policy_data/v1/forecasts?series=SEQGDPNAASA` | 2 of 60 vintages, 4 dates each around the forecast cut-off |

Only series the catalogue names as produced by Sveriges Riksbank are kept
(the GDP forecasts are the Riksbank's; the outcomes in them come from
Statistics Sweden, whose statistics are free to reuse). No data of the
third-party SWEA series (Refinitiv, Nasdaq, ...) is included.

Source: Sveriges Riksbank, SWEA and monetary-policy forecast APIs, retrieved
2026-12-11. The Riksbank's
[API FAQ](https://www.riksbank.se/en-gb/statistics/interest-rates-and-exchange-rates/retrieving-interest-rates-and-exchange-rates-via-api/faq--the-api-for-interest-rates-and-exchange-rates/)
(read 11 December 2026) says the data may be freely adapted and used without
any particular permission or agreement, and that Sveriges Riksbank must be
stated as the source; its
[open-data page](https://www.riksbank.se/en-gb/about-the-riksbank/about-the-website/open-data--information-available-for-re-use/)
(updated 20 January 2026) asks for the date as well. The exchange rates are
indicative and not for transactional use.

## Made-up answers (synthetic)

These files are made up, in the shapes of the OpenAPI documents the
Riksbank's developer portal publishes; no value in them is real:

| File | Shape of |
|---|---|
| `swestr_range.json` | `/swestr/v1/SWESTR?fromDate=...` |
| `swestr_latest.json` | `/swestr/v1/latest/SWESTR` |
| `swestr_avg1m.json` | `/swestr/v1/avg/SWESTRAVG1M?fromDate=...` |
| `swestr_index.json` | `/swestr/v1/index/SWESTRINDEX?fromDate=...` |
| `calendar_days.json` | `/swea/v1/CalendarDays/{from}/{to}` |
| `latest_by_group.json` | `/swea/v1/Observations/Latest/ByGroup/130` |
| `forecast_series_ids.json` | `/monetary_policy_data/v1/forecasts/series_ids` (`SECPIYYNA` is a made-up identifier) |
| `policy_rounds.json` | `/monetary_policy_data/v1/forecasts/policy_rounds` |

They were made up to keep the number of live requests small (anonymous use
allows 5 a minute), not because of the terms.
