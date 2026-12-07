#!/usr/bin/env python3
"""Compose an isolated Buildroot development configuration."""

import argparse
import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[3]
DEVELOPMENT = "BR2_MSD_DEVELOPMENT_IMAGE=y"
DEFAULT_OUTPUT = ROOT / "output-r02-dev"


def compose(output, fragments=(), configure=True):
    output = Path(output).resolve()
    if output in (ROOT, ROOT / "output", ROOT / "vendor/buildroot"):
        raise ValueError("development builds require a separate O= directory")
    config = output / ".config"
    if config.exists():
        if DEVELOPMENT not in config.read_text().splitlines():
            raise ValueError("existing .config is not a development profile; use a new O=")
        return
    sources = [ROOT / "configs/msd_cardputerzero_defconfig", *map(Path, fragments),
               ROOT / "configs/msd_development.fragment"]
    content = "\n".join(source.read_text().rstrip() for source in sources) + "\n"
    output.mkdir(parents=True, exist_ok=True)
    destination = output / "development_defconfig"
    destination.write_text(content)
    if configure:
        subprocess.run(["make", "-C", str(ROOT / "vendor/buildroot"),
                        f"BR2_EXTERNAL={ROOT}", f"O={output}",
                        f"BR2_DEFCONFIG={destination}", "defconfig"], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=Path(os.environ.get("OUTPUT_DIR") or DEFAULT_OUTPUT))
    parser.add_argument("--fragment", type=Path, action="append", default=[])
    parser.add_argument("--compose-only", action="store_true")
    args = parser.parse_args()
    try:
        compose(args.output, args.fragment, not args.compose_only)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Development configuration: {error}\n")


if __name__ == "__main__":
    main()
