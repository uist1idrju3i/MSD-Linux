#!/usr/bin/env python3
"""Export a read-only inventory from the two native Kconfig parsers."""
import argparse
import collections
import csv
import hashlib
import json
import re
from pathlib import Path


COLUMNS = ("symbol", "value", "origin", "category", "security_relevant", "decision", "reason",
           "type", "source", "line", "recorded_in_config", "direct_dependency")
OVERRIDES = {
    "CONFIG_DEVMEM": ("needs-user-decision", "物理memoryへのroot accessを除くnを推奨。手動MMIO診断を失うため要承認。"),
    "CONFIG_STRICT_DEVMEM": ("needs-user-decision", "DEVMEMを残す場合はyを推奨。RAMへの直接accessを制限するがdebug用途を狭める。"),
    "CONFIG_IO_STRICT_DEVMEM": ("needs-user-decision", "DEVMEMを残す場合はyを推奨。使用中MMIOへのaccessを制限しdriver診断に影響する。"),
    "CONFIG_DEBUG_FS": ("keep", "当面yを保持。debugfs filesystem登録の制限を先に比較しdriver内APIを一括削除しない。"),
    "CONFIG_DEBUG_FS_ALLOW_ALL": ("needs-user-decision", "DISALLOW_MOUNTへの変更を推奨。rootが後からmountする診断手順が変わる。"),
    "CONFIG_DEBUG_FS_DISALLOW_MOUNT": ("needs-user-decision", "yを第一候補とする。APIを保持してfilesystem登録を除く。debugfs=no-mountの実験が先。"),
    "CONFIG_DEBUG_FS_ALLOW_NONE": ("keep", "nを保持。driverのnode作成まで拒否するためDISALLOW_MOUNTより影響が大きい。"),
    "CONFIG_BPF_SYSCALL": ("needs-user-decision", "通常製品でのloaderは未検出。nを候補とし管理者のBPF診断を失う判断を先に求める。seccompとは別。"),
    "CONFIG_BPF_JIT": ("needs-user-decision", "BPF全廃とは別に判断。単独nはclassic BPFにも性能影響があり未測定。"),
    "CONFIG_BPF_JIT_ALWAYS_ON": ("needs-user-decision", "eBPFを残す場合はyが候補。interpreterを除くがJITをruntimeに停止できなくなる。"),
    "CONFIG_BPF_UNPRIV_DEFAULT_OFF": ("keep", "yを維持。unprivileged_bpf_disabledの初期値は2で管理者は再有効化可能。1への不可逆lockとは異なる。"),
    "CONFIG_MAGIC_SYSRQ": ("keep", "yを維持。配送powerfail moduleのhandle_sysrq(u)が使用する。廃止は回復経路の再設計が先。"),
    "CONFIG_MAGIC_SYSRQ_SERIAL": ("needs-user-decision", "nを候補とするがserial BREAKによる物理診断を失うので要承認。"),
    "CONFIG_MAGIC_SYSRQ_DEFAULT_ENABLE": ("needs-user-decision", "0x20を候補とする。powerfailのremount bitを残しkeyboard/serialの他操作を削る。0は採用しない。"),
    "CONFIG_MAGIC_SYSRQ_SERIAL_SEQUENCE": ("keep", "現在の空文字を維持。serial経路自体の採否を先に決める。"),
    "CONFIG_SECURITY_APPARMOR": ("keep", "yを維持。profile loaderとenforce policyはrepoで未統合であり有効化だけを保護と数えない。"),
    "CONFIG_SECURITY_LANDLOCK": ("keep", "yを維持。専用rulesetを適用するcallerは未統合。将来のsandbox ABI基盤を保持する。"),
    "CONFIG_LSM": ("keep", "既存の順序を維持。文字列内の無効LSMは有効化されない。順序とpolicyの変更は別の拒否試験が必要。"),
    "BR2_TARGET_ENABLE_ROOT_LOGIN": ("candidate-change", "R02承認済みの製品root lockとの差。基準mainにはPR2が未包含。今回設定は変更しない。"),
    "BR2_TARGET_GENERIC_ROOT_PASSWD": ("candidate-change", "基準mainの空password設定。承認済みR02のlocked rootへ接続する項目であり新しい緩和を認めない。"),
    "BR2_ROOTFS_USERS_TABLES": ("candidate-change", "承認済みmuromi 1000:1000のusers tableをR02で接続する。今回のmain基準の値を保持して記録する。"),
}


def config_values(path, prefix):
    result = {}
    for line in Path(path).read_text().splitlines():
        match = re.fullmatch(rf"({prefix}\w+)=(.*)", line)
        off = re.fullmatch(rf"# ({prefix}\w+) is not set", line)
        if match:
            name, value = match.groups()
            result[name] = json.loads(value) if value.startswith('"') else value
        elif off:
            result[off[1]] = "n"
    return result


def native_rows(path, prefix):
    result = {}
    with Path(path).open() as stream:
        for row in csv.DictReader(stream):
            name = prefix + row["symbol"]
            if name in result:
                raise ValueError(f"duplicate: {name}")
            row["symbol"] = name
            result[name] = row
    if not result:
        raise ValueError("empty native inventory")
    return result


def coverage(native, recorded):
    missing = sorted(recorded.keys() - native.keys())
    mismatches = {s: [v, native[s]["value"]] for s, v in recorded.items()
                  if s in native and v != native[s]["value"]}
    if missing or mismatches:
        raise ValueError(json.dumps({"missing": missing, "mismatches": mismatches}, ensure_ascii=True))


def classify(name, source, checks):
    if name.startswith("CONFIG_"):
        category = "/".join(source.split("/")[:2]) or "kernel"
        relevant = name in checks or name in OVERRIDES or bool(re.search(
            r"^(security|crypto|net)/|^fs/(crypto|verity)/|CONFIG_(SECURITY|SECCOMP|AUDIT|KEYS|NAMESPACES|USER_NS|NET_NS|KEXEC|MODULE|DEVMEM|STRICT_|BPF|HARDEN|FORTIFY|RANDOMIZE|STACKPROTECTOR|FS_ENCRYPTION|FS_VERITY|DM_CRYPT|DM_VERITY|EXECMEM|MEMFD|KPROBE|FTRACE|KALLSYMS|DEBUG_FS|ARM64_(PAN|UAO|BTI|PTR_AUTH|MTE))", source + " " + name))
    else:
        category = source.split("/")[0] or "environment"
        relevant = name in OVERRIDES or bool(re.search(
            r"(FORTIFY|SSP|RELRO|PIC_PIE|PASSWORD|ROOT_PASSWD|ROOT_LOGIN|USERS_TABLES|SELINUX|APPARMOR|SECCOMP|AUDIT|IMA|TPM|CRYPT|OPENSSL|GNUTLS|MBEDTLS|WOLFSSL|LIBRESSL|SUDO|POLKIT|DROPBEAR|OPENSSH|IPTABLES|NFTABLES|VPN|STRONGSWAN|PAM|LIBCAP|HARDEN|DM_VERITY|RAUC|TRUSTED|SIGNATURE|CA_CERTIFICATES)", name))
    return category, relevant


def export(native_dir, checker, output, root, kernel_defconfig):
    checks = {c["option_name"]: c for c in json.loads(checker.read_text()) if c["type"] == "kconfig"}
    output.mkdir()
    report = {}
    all_files = {}
    for domain, filename, prefix, config_prefix, explicit_path in (
        ("kernel", "linux", "CONFIG_", "CONFIG_", root / "board/cardputerzero/linux.fragment"),
        ("buildroot", "buildroot", "", "BR2_", root / "configs/msd_cardputerzero_defconfig"),
    ):
        native = native_rows(native_dir / f"{filename}-symbols.csv", prefix)
        recorded = config_values(native_dir / f"{filename}.config", config_prefix)
        context = {}
        if domain == "buildroot":
            identity = "BR2_EXTERNAL_MSD_VERSION"
            if identity in recorded and identity in native and native[identity]["value"] != recorded[identity]:
                context[identity] = {"saved": recorded[identity], "reparsed": native[identity]["value"]}
                native[identity]["value"] = recorded[identity]
        coverage(native, recorded)
        explicit = config_values(explicit_path, config_prefix)
        upstream = config_values(kernel_defconfig, "CONFIG_") if domain == "kernel" else {}
        rows = []
        for name, item in sorted(native.items()):
            source = item["source"].removeprefix("/work/vendor/buildroot/").removeprefix("/work/")
            if source.startswith("output-"):
                source = "generated/" + Path(source).name
            category, relevant = classify(name, source, checks)
            decision = "keep"
            prompt = item["prompt"].encode("ascii", "backslashreplace").decode() or name
            state = "依存不成立" if item["direct_dependency"] == "0" else "依存充足"
            if relevant:
                reason = f"{name}: {prompt}。現値={item['value'] or 'empty'}、{state}。"
                if name in checks:
                    check = checks[name]
                    reason += f"checker {check['reason']} / {check['check_result']} / 期待={check['desired_val']}。"
                    if not check["check_result_bool"]:
                        decision = "needs-user-decision"
                        reason += "強制変更せず機能・debug・性能との両立を個別に試験する。"
                elif item["value"] == "n" or item["direct_dependency"] == "0":
                    reason += "この機能を自動追加せず現在の未搭載・非適用状態を維持する。"
                else:
                    reason += "有効な保護・暗号・通信機能の削除はconsumer単位の試験が先。維持は安全性の保証ではない。"
            else:
                reason = f"{category}群: 現在のhardware・toolchain・package選択を維持。性能・容量の優劣は未測定。"
            if name in OVERRIDES:
                decision, reason = OVERRIDES[name]
                relevant = True
            if name in context:
                reason = ".config保存時のbuild識別子を記録。再読込時のgenerated Kconfigは別のworktree識別子を持つ。機能値の不一致とは分ける。"
            value = json.dumps(item["value"], ensure_ascii=True) if item["type"] == "string" or not item["value"] else item["value"]
            rows.append(dict(zip(COLUMNS, (name, value,
                "explicit:" + str(explicit_path.relative_to(root)) if name in explicit else "default:upstream-defconfig" if name in upstream else "default:Kconfig/select/environment",
                category, "y" if relevant else "n", decision, reason, item["type"], source,
                item["line"], "y" if name in recorded else "n", item["direct_dependency"]))))
        files = []
        for offset in range(0, len(rows), 1000):
            path = output / f"{domain}-{offset // 1000 + 1:02}.csv"
            with path.open("x", newline="") as stream:
                writer = csv.DictWriter(stream, COLUMNS, lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows[offset:offset + 1000])
            if path.stat().st_size > 1_000_000:
                raise ValueError(f"CSV too large: {path}")
            files.append(path.name)
            all_files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        report[domain] = {"symbols": len(native), "recorded": len(recorded),
            "not_recorded": len(native.keys() - recorded.keys()), "missing": 0, "parser_feature_mismatches": 0,
            "security_relevant": sum(r["security_relevant"] == "y" for r in rows), "context_identity_difference": context,
            "decisions": dict(collections.Counter(r["decision"] for r in rows)), "files": files}
    report["sha256"] = all_files
    (output / "inventory.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: {n: v for n, v in values.items() if n != "files"} for k, values in report.items() if k != "sha256"}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--checker", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--kernel-defconfig", type=Path, required=True)
    args = parser.parse_args()
    export(args.native.resolve(), args.checker, args.output, Path.cwd(), args.kernel_defconfig)
