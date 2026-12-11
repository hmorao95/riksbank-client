# riksbank-client

A typed Python wrapper around the Sveriges Riksbank
[open APIs](https://developer.api.riksbank.se/): interest rates and exchange
rates (SWEA), the Swedish krona short-term rate (SWESTR) and the forecasts of
the Monetary Policy Reports.

It lists and searches the series catalogue, fetches latest values,
observations, aggregates, cross rates and the banking-day calendar, and
returns [pandas](https://pandas.pydata.org/) DataFrames (SWEA observations in
the tidy shape `date`, `series_code`, `description`, `value`, `unit`), with
date bounds, a wide pivot, CSV/Excel/Parquet export, incremental updates, an
opt-in on-disk cache and a [python-fire](https://github.com/google/python-fire)
command line. It works anonymously (5 calls a minute) or with a free API key.

```python
from riksbank import RiksbankClient

with RiksbankClient() as client:
    client.latest_frame("SEKEURPMI")  # today's euro rate
    client.get_observations("SECBREPOEFF", start="2020")  # the policy rate
```

The import name is `riksbank`; the distribution is `riksbank-client`.

```{toctree}
:maxdepth: 2
:caption: Guide

installation
usage
```

```{toctree}
:maxdepth: 2
:caption: Reference

api
glossary
changelog
```
