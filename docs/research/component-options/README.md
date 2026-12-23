# 固定コンポーネントの機能・設定・引数

[RESEARCH](../../../RESEARCH.md)へ戻る。

[R17/R18・P2-2の段階1照合](stage1.md)に、現行選択の採用表、再照合手順、確認範囲と残件を記録する。
[段階2](stage2.md)では、製品ビルドの実効引数とELF・配布物を照合する。
[段階3の実験記録](../../experiments/2026-12-18-t57-stage3-reduction.md)では、不要機能を減らす候補ごとに構成と生成物を比較する。

2026-12の製品kernel/BR2の全symbol値と強化候補は[安全性調査](../security/kernel-hardening-2026-12.md)を参照する。従来の表は当時の採取条件のまま保持する。

2026-12-09に承認したkernel・mount制限は[採用表](kernel-hardening-decisions.csv)と
[製品契約](../../design/kernel-security.md)に記録する。全optionの旧採取値とは別に扱う。

[2026-12監査の不足と4段階PR](audit-gaps.md)に、最新の全package/実効compile・link・既定値と旧inventoryの差をまとめる。全optionの採否完了という意味ではない。R17/R18/P2-2で記録、証拠、削減、最適化を分ける。

## 何が分かるか

固定した版のsource、正規化した設定、Buildrootの変数展開、CIの生成物、SDKとOCIのhelpを照合した。固定時点の採取では製品設定や依存版を変更していない。後日のtimezone採用は別の記録とし、機能・設定面・現行値・候補の効果と背反・追加検証を、以下の本文と台帳に分ける。

| 主題 | 本文 |
|---|---|
| 有線・Wi-Fi同時接続と製品全体の省電力（調査のみ、動作変更なし） | [推奨・判断事項・QEMU事前検証案](power-management.md)、[network重点表](power-dual-network.md)、[全optionと再照合](power-inventory.md) |
| 署名済み無線規制データベース | [固定版・署名鍵・国設定の採否](wireless-regdb.md) |
| Unbound 1.26.3・DoT専用resolver（段階3まで実装済み。RFC 5011の長期rolloverは未確認） | [採否と設定](unbound.md)、[全build option](unbound-build-options.csv)、[全runtime option](unbound-runtime-options.csv) |
| NTS・RTC | [採否](nts-time.md)、[全build option](nts-build-options.csv)、[実験](../../experiments/2026-12-08-nts-time-sync.md) |
| P1 stage 1のWi-Fi・DHCP・DNS | [候補と採否](network-stage1.md)、[全build option](network-build-options.csv)、[検証記録](../../experiments/2026-12-08-p1-network-privsep.md) |
| DHCP・RAの利用optionとprivacy | [設定の採否と検査の境界](dhcp-limits.md)、[全wire option](dhcp-wire-options.csv)、[検証記録](../../experiments/2026-12-14-p1-dhcp-limits.md) |
| R07の通信前firewall | [nftablesとiptables-nft、build optionとkernelの採否](nftables.md)、[検証記録](../../experiments/2026-12-08-r07-firewall.md) |
| R02 PR2のsudo・yescrypt・認証状態（target確認中） | [採否と設定](sudo-auth.md)、[sudoの14機能群](sudo-auth-options.csv)、[libxcryptの6機能群](libxcrypt-auth-options.csv) |
| RAUC streamingのhybrid TLS優先 | [system Groupsとcurl handleの比較・採否](rauc-tls-groups.md)、[実接続とQEMUの記録](../../experiments/2026-12-08-rauc-tls-groups.md)。SECLEVEL=2と証明書検証は維持 |
| Buildroot 2026.11とBootlin 2026.08-1への更新 | [新option・既定値・defconfig正規化の採否](buildroot-202611.md)、[比較実験](../../experiments/2026-12-07-buildroot-202611.md)。完了条件と未確認は実験記録で区別 |
| cryptsetup 2.8.9のsecurity修正・新option・OPAL互換性 | [全release noteの分類と採否](cryptsetup-2.8.9.md)、[更新検証](../../experiments/2026-11-26-cryptsetup-2.8.9.md) |
| OpenSSLのCMP・QUIC・SSL trace・compressionの限定比較 | [利用者・全38 symbol](openssl-features.md)、[cold full build実験](../../experiments/2026-11-23-openssl-features.md) |
| kbdのtool配送・loadkeys保持とBusyBoxの区別 | [選択肢と採否](kbd.md)、[容量・QEMU比較](../../experiments/2026-11-23-kbd-tools.md) |
| 端末側SSH clientのOpenSSH・Dropbear・PuTTY比較 | [比較条件・採否](ssh-client.md)、[全抽出option](ssh-client-options.csv)、[実験記録](../../experiments/2026-11-23-ssh-client-compare.md)。製品未導入です |
| RAUC 1.15.2の全build・設定・manifest・CLI・Kconfigと採否 | [棚卸しと再照合](rauc.md)、[全採否表](rauc-options.csv)、[抽出記録](rauc-inventory.json)。承認済みの[導入契約](../../design/rauc-update-contract.md)と、未実装・OPENを区別 |
| 2026-11-13の利用者判断と未実装・未決定の区別 | [製品方針](../../design/product-decisions.md)。seed非保存・初回zram・速度優先・更新移行までのCMS／CLI維持・legal-info補足collector・DEFAULTとML-KEM維持を決定。ML-DSA／SLH-DSA削除は署名移行時に判断。`/data`の具体値は未決定 |
| OpenSSL 3.5.9の最小化調査・C1採用・ARM最適化案 | [現状・採否・設定](openssl-minimal.md)、[全option表](openssl-minimal-options.csv) |
| PQCとhybrid TLS groupsの判断資料（維持を決定） | [DEFAULT・consumer・HNDL・選択肢と決定](openssl-pqc-groups.md)、[5構成の容量とVM／QEMU実験](../../experiments/2026-11-13-pqc-groups.md) |
| Buildroot、GCC、binutils、外部SDK、共通flags、PIE・RELRO・LTOの適用範囲 | [Buildroot・toolchain](buildroot-toolchain.md) |
| kernel Kconfig、compile、cmdline、module、sysctl、DeviceTree、firmware | [kernel・firmware](kernel-firmware.md) |
| RAID6 PQの起動時benchmark、Btrfsとの依存、固定版とmainlineの差 | [PQ選択のoption](raid6-pq.md) |
| target 18件、BusyBox、glibc、OpenSSL、util-linux、network・保守command | [ユーザー空間](userspace.md)、[OpenSSL系列差](openssl-series.md) |
| timezoneの既定値、tzdataの収録範囲、host-zicの引数 | [timezone](timezone.md)。2026-11-12に追加した採用記録で、下の固定時点の18件の採取結果とは別です |
| host 49件、configure、Meson/Make等、圧縮、FS・disk image生成 | [host・image生成](host-image.md) |
| 開発用OCI、APT、pip/Go、CI tools、Actionsとrunner | [OCI・CI tools](ci-tools.md) |
| 取得元・hash、母集団、失敗試行、同じ入力での再生成、検査の範囲 | [採取・再生成](reproduction.md) |

## 台帳

| 資料 | 件数・単位 | 読む際の制限 |
|---|---|---|
| [packages.csv](packages.csv) | 67 component。target 18、host 49 | 全78 show-info recordsのうちvirtual 8、rootfs 3を除いたもの。SBOMは`bom-ref`で結合 |
| [package-variables.json](package-variables.json) | 上記componentごとの採取変数 | 全Make変数ではない。raw/expandedを分離。未解決の`PKG`・`$@`を実際のbuild commandとしない |
| [common-variables.json](common-variables.json) | 共通flags・wrapperの7変数 | wrapper・package・kernelの追加と上書きを含む最終compile logではない |
| [buildroot-symbols.csv](buildroot-symbols.csv) | 8,376 symbol宣言行 | source path・行番号と正規化値。未選択branchや重複宣言を含み、depends/default/select/helpの全条件を解決した表ではない |
| [gcc-options.csv](gcc-options.csv) | 1,779 option/category照会行 | GCC 14.3.0へ`-Q -Os -mcpu=cortex-a53`。5 categoryを別々に採取。同じoptionの重複と空欄を保つ |
| [kernel-config.csv](kernel-config.csv) | CI生成物の最終6,836 symbol | 全kernel Kconfig宣言ではない。moduleのロード、policy適用、実機動作は別 |
| [configure-options.csv](configure-options.csv) | 28 sourceのhelpから1,776行 | 最初の説明行。wrapped help・既定値・条件や非Autoconfの全設定を網羅しない |
| [apt-surfaces.csv](apt-surfaces.csv) | 固定amd64 OCIの231 package | 機能概要、homepage、実行file・設定・manualのpath。pip/Go/直接導入binaryを含む全imageのSBOMではない |
| [source-archives.json](source-archives.json) | legal-infoの56 archive | sourceのpath・bytes・SHA-256。licenseの適合や全source利用許諾の解決済みという意味ではない |
| [provenance.json](provenance.json) | 入力hash・版・OCI・artifact・helpの終了状態 | 新しく正規化した設定、過去のCI生成物、host helpの証拠を分離 |
| [verification.csv](verification.csv) | 5回・35照合のhash・bytes・判定 | 変換の再現性の確認。製品imageのbit単位再現性ではない |

`not-recorded`は無効ではなく、正規化した設定に値がなかったことを表す。`n`は明示された無効行、`withheld`は秘密値になり得るsymbolの非公開扱い。空欄、未収録、対象外、選択不可も混同しない。Buildrootのsymbolが`y`でも、上流の既定無効機能がenableになるとは限らない。

## 調査の境界と続く作業

これは固定時点の設定調査であり、全optionの意味解析、全compile/link引数の実行記録、全commandの実行試験、全componentの代替比較の完了ではない。実機、TLS・provider、libc tunables、firewall/LSM policyの実行時確認も別の試験が必要である。kernel module/sysctlの過去の値は、[取得時の版とQEMU条件](../tuning/tunables-defaults.md)を保って参照する。

未リリースで互換性維持が不要という方針に沿い、不要機能・旧暗号の削減、build/runtimeの権限分離、SDK内包物のSBOM、同名commandの引数差を優先的に検討する。採否は追加の比較・測定へつなげ、台帳の行数だけを理由に「全て検証済み」としない。
