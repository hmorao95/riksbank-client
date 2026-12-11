# Installation

Requires Python 3.12 or newer.

```bash
uv add riksbank-client
# or
pip install riksbank-client
```

To work on the package itself, clone it and let uv create the environment:

```bash
git clone https://github.com/hmorao95/riksbank-client.git
cd riksbank-client
uv sync
uv run riksbank latest SEKEURPMI
```

## Optional extras

`as_polars=True` needs [polars](https://pola.rs/), an optional extra:

```bash
uv add "riksbank-client[polars]"
# or
pip install "riksbank-client[polars]"
```

`pyarrow` (Parquet export) is a regular dependency; Excel export uses
`openpyxl`, which comes with `wrapkit`.

## API key (optional)

The APIs work without a key, limited to 5 calls a minute and 1,000 a day. A
free key from the [developer portal](https://developer.api.riksbank.se/)
raises that to 200 calls a minute. Put it in the `RIKSBANK_API_KEY`
environment variable; the client sends it in the `Ocp-Apim-Subscription-Key`
header and never logs it. The test suite needs no key.

## Building these docs

```bash
uv run --group docs sphinx-build docs docs/_build/html
```

Then open `docs/_build/html/index.html`.
