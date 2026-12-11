# Glossary

```{glossary}
SWEA
  The Riksbank's API for interest rates and exchange rates
  (`https://api.riksbank.se/swea/v1`). See
  {py:meth}`~riksbank.RiksbankClient.get_observations`.

series identifier
  The SWEA name of a series, for example `SEKEURPMI` (euro against the
  krona) or `SECBREPOEFF` (the policy rate). Case-insensitive. See
  {py:meth}`~riksbank.RiksbankClient.series_frame` and
  {py:class}`~riksbank.SeriesInfo`.

group
  A node of the SWEA group tree, for example `130` (currencies against
  Swedish kronor). See {py:meth}`~riksbank.RiksbankClient.groups_frame`.

ultimo
  The value on the last banking day of a period (in aggregates), or whether a
  day is the last banking day of its month (in the calendar).

cross rate
  The price of one foreign currency in another, computed from their rates
  against the krona. See {py:meth}`~riksbank.RiksbankClient.get_cross_rates`.

SWESTR
  The Swedish krona short-term rate, an overnight reference rate the Riksbank
  administers, published each banking day for the day before, with compounded
  averages (`SWESTRAVG1W` to `SWESTRAVG6M`) and an index (`SWESTRINDEX`). See
  {py:meth}`~riksbank.RiksbankClient.get_swestr`.

policy round
  A monetary policy meeting with a Monetary Policy Report, named like
  `2026:3`. Each round's forecasts form a vintage. See
  {py:meth}`~riksbank.RiksbankClient.get_forecasts`.

forecast cut-off date
  The last date of outcomes in a vintage; later dates are forecasts.
```
