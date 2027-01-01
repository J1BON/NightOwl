"""Keep the supplied NightOwl icon as the canonical Windows ICO asset."""

from pathlib import Path


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    source = root / "assets" / "nightowl.ico"
    if not source.is_file():
        raise SystemExit("Missing assets/nightowl.ico")
    print(source)
