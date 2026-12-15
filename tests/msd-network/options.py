#!/usr/bin/env python3
"""Audit the complete fixed-source configuration surfaces against adoption CSV."""
import argparse
import csv
import hashlib
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "docs/research/component-options/network-build-options.csv"


def values(text):
    return dict(re.findall(r"^(CONFIG_[A-Z0-9_]+)=(.*)$", text, re.M))


def surfaces(build):
    wpa = build / "build/wpa_supplicant-2.12.2/wpa_supplicant"
    dhcp = build / "build/dhcpcd-10.5.2"
    final = values((wpa / ".config").read_text())
    defaults = values((wpa / "defconfig").read_text())
    tokens = set(re.findall(r"\bCONFIG_[A-Z0-9_]+", (wpa / "defconfig").read_text() +
                           (wpa / "Makefile").read_text()))
    result = {}
    for token in sorted(tokens):
        if token.endswith("_"):
            continue
        result[("wpa-source", token)] = (defaults.get(token, "未設定"),
                                       final.get(token, "未設定"))
    configure = (dhcp / "configure").read_text()
    cases = configure.split("for x do", 1)[1].split("-V|--version)", 1)[0]
    for option in sorted(set(re.findall(r"--[a-z][a-z0-9_-]+", cases)) | {"--version", "--help"}):
        result[("dhcpcd-configure", option)] = ("configure参照", "上流既定/未指定")
    explicit = {
        "--os": "linux", "--libexecdir": "/lib/dhcpcd",
        "--privsepuser": "dhcpcd", "--enable-privsep": "yes",
        "--enable-seccomp": "yes", "--without-udev": "yes",
        "--dbdir": "/run/msd-network/dhcpcd/db",
        "--rundir": "/run/msd-network/dhcpcd",
        "--statedir": "/run/msd-network/dhcpcd",
    }
    for option, value in explicit.items():
        if ("dhcpcd-configure", option) not in result:
            raise ValueError(f"unknown configure option {option}")
        result[("dhcpcd-configure", option)] = ("configure参照", value)
    for package in ("wpa_supplicant", "dhcpcd"):
        source = ROOT / "vendor/buildroot/package" / package / "Config.in"
        config = (build / ".config").read_text()
        for token, block in re.findall(r"^(?:menu)?config (BR2_[A-Z0-9_]+)(.*?)(?=^(?:menu)?config |\Z)", source.read_text(), re.M | re.S):
            default = re.search(r"^\s*default (.*)", block, re.M)
            result[("buildroot", token)] = (default[1] if default else "n",
                                            "y" if f"{token}=y\n" in config else "n")
    return result


def reason(surface, token, adopted):
    if surface == "wpa-source":
        if adopted == "未設定":
            return "任意機能は選択しない。Makefile内の派生値は上流条件式に従う"
        if "SAE" in token:
            return "WPA3-Personalに必要"
        if token == "CONFIG_TLS":
            return "既存OpenSSLを共用し暗号実装の追加を避ける"
        if token in ("CONFIG_CTRL_IFACE", "CONFIG_BACKEND", "CONFIG_MATCH_IFACE"):
            return "RAM設定・限定control socket・無線未検出時の待機に必要"
        if "DRIVER" in token or "LIBNL" in token:
            return "stationのnl80211経路に限定"
        if token == "CONFIG_NO_TKIP":
            return "旧式TKIPを含めない"
        return "上流既定を維持。station共通処理であり未使用部は上流条件式に従う"
    if surface == "buildroot":
        return "製品station・OpenSSL・control socketとDHCP特権分離のみ選択" if adopted == "y" else "製品stage 1に不要"
    if token in ("--dbdir", "--rundir", "--statedir"):
        return "全可変状態をRAMへ限定"
    if "privsep" in token or "seccomp" in token:
        return "専用account・組込み特権分離・syscall filterを使用"
    if adopted != "上流既定/未指定":
        return "BuildrootのLinux/mdev構成と製品の保存先に合わせる"
    return "手動指定しない。固定版configureの既定・検出に従う"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    actual = surfaces(args.build)
    if args.record:
        if TABLE.exists():
            raise FileExistsError(TABLE)
        with TABLE.open("w") as stream:
            writer = csv.writer(stream)
            writer.writerow(("surface", "option", "upstream_default", "msd_value", "reason"))
            for (surface, option), (default, adopted) in sorted(actual.items()):
                writer.writerow((surface, option, default, adopted, reason(surface, option, adopted)))
    with TABLE.open() as stream:
        rows = list(csv.DictReader(stream))
    expected = {(row["surface"], row["option"]): row for row in rows}
    if len(expected) != len(rows) or set(expected) != set(actual):
        raise ValueError(f"option coverage differs: missing={set(actual)-set(expected)} extra={set(expected)-set(actual)}")
    for key, (_, adopted) in actual.items():
        if expected[key]["msd_value"] != adopted:
            raise ValueError(f"{key}: expected {expected[key]['msd_value']}, got {adopted}")
    wpa = values((args.build / "build/wpa_supplicant-2.12.2/wpa_supplicant/.config").read_text())
    required = dict(CONFIG_DRIVER_NL80211="y", CONFIG_CTRL_IFACE="y", CONFIG_MATCH_IFACE="y",
                    CONFIG_SAE="y", CONFIG_NO_TKIP="y", CONFIG_TLS="openssl")
    for token, value in required.items():
        if wpa.get(token) != value:
            raise ValueError(f"missing {token}={value}")
    forbidden = ("DBUS", "WPS", "CONFIG_AP", "P2P", "MESH", "WEXT", "DPP", "SUITEB",
                 "CONFIG_OWE", "SAE_PK", "CONFIG_EAP_", "CONFIG_TDLS")
    for token in wpa:
        if any(fragment in token for fragment in forbidden):
            raise ValueError(f"unexpected station feature {token}")
    mk = (args.build / "build/dhcpcd-10.5.2/config.mk").read_text()
    if "-DPRIVSEP" not in mk or "-DDISABLE_SECCOMP" in mk:
        raise ValueError("dhcpcd privilege separation/seccomp unavailable")
    print(f"NETWORK_BUILD_OPTION_COVERAGE rows={len(rows)} missing=0 extra=0")
    print("NETWORK_FINAL_CONFIG_POLICY=1")
    print(f"NETWORK_ADOPTION_SHA256={hashlib.sha256(TABLE.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
