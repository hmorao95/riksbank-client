"""Module entry point, so that ``python -m riksbank`` works.

Delegates to :func:`riksbank.cli.cli`, the Fire command line, as the
``riksbank`` command installed by the package does.
"""

from __future__ import annotations

from riksbank.cli import cli

if __name__ == "__main__":
    cli()
