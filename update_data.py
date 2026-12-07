#!/usr/bin/env python3
"""Compatibility CLI for cron jobs."""

from app.services.update_data import main, run_all


if __name__ == "__main__":
    raise SystemExit(main())
