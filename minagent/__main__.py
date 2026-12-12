"""Allow `python3 -m minagent` execution."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
