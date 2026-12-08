#!/usr/bin/env python3
import argparse
import ast
import csv
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
POLICY = {
    '--alltests': ('使わない', '--notestsでcross実行を止め、host回帰試験を別に行う'),
    '--check': ('使わない', 'configure時のcheck buildと製品cross buildを混ぜない'),
    '--enable-Werror': ('未指定', 'upstreamのwarning判定を製品固有の致命errorへ変更しない'),
    '--enable-warnings': ('未指定', 'upstreamとBuildroot toolchainのwarning既定を維持する'),
    '--disable-fuzz': ('未指定', 'GCCの製品cross buildではlibFuzzerを有効にせず、配送はntpdだけに限定する'),
    '--build-version-tag': ('未指定', '部品の固定版を維持し、製品版は既存os-releaseで示す'),
    '--build-desc': ('未指定', '製品版とsource同定は既存metadataで行う'),
    '--pyshebang': ('未指定', 'targetへPython scriptを配送しない'),
    '--python': ('host Python3', 'WAFを動かすhost依存でありtarget Pythonを選択しない'),
    '--pythondir': ('未使用', 'pylib=noneでtarget Python moduleを配送しない'),
    '--pythonarchdir': ('未使用', 'pylib=noneでtarget Python拡張を配送しない'),
    '--cross-compiler': ('TARGET_CC', 'Buildroot固定のAArch64 cross compilerを指定する'),
    '--cross-cflags': ('TARGET_CFLAGSとstd=gnu99', '既存の最適化・強化flagを維持する'),
    '--cross-ldflags': ('TARGET_LDFLAGS', 'Buildrootのlink flagを維持する'),
    '--disable-nts': ('使わない', '4 operatorの全peerでNTSを必須にする'),
    '--disable-droproot': ('使わない', 'ntpd自身の専用UIDへの降格を維持する'),
    '--enable-early-droproot': ('有効', 'network入力の処理より前に専用UIDへ降格する'),
    '--enable-seccomp': ('有効', '上流のsyscall allowlistを使う'),
    '--enable-pylib': ('none', '製品のPython製ntpq・ntpmonとntp moduleを配送しない'),
    '--disable-mdns-registration': ('有効', '時刻clientをmDNSで公開しない'),
    '--enable-debug': ('無効', '製品のdebug logと追加処理を増やさない'),
    '--disable-debug-gdb': ('有効', '配送binaryのdebug情報は不要'),
    '--enable-attic': ('無効', '保守対象外のtoolを配送しない'),
    '--enable-classic-mode': ('無効', 'NTP Classic互換のlog・設定を必要としない'),
    '--enable-debug-timing': ('無効', '周期的な測定・統計を増やさない'),
    '--enable-leap-smear': ('無効', '端末自身をsmear serverにしない'),
    '--enable-leap-testing': ('無効', '本番の暦とleap条件を緩和しない'),
    '--enable-mssntp': ('無効', 'Samba認証時刻serverは対象外'),
    '--refclock': ('未指定', 'RTCは起動の概略時刻だけに使い、quorumへ数えない'),
    '--list': ('未指定', 'refclock一覧表示はbuild時の診断のみ'),
    '--disable-doc': ('有効', 'targetへHTMLを配送しない'),
    '--enable-doc': ('無効', 'targetへHTMLを配送しない'),
    '--disable-manpage': ('有効', 'targetへmanualを配送しない'),
    '--enable-manpage': ('無効', 'targetへmanualを配送しない'),
    '--notests': ('target buildで有効', '実行不能なcross unit testとhost回帰試験を区別する'),
    '--nopyc': ('有効', 'NTPsecのtarget Python moduleを配送しない'),
    '--nopyo': ('有効', 'NTPsecのtarget Python moduleを配送しない'),
    '--nopycache': ('有効', 'NTPsecのtarget Python cacheを配送しない'),
    '--enable-python': ('無効', 'libseccompのPython bindingは不要'),
    '--enable-code-coverage': ('無効', '製品の周期的writeと測定用依存を増やさない'),
    '--enable-shared': ('有効', 'ntpdと同じ動的link方針でlibraryを共有する'),
    '--enable-static': ('無効', '不要なstatic archiveを配送しない'),
}
EXCLUDED = {'--enable-FEATURE', '--disable-FEATURE', '--with-PACKAGE', '--without-PACKAGE'}


def help_options(path):
    result = {}
    current = []
    for line in path.read_text().splitlines():
        if line.lstrip().startswith('-'):
            current = re.findall(r'--[A-Za-z][A-Za-z0-9_-]*', line.split('  ', 1)[-1])
            current = [token for token in current if token not in EXCLUDED]
            for token in current:
                result[token] = line.strip()
        elif line.startswith(' ' * 20):
            for token in current:
                result[token] += ' ' + line.strip()
        else:
            current = []
    return result


def ntp_defaults(source):
    result = {}
    for name in ('options.py', 'asciidoc.py'):
        tree = ast.parse((source / 'wafhelpers' / name).read_text())
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
                continue
            if call.func.attr != 'add_option':
                continue
            value = next((ast.literal_eval(k.value) for k in call.keywords if k.arg == 'default'), None)
            default = {None: '未指定', False: '無効', True: '有効', '': '空文字'}.get(value, str(value))
            for arg in call.args:
                if isinstance(arg, ast.Constant) and str(arg.value).startswith('--'):
                    result[arg.value] = default
    return result


def inventory(ntp_help, seccomp_help, source):
    rows = []
    defaults = ntp_defaults(source)
    for family, help_file in [('ntpsec-waf', ntp_help), ('libseccomp-configure', seccomp_help)]:
        for token, meaning in sorted(help_options(help_file).items()):
            decision, reason = POLICY.get(token, ('Buildroot既定', '汎用build操作・配置は既存のcross build規約に従う'))
            match = re.search(r'\[(?:[Dd]efault[:=]?)?([^\]]+)\]', meaning)
            default = defaults.get(token, match[1] if match else 'helpに明記なし')
            rows.append([family, token, meaning, default,
                         '利用可', '固定版のtokenを照合。最新版の全option差は未調査', decision, reason])
    for package in ('ntpsec', 'libseccomp'):
        text = (ROOT / 'vendor/buildroot/package' / package / 'Config.in').read_text()
        for token in re.findall(r'^config (BR2_\w+)', text, re.M):
            enabled = token in {'BR2_PACKAGE_LIBSECCOMP', 'BR2_PACKAGE_LIBSECCOMP_ARCH_SUPPORTS'}
            reason = {
                'BR2_PACKAGE_NTPSEC': '標準recipeはtarget Pythonを選択するため独自のC-only recipeを使う',
                'BR2_PACKAGE_NTPSEC_NTS': '標準package未選択。独自recipeでは上流既定のNTS有効を維持する',
                'BR2_PACKAGE_NTPSEC_CLASSIC_MODE': 'Classic互換のlog・設定は不要',
                'BR2_PACKAGE_NTPSEC_REFCLOCK_ALL': 'RTCは概略時刻だけに使いquorumの票にしない',
                'BR2_PACKAGE_LIBSECCOMP': 'ntpd上流のsyscall allowlistに必要',
                'BR2_PACKAGE_LIBSECCOMP_ARCH_SUPPORTS': 'AArch64で上流のseccomp backendを使える',
            }.get(token, '不要な補助toolとbindingを追加しない')
            rows.append(['Buildroot', token, '固定recipeのKconfig symbol', 'Config.in参照', '利用可',
                         'Buildroot固定版', 'y' if enabled else 'n', reason])
    for package in ('msd-ntpsec', 'msd-time'):
        text = (ROOT / 'package' / package / 'Config.in').read_text()
        for token in re.findall(r'^config (BR2_\w+)', text, re.M):
            rows.append(['product-Buildroot', token, '製品のNTS・RTC gate', 'n', '利用可',
                         '今回追加', 'y', 'C-only ntpdとfirewall・RTC gateを組み込む'])
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--ntp-help', required=True, type=Path)
    parser.add_argument('--seccomp-help', required=True, type=Path)
    parser.add_argument('--ntp-source', required=True, type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    rows = inventory(args.ntp_help, args.seccomp_help, args.ntp_source)
    table = ROOT / 'docs/research/component-options/nts-build-options.csv'
    if args.output:
        with args.output.open('w', newline='') as stream:
            writer = csv.writer(stream, lineterminator='\n')
            writer.writerow(['family', 'option', 'meaning_upstream', 'default', 'available',
                             'latest_change', 'decision', 'reason'])
            writer.writerows(rows)
    else:
        expected = {(r[0], r[1]) for r in rows}
        with table.open() as stream:
            actual = {(r['family'], r['option']) for r in csv.DictReader(stream)}
        assert actual == expected, (sorted(expected - actual), sorted(actual - expected))
        print(f'NTS_BUILD_OPTION_COVERAGE rows={len(rows)} missing=0 extra=0')


if __name__ == '__main__':
    main()
