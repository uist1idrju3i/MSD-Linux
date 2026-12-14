#!/usr/bin/env python3
"""Compare every fixed-source DHCP/ND definition with the policy inventory."""
import argparse
import csv
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "docs/research/component-options/dhcp-wire-options.csv"
CONFIG = ROOT / "board/cardputerzero/rootfs-overlay/etc/msd-network/dhcpcd.conf"


def inventory(source):
    definitions = {}
    for kind, number, attributes, name in re.findall(
            r"^(define|define6|definend)\s+(\d+)\s+([^\n]*?)\s+(\w+)\s*$", source, re.M):
        space = {"define": "dhcp4", "define6": "dhcp6", "definend": "nd"}[kind]
        definitions[(space, int(number))] = (name, bool(re.search(r"\brequest\b", attributes)))
    if not definitions:
        raise ValueError("empty option definitions")
    denied = set()
    for line in CONFIG.read_text().splitlines():
        operation, _, args = line.partition(" ")
        if operation != "nooption":
            continue
        for token in args.replace(",", " ").split():
            space = "dhcp6" if token.startswith("dhcp6_") else "nd" if token.startswith("nd_") else "dhcp4"
            name = token[6:] if space == "dhcp6" else token[3:] if space == "nd" else token
            matches = [key for key, value in definitions.items() if key[0] == space and value[0] == name]
            if not name.isdecimal() and not matches:
                raise ValueError("unknown configured option: " + token)
            key = (space, int(name)) if name.isdecimal() else matches[0]
            denied.add(key)
    rows = []
    for (space, number), (name, requested) in sorted(definitions.items()):
        admitted = (space, number) not in denied
        ignored_hook = space == "nd" and number not in (1, 2, 3, 5, 24)
        rows.append(dict(space=space, option=str(number), name=name,
                         default="request印あり" if requested else "request印なし",
                         available="10.5.2", change="版更新なし",
                         adopted="hookで不使用" if ignored_hook else "利用対象" if admitted else "除外",
                         reason="RA全体を拒否せず固定hookで利用しない" if ignored_hook else "address・経路・MTU又は取得手順の制御情報" if admitted else "製品の設定に利用しない"))
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    rows = inventory((args.source / "src/dhcpcd-definitions.conf").read_text())
    if args.record:
        with TABLE.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    with TABLE.open() as stream:
        if list(csv.DictReader(stream)) != rows:
            raise ValueError("option inventory differs")
    print(f"DHCP_WIRE_OPTION_COVERAGE rows={len(rows)} missing=0 extra=0")


if __name__ == "__main__":
    main()
