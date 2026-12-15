#!/usr/bin/env python3
"""Inventory fixed power/network sources without configuring or running targets."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[3]
DEST = Path(__file__).resolve().parent
COLUMNS = ("surface", "option", "default", "current", "effect", "side_effect",
           "verification", "recommendation", "source", "evidence")
LINUX = "https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/"
WPA = "https://w1.fi/releases/wpa_supplicant-2.12.2.tar.gz : wpa_supplicant/"
BR = "https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/package/"
DHCP = "https://github.com/NetworkConfiguration/dhcpcd/blob/v10.5.2/"
FW = "https://github.com/LibreELEC/brcmfmac_sdio-firmware-rpi/blob/6596d332eaadd63e2413e3937715a084f61c39e2/"


def assignments(text):
    entries = re.finditer(r"^(?:([A-Za-z_0-9]+)=(.*)|# ((?:CONFIG_|BR2_)[A-Za-z_0-9]+) is not set)$",
                          text, re.M)
    return {m[1] or m[3]: m[2] if m[1] else "n" for m in entries}


def table(text, name):
    match = re.search(r"\b" + name + r"\[\]\s*=\s*\{(.*?)\};", text, re.M | re.S)
    if not match:
        raise ValueError("missing parser table: " + name)
    return match[1]


def fields(text, name):
    body = table(text, name)
    return set(re.findall(r"\{\s*[A-Z][A-Za-z_0-9]*\(\s*(\w+)", body)) | set(
        re.findall(r'\{\s*"([^"]+)"', body))


def eap_members(text):
    return {option: "eap." + member for option, member in re.findall(
        r"\{\s*[A-Z][A-Z_]*e\(\s*(\w+)\s*,\s*([\w.]+)\s*\)",
        table(text, "ssid_fields"))}


def dhcpcd_settings(code, manual):
    tokens = fields(code, "cf_options") | set(
        re.findall(r"^\.It (?:Op )?Ic ([a-z][a-z0-9_-]*)", manual, re.M))
    result = {}
    for token in sorted(tokens):
        section = re.search(r"^\.It (?:Op )?Ic " + re.escape(token) + r"\b.*?(?=^\.It |\Z)",
                            manual, re.M | re.S)
        result[token] = (
            DHCP + ("src/dhcpcd.conf.5.in" if section else "src/if-options.c"),
            section[0] if section else
            "man未掲載。設定fileのparse_config_lineはcf_optionsで名前解決し、"
            "parse_optionへ渡す。効果・制約は各caseに従う")
    return result


def kconfigs(text):
    rows, body = [], []
    name, help_indent, continued = None, None, False
    for line in text.splitlines(keepends=True):
        stripped = line.lstrip(" \t")
        indent = len(line.expandtabs()) - len(stripped.expandtabs())
        if continued or (help_indent is not None and
                         (not stripped.strip() or indent > help_indent)):
            if name is not None:
                body.append(line)
            continued = line.rstrip().endswith("\\")
            continue
        help_indent = None
        declaration = re.match(r"[ \t]*(?:menu)?config[ \t]+(\w+)", line)
        boundary = re.match(r"[ \t]*(?:choice|endchoice|menu|endmenu|comment|source|rsource|osource|orsource|if|endif)\b", line)
        if declaration or boundary:
            if name is not None:
                rows.append((name, "".join(body)))
            name = declaration[1] if declaration else None
            body = [line[declaration.end():]] if declaration else []
        elif name is not None:
            body.append(line)
        if stripped.strip() in ("help", "---help---"):
            help_indent = indent
        continued = line.rstrip().endswith("\\")
    if name is not None:
        rows.append((name, "".join(body)))
    return rows


def compare(actual, rows):
    keys = [(r["surface"], r["option"]) for r in rows]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate option")
    missing, extra = set(actual) - set(keys), set(keys) - set(actual)
    if missing or extra:
        raise ValueError(f"missing={sorted(missing)} extra={sorted(extra)}")
    for row in rows:
        if any(not row.get(k) for k in COLUMNS):
            raise ValueError("empty required column")
        for key in ("default", "current", "source", "evidence"):
            if row[key] != actual[row["surface"], row["option"]][key]:
                raise ValueError("source drift: " + row["option"] + " " + key)


def collect(build):
    result, hashes = {}, {}

    def read(path):
        hashes[str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
        return path.read_text()

    def add(surface, option, default, current, source, evidence):
        key = surface, option
        if key in result:
            raise ValueError("duplicate source key: " + str(key))
        result[key] = dict(zip(COLUMNS, (
            surface, option, default, current,
            "未測定。本文の重点項目以外の省電力効果は未確認",
            "機能・遅延・攻撃面への影響はsourceの条件に従う。永続writeは許可しない",
            "構成はhost/QEMUで確認可能。無線・電力の実効値には実機が必要",
            "現状維持。重点項目だけを別の検証で比較する",
            source, " ".join(evidence.split()))))

    wpa = build / "build/wpa_supplicant-2.12.2/wpa_supplicant"
    config = read(wpa / "config.c")
    launcher = read(ROOT / "package/msd-network/wifi.c")
    settings_block = re.search(r"const char \*settings\[\]\s*=\s*\{(.*?)\};", launcher, re.S)
    if not settings_block:
        raise ValueError("missing product network settings")
    runtime = dict(item.split(" ", 1) for item in re.findall(r'"([^"]+)"', settings_block[1]))
    final = assignments(read(wpa / ".config"))
    defaults = assignments(read(wpa / "defconfig"))
    tokens = set(re.findall(r"\bCONFIG_[A-Z0-9_]+", read(wpa / "defconfig") + read(wpa / "Makefile")))
    for token in sorted(tokens):
        if not token.endswith("_"):
            add("wpa-build", token, defaults.get(token, "defconfigで未設定"),
                final.get(token, "生成.configで未設定。派生値はMakefile参照"),
                WPA + "defconfig, Makefile", "defconfigの有効な例。全構成に共通の既定ではない")
    explicit = assignments(read(ROOT / "board/cardputerzero/rootfs-overlay/etc/msd-network/wpa_supplicant.conf"))
    aliases = {"pairwise": "pairwise_cipher", "group": "group_cipher"}
    aliases.update(eap_members(config))
    for name, start, variable in (("ssid_fields", "void wpa_config_set_network_defaults", "ssid"),
                                   ("global_fields", "struct wpa_config * wpa_config_alloc_empty", "config")):
        body = config.split("\n" + start, 1)[1].split("\n}\n", 1)[0]
        initial = dict(re.findall(variable + r"->([\w.]+)\s*=\s*([^;]+);", body))
        for token in sorted(fields(config, name)):
            default = " ".join(initial.get(aliases.get(token, token), "0/NULL初期化。複合field/aliasはparser参照").split())
            current = explicit.get(token, "未指定。build条件と上流既定に従う") if name == "global_fields" else "RAMのcontrol設定または上流既定。秘密は採取しない"
            if name == "ssid_fields":
                current = runtime.get(token, "未指定。build条件と上流既定に従う")
                if token in ("ssid", "psk", "sae_password"):
                    current = "RAM profileからcontrol socketで設定。秘密は採取しない"
            add("wpa-" + name, token, default, current, WPA + "config.c:" + name,
                "初期化のC式。DEFAULT_*の定義はconfig.h/config_ssid.h。preprocessor前の集合")
    for name in ("config.h", "config_ssid.h", "wpa_supplicant.conf", "config_file.c"):
        read(wpa / name)
    dhcp = build / "build/dhcpcd-10.5.2"
    code = read(dhcp / "src/if-options.c")
    manual = read(dhcp / "src/dhcpcd.conf.5.in")
    conf = read(ROOT / "board/cardputerzero/rootfs-overlay/etc/msd-network/dhcpcd.conf")
    for token, (source, evidence) in dhcpcd_settings(code, manual).items():
        current = " ; ".join(re.findall(r"^" + re.escape(token) + r"(?:[ \t]+.*)?$", conf, re.M))
        add("dhcpcd-runtime", token, "manの個別記述とif-options.cの初期化を参照",
            current or "未指定。上流の既定/検出に従う", source, evidence)
    kernel = build / "build/linux-custom"
    kcurrent = assignments(read(kernel / ".config"))
    brcurrent = assignments(read(build / ".config"))
    directories = ("net/wireless", "net/mac80211", "drivers/net/wireless/broadcom/brcm80211",
                   "drivers/cpufreq", "drivers/cpuidle", "drivers/base/power", "kernel/power",
                   "drivers/thermal", "net/bluetooth", "drivers/bluetooth", "drivers/gpu/drm/vc4",
                   "drivers/media/i2c", "drivers/usb/core", "drivers/opp")
    paths = {p for d in directories for p in (kernel / d).rglob("Kconfig*") if p.is_file()}
    paths.update(kernel / p for p in ("kernel/time/Kconfig", "kernel/Kconfig.hz", "kernel/Kconfig.preempt", "drivers/base/Kconfig"))
    for path in sorted(kernel.rglob("Kconfig*")):
        if not path.is_file():
            continue
        text = path.read_text()
        selected = [(token, block) for token, block in kconfigs(text)
                    if path in paths or token.startswith("PM") or token == "ENERGY_MODEL"]
        if not selected:
            continue
        read(path)
        for token, block in selected:
            default = re.findall(r"^\s*(?:def_bool|def_tristate|default)\s+([^\n]+)", block, re.M)
            add("kernel:" + str(path.relative_to(kernel)), "CONFIG_" + token,
                " | ".join(default) or "明示defaultなし。型・依存・select/choiceに従う",
                kcurrent.get("CONFIG_" + token, "生成.configに項目なし"),
                LINUX + str(path.relative_to(kernel)), block)
    for directory in directories[:2] + ("drivers/net/wireless/broadcom/brcm80211/brcmfmac",):
        for path in sorted((kernel / directory).rglob("*.c")):
            text = path.read_text()
            matches = list(re.finditer(r"\bmodule_param(?:_named|_string|_array|_array_named|_cb|_cb_unsafe)?\s*\(\s*(\w+)\s*,", text))
            if matches:
                read(path)
            for match in matches:
                add("module:" + str(path.relative_to(kernel)), match[1],
                    "C宣言の初期値と条件をevidenceで確認", "製品で明示指定なし。実行時未採取",
                    LINUX + str(path.relative_to(kernel)),
                    text[max(0, text.rfind("\n", 0, max(0, match.start() - 180))):text.find(";", match.end()) + 1])
    fwroot = next((build / "build").glob("brcmfmac_sdio-firmware-rpi-*"))
    for path in sorted((fwroot / "firmware/brcm").glob("brcmfmac434*.txt")):
        if not re.match(r"brcmfmac434(?:30|36s)(?:-|\.|$)", path.name):
            continue
        target = build / "target/lib/firmware/brcm" / path.name
        current = assignments(read(target)) if target.is_file() else None
        for token, value in assignments(read(path)).items():
            add("nvram:" + path.name, token, value,
                current.get(token, "targetにこのkeyなし") + "（収録あり。実機の選択fileは未採取）" if current is not None else "このfile名ではtarget未収録",
                FW + str(path.relative_to(fwroot)), "固定fileの値。firmware内部既定と区別")
    for package in ("wpa_supplicant", "dhcpcd", "powertop", "linux-tools", "iw", "wireless-regdb", "bluez5_utils"):
        read(ROOT / "vendor/buildroot/package" / package / (package + ".mk"))
        for token, block in kconfigs(read(ROOT / "vendor/buildroot/package" / package / "Config.in")):
            default = re.findall(r"^\s*default\s+(.*)", block, re.M)
            add("buildroot:" + package, token, " | ".join(default) or "n（依存・selectで変わる）",
                brcurrent.get(token, "生成.configに項目なし"), BR + package + "/Config.in", block)
    for path in (ROOT / "board/cardputerzero/config.txt", ROOT / "board/cardputerzero/cmdline_rootfs_a.txt",
                 ROOT / "board/cardputerzero/linux.fragment",
                 kernel / "arch/arm/boot/dts/broadcom/bcm2710-rpi-cm0.dts",
                 kernel / "arch/arm/boot/dts/broadcom/bcm2837.dtsi"):
        read(path)
    for path in (build / "images/bcm2710-rpi-cm0.dtb", build / "images/bcm2710-rpi-3-b.dtb"):
        hashes[str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result, hashes


def version_diff(build, latest):
    inputs = {}
    texts = {}
    for version in ("2.12", "2.12.2"):
        directory = latest / ("wpa_supplicant-" + version)
        files = ("wpa_supplicant/config.c", "wpa_supplicant/defconfig",
                 "wpa_supplicant/Makefile", "src/common/version.h")
        contents = {name: (directory / name).read_bytes() for name in files}
        header = contents["src/common/version.h"].decode()
        match = re.search(r'^#define VERSION_STR "([^"]+)"', header, re.M)
        if not match or match[1] != version:
            raise ValueError(f"expected wpa_supplicant {version}: {directory}")
        inputs[version] = {name: hashlib.sha256(content).hexdigest()
                           for name, content in contents.items()}
        texts[version] = {name: content.decode() for name, content in contents.items()}
    before, after = texts["2.12"], texts["2.12.2"]
    changes = {"wpa-inputs": inputs}
    for name in ("ssid_fields", "global_fields"):
        old = fields(before["wpa_supplicant/config.c"], name)
        new = fields(after["wpa_supplicant/config.c"], name)
        changes[name] = dict(added=sorted(new - old), removed=sorted(old - new))
    old = set(re.findall(r"\bCONFIG_[A-Z0-9_]+", before["wpa_supplicant/defconfig"] + before["wpa_supplicant/Makefile"]))
    new = set(re.findall(r"\bCONFIG_[A-Z0-9_]+", after["wpa_supplicant/defconfig"] + after["wpa_supplicant/Makefile"]))
    changes["wpa-build"] = dict(added=sorted(new - old), removed=sorted(old - new))
    old = build / "build/dhcpcd-10.5.2/src/if-options.c"
    new = latest / "dhcpcd-10.5.3/src/if-options.c"
    old_tokens = set(re.findall(r'\{\s*"([^"]+)"', table(old.read_text(), "cf_options")))
    new_tokens = set(re.findall(r'\{\s*"([^"]+)"', table(new.read_text(), "cf_options")))
    changes["dhcpcd-runtime"] = dict(added=sorted(new_tokens - old_tokens), removed=sorted(old_tokens - new_tokens))
    changes["archives"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                           for p in sorted(latest.glob("*.tar.*"))}
    return changes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--latest-dir", type=Path)
    args = parser.parse_args()
    actual, sources = collect(args.build.resolve())
    for name, prefixes in {"network": ("wpa-", "dhcpcd-", "buildroot:"),
                           "kernel": ("kernel:", "module:"), "nvram": ("nvram:",)}.items():
        path = DEST / ("power-" + name + "-options.csv")
        selected = {k: v for k, v in actual.items() if k[0].startswith(prefixes)}
        if args.record:
            with path.open("x", newline="") as stream:
                writer = csv.DictWriter(stream, COLUMNS, lineterminator="\n")
                writer.writeheader()
                writer.writerows(selected[k] for k in sorted(selected))
        else:
            with path.open() as stream:
                compare(selected, list(csv.DictReader(stream)))
            print(f"POWER_OPTIONS surface={name} rows={len(selected)} missing=0 extra=0")
    provenance = DEST / "power-option-sources.json"
    if args.record:
        with provenance.open("x") as stream:
            json.dump(sources, stream, indent=2, sort_keys=True)
            stream.write("\n")
    elif json.loads(provenance.read_text()) != sources:
        raise ValueError("source/configuration hash drift")
    else:
        print(f"POWER_OPTION_SOURCES=PASS files={len(sources)}")
    if args.latest_dir:
        changes = version_diff(args.build, args.latest_dir)
        path = DEST / "power-version-diff.json"
        if args.record:
            with path.open("x") as stream:
                json.dump(changes, stream, indent=2, sort_keys=True)
                stream.write("\n")
        elif changes != json.loads(path.read_text()):
            raise ValueError("latest version inventory drift")
        else:
            print("POWER_VERSION_TOKEN_DIFF=PASS")


if __name__ == "__main__":
    main()
