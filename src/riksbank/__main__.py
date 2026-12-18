"""
This module is the entry point, so that ``python -m riksbank`` works.

Delegates to :func:`riksbank.cli.cli`, the Fire command line, as the
``riksbank`` command installed by the package does.
"""

from __future__ import annotations  # For postponed evaluation of annotations

from riksbank.cli import cli  # For the console script that python -m runs

if __name__ == "__main__":
    cli()
