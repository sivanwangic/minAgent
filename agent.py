#!/usr/bin/env python3
"""Entrypoint wrapper for minAgent."""

from pathlib import Path

from minagent.cli import main

if __name__ == "__main__":
    raise SystemExit(main(root_dir=Path(__file__).resolve().parent))
