# CLAUDE.md

This project's agent instructions live in [AGENTS.md](AGENTS.md). Read and follow
them.

@AGENTS.md

Key reminders for this repo:

- Run the full quality gate before committing (see AGENTS.md): ruff,
  ruff-format, codespell, deptry, interrogate, mypy, ty, pytest (pytest also
  checks the version agrees across pyproject, CITATION and the README), the
  docs build and `uv lock --check`.
- Branch, open a PR, squash-merge when CI is green.
- Commit as the repository owner.
- Tests never hit the Riksbank APIs: stub HTTP with `responses`, serving the
  fixtures in `tests/fixtures` (see its `NOTICE.md`). Live checks: at most a
  few requests, 15 s or more apart; anonymous use allows 5 a minute.
- The optional API key comes only from `RIKSBANK_API_KEY` (or the argument);
  never commit, log or cache it.
- Releases bump the version in `pyproject.toml`, `CITATION.cff`,
  `src/riksbank/__init__.py`, the README citation and `uv.lock` together.
- Citation and data terms: keep `CITATION.cff`, the README citation and the
  README "Data and terms" section up to date; credit "Source: Sveriges
  Riksbank", and never commit data of third-party SWEA series.
