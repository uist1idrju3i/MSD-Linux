# 全compile optionの監査不足と4段階のPR

[部品optionの索引](README.md) / [PR計画](../audit-plan.md) / [toolchain](buildroot-toolchain.md)

## 調べた範囲と未完の意味

現行選択と旧台帳の差は[段階1の部品照合](stage1.md)を参照する。部品行の照合と全optionの照合は区別する。

[段階4の基準](../../experiments/2026-12-19-t57-stage4-baseline.md)では、現行mainの実効引数と配布ELFを採取した。動的参照の有無と、個々の関数への保護の適用は区別する。
[スタック探査の実験](../../experiments/2026-12-19-t57-stage4-stack-clash.md)では、既定の64 KiB間隔と明示した4 KiB間隔を比較した。配布コードとQEMUでの動作を確認し、製品ヘルパー2本に4 KiB探査を採用した。
[カーネル割付時ゼロ化の実験](../../experiments/2026-12-19-t57-stage4-kernel-alloc.md)では、QEMUで回復と書き込みの条件を満たした。RT再計測では起動ごとにばらつきがあり、許容差も未設定のため、製品では無効のままとする。
[旧RT値の訂正](../../experiments/2026-12-19-t57-stage4-kernel-alloc.md#旧rt値比較から除外)では、一度の起床遅延が複数点に現れたため、旧値を比較から除外した。
[ページテーブル検査の実験](../../experiments/2026-12-20-t57-stage4-page-table.md)では、QEMUで回復とSD書き込みの条件を満たした。RTのA/A対照には起動間のばらつきがあり、候補のAで基準を超える最大遅延を記録したため、採用は保留する。
[解放時ゼロ化の実験](../../experiments/2026-12-20-t57-stage4-free-zero.md)では、QEMUで回復とSD書き込みの条件を満たした。測定した負荷では両スロットで解放時間が延び、RTの許容差も未設定のため、採用は保留する。
[DNS・時刻サービスの実験](../../experiments/2026-12-20-t57-stage4-daemons.md)でQEMUの実行時権限を採取した。[追試](../../experiments/2026-12-20-t57-stage4-dns-sysctl.md)は両スロットとも問い合わせ前のUnboundプロセス確認で停止した。sysctlは実効値を採取したが、設定変更は保留する。
[sysctl強化候補の製品試験](../../experiments/2026-12-20-t57-stage4-sysctl-candidate.md)では13項目を読み戻し、回復、DNS fixture、時刻同期を確認した。公開DNS試験は両スロットともプロセス確認で停止したため、設定の採用は保留する。
[R08の実行時権限](../../experiments/2026-12-21-r08-privilege-baseline.md)では、常駐プロセスの権限とFDを、起動・更新・回復時にだけ動くヘルパーの権限と分けて調べる。[HTTPS取得子の隔離](../../experiments/2026-12-21-r08-fetch-boundary.md)ではLandlockの適用、同じ隔離処理による禁止操作、製品入口でのABI無効対照を確認した。署名済みHTTPS完全更新とDNSの検証状況は同記録に残す。

2026-12-07監査C4の計画。既存の67部品、GCC1779照会、kernel6836 symbol、configure28 source/1776行等の機械inventoryは広いが、最新の全選択package・全実効引数・全既定値・全採否の記録ではない。option宣言、recipeの条件、実際に選んだ分岐、compiler wrapper、最終ELFを結ぶ記録が不足する。未検討を列挙したことを採否の決定とはしない。

現行sourceは`ee661c7d27392af886367ebb688fdbf40ca63bee`、参考生成物はBUILD_ID `922816928c5637fbdc07020dd445f109b7a90ff4-dirty`の旧測定用build。参考configのSHA-256はBuildroot `ffd3ae70f7b2fb7f08325192afc72ba562cc8ca6163ce6ae7e053a7de87a5365`、Linux `bf785f82835a3d139349735ab36a8b6c2901bc820bcacab88f5045cd2aabbdb2`、BusyBox `4f0f6ccc63f18b626f43a6270a3eddf23e6deca76fae5bad45ebfcfc41769e34`。本Dでは新規config正規化・buildをせず、古い生成物を最新mainの実効値とは呼ばない。

## 現行の採用と保留

現在の固定版は[Buildroot 2026.11とBootlin 2026.08-1](buildroot-202611.md)。製品と開発用で異なる設定は[段階3の生成物と試験](../../experiments/2026-12-18-t57-stage3-verification.md)と[ユーザー空間の構成](userspace.md)を参照する。下の表にある「現在の指定」は2026-12-07監査時の参考値であり、最新の製品構成には使わない。

段階4で採用した4 KiBのスタック探査は`msd-data-unlock`とDNSの対象ヘルパーに限る。カーネルの割付時／解放時のゼロ化、ページテーブル検査、候補sysctl、最適化や圧縮の候補は未採用。自動変数のゼロ初期化の全体適用も[試験結果](../../experiments/2026-12-19-t57-stage4-auto-var-init.md)を踏まえ見送った。カーネルの[A/B回帰検査](../../CI.md#sbomvexカーネル設定)が通っても、既存のFAILが解消したことや実機で動作したことを示さない。

## 共通のcompile switch

| 群 | 検討記録 | 現在の指定・参考値 | 未検討・未証明 | 安全・容量・性能の候補 |
|---|---|---|---|---|
| toolchain/BR2_*/ABI/CPU | buildroot-toolchain.md:19-27、buildroot-symbols.csv、alternatives/toolchains.md | 外部Bootlin stable2025.08-1、AArch64/A53/glibc、SDK GCC14 | SDK内部の全configure/library、BR2全宣言の個別採否、生成済みconfigとの差 | ABI/headers、内部toolchain/SDKの比較。別CPUの暗号命令を仮定しない |
| 最適化/CFLAGS/LDFLAGS | 同:24,32-35、gcc-options.csv、common-variables.json | BR2_OPTIMIZE_S、共通-Os/-g0、参考configのTARGET_OPTIMIZATION/LDFLAGS空 | 最後に勝つ-O、package上書き、GCC全項目の理由、実compile/link | 速度優先の-O2/O3をpackage別に比較。fast-math/CPU要件の一括変更はしない |
| SSP/FORTIFY/PIE/RELRO | 同:25-28、共通変数、固定BuildrootのMakefile.inとtoolchain-wrapper.c | FORTIFY3、参考値SSP strong/PIE/RELRO full。wrapperにSSP/-z relro/now | 全ELF/全関数の実効。Meson b_pie=false/OpenSSL no-pieだけでwrapperのPIEを否定できない | R24のELF監査へ接続。未適用binaryを先に特定しSSP-all等は測定後 |
| stack clash/CFI/BTI/PAC | buildroot-toolchain.md:46-67 | 共通flagsにstack-clash/cf-protection/branch-protectionなし。参考kernelのBTI/PAUTH architecture supportあり | A53のhardware enforcementは証明されない。ソフトCFIのLTO/LLVM/全ABI整合は未検討 | 対象compiler/archでstack-clashを比較。x86の-fcf-protectionをA53へ流用しない |
| LTO | 同:29,38-44 | BR2_ENABLE_LTO=yだが全packageに-fltoを渡さない。kernel LTO_NONE | 全language/asm/archive、pluginと最終linkの成立 | 小packageからcompile/link双方、build時間/RAM/debug/容量/速度を比較 |
| debug/strip/再現性 | toolchain、host-image.md、reproduction.md | 参考configはdebug無効/strip有効、kernel DEBUG_INFO_NONE。package stripと最終stripは別 | 全例外、debug別保存、SDK埋込みpath、実binaryの再現性 | release/debug artifact分離。stripだけでpath/秘密の除去を保証しない |
| kernel Kconfig | kernel-firmware.md、kernel-config.csv、boardのlinux.fragment | size最適化、SSP strong/FORTIFY/厳格RWX/PREEMPT_RT。参考configのDEBUG_KERNEL/DEBUG_FS/KALLSYMS_ALL=y | 旧6836 symbolは現行の全採否ではない。LSM列挙とpolicy実効は別 | RPi更新ごとに最終config/driver差、DEVMEM/debug/BPF/SysRqを検討 |
| kernel make flags | 固定Buildroot linux/linux.mk:160-194,390 | KCFLAGS=$(LINUX_CFLAGS)、ARCH/CROSS_COMPILE、KBUILD_*、条件付き警告抑制 | 全.o/.cmd、module/host helper/DTC、上流Makefileの追加flags | image/firmware/署名との対応を保存。userspace共通flagsのkernel適用を仮定しない |
| BusyBox全.config | userspace.md:5-32、Buildroot busybox.config、board fragment | fragment9項目の外にSUID/login/su、暗号、network applet等がある | 全appletの必要性/権限/flags、最終configの現在値 | sudo/dhcpcd導入後の重複とSUIDを削減。必須mount/sync/復旧を残す |

## 全選択packageの不足を埋める単位

根拠は既存`packages.csv`、`configure-options.csv`、`package-variables.json`、固定Buildrootの各`package/<name>/<name>.mk`、pkg-autotools/meson/cmake/generic framework。表の「記録あり」は全option採否の完了を意味しない。host/target、共通引数、上流既定、自動検出、実cache/config.statusと最終linkを別々に採る。

| 群 | 既存記録 | 現在のrecipe等 | 未検討と見直し候補 |
|---|---|---|---|
| OpenSSL host/target | openssl-minimal.md、openssl-pqc-groups.md、openssl-series.md | override3.5.9、target linux-aarch64/shared/threads/asm、enable-camellia/no-rc5/no-docs/no-tests/no-afalgeng等 | 古い「RAUC未選択」を更新。ENGINE/provider/旧算法のconsumer、CMP/QUIC/CLI/TLS-PSKを全照合。CMS/PQC/asmを容量だけで削らない |
| RAUC host/target | rauc.md、rauc-options.csv、2026-11-28実験 | target create/service/tests=false、GPT/PKCS11無効、network/streaming/JSON有効。hostは別 | 固有Meson18・共通8等の既存表は全依存の採否ではない。backend/handler/hook、全Meson共通option、wrapper/strip後のELFを確認 |
| cryptsetup | cryptsetup-2.8.9.md、storage設計 | OpenSSL/libargon2/blkid、SSH token/asciidoc無効、NLS条件 | 更新差分は検討済みだが既存configure31/Meson59/CLI163の全採否ではない。reencryption/OPAL/token/他形式と救援API/ABIを分離 |
| util-linux/e2fsprogs/kmod/kbd/libv4l | userspace.md、旧package/configure一覧、kbd.md | BR2条件でbinary/libraryを選択。参考util-linuxはblkid/fdisk/mount/smartcols/uuid/partx等、現defconfigにfsck/resize2fs残存 | RAUC/LUKS追加後の再正規化、不要library、e2fsprogs救援用途、font/plugin/変換を棚卸し。help採取を採否としない |
| btrfs-progs/lzo/zstd/target squashfs | FS選定とstorage option | btrfs-progsはbacktrace/Pythonなし、convertはe2fs依存、zstd/libudev/zoned条件。lzo CMake、他Make | 旧一覧にtarget追加分が不足。convert/zoned/圧縮backend/Make overrideを検討。mkfs/検査/救援を残し生成時間と起動時間を区別 |
| libcurl/CA | 配信設計とrecipe | NTLM/LDAPなし、OpenSSL/CA path、extra protocol条件。参考proxy/cookie/extra protocols有効、curl binaryなし | protocol/認証/resolver/cookie/proxy/CA trust全採否。HTTPS専用consumer向け削減を比較。入口のenv除去とlibrary削減は別 |
| GLib/json-glib/libffi/pcre2 | RAUC依存の記録 | GLib系Meson、FFI/PCRE Autoconf、gtk_doc/testsなし、introspection条件。GLib専用flags | 旧67部品の不足、GIO/module/regex JIT/FFI trampoline/実行memory、共通Mesonを調べる。ABIとRAUC必要API、sandboxを維持 |
| json-c/libnl/popt/libaio/libargon2/lvm2 | LUKS/streaming依存とrecipe | json-c CMakeでapps無効/extra libsなし。libnl test/CLI条件、Argon2/AIO Make、参考LVM standard install有効 | compiler/Make追加、Argon2 backend/threads/zeroizationを全照合。LVM CLI/libdevmapper分離、libnl削減。独自cryptoへ置換しない |
| MSD独自3 helper | msd-data-unlock/msd-console/msd-syncfs各.mk | TARGET_CC/CFLAGS/LDFLAGS。unlockに-Wall/-Wextra/-Werror/-pthread/-lcryptsetupと定数 | 警告ゼロは全hardeningの証明でない。PIE/RELRO/SSP、秘密memory/境界、共通flag変更後の全ELFを確認 |
| kernel/firmware/board | kernel-firmware.md、旧package一覧 | linux-custom、M5 module、rpi/brcmfmac firmware、DTB | prebuilt blobにCFLAGSを渡したとはしない。module Makefile/署名/Kconfig差、不要blobと全周辺の互換、hash/license/source対応 |
| init/skeleton/tzdata/urandom | userspace.md、timezone.md、製品決定 | ifupdown/initscripts/skeleton、urandom-scripts、tzdata/host-zic等。shell/dataのみもある | compile対象外の理由も記す。自動network起動、保存seed再混入、timezone選別、post-build最終状態を確認 |
| host build tools/library | host-image.md、旧package/configure一覧 | acl/attr、Autoconf/archive/Automake、Bison/Flex/m4、ccache/fakeroot/libtool/pkgconf、Meson/Ninja、Pythonとflit/installer/packaging/build/hooks/setuptools/wheel、gettext、Expat/FFI/archive/confuse/hiredis、kmod/patchelf/makedevs/skeleton等。HOST_CFLAGS=-O2/rpath | 全host依存/自動検出/共通Meson-CMake/Python bootstrap、source/脆弱性/再現性が不足。targetの-Os/PIEと混同せずtarget混入を確認 |
| host image/圧縮/hash tools | host-image.md、旧package一覧 | genimage/dosfstools/dtc/e2fsprogs/util-linux/mtools/squashfs、zlib/lz4/lzip/lzo/pigz/xz/zstd、blake3/xxhash。Make/Autoconf/CMake混在 | Make override、全backend/thread/RAM、host-target別の全採否が不足。識別hashと署名、host削減とtarget削減を分ける |

## R17/R18・P2-2の4段階

1. **記録だけのPR**: 最新固定版の全selected symbol、仮想package→実装、依存/recipe/上流option/既定値を旧inventoryと差分化。対象外理由と未取得を明記し、設定変更なしで採否の空欄を作る。
2. **証拠を結ぶPR**: [段階2の記録](stage2.md)に、製品ビルドのhost/target別実効引数、カーネルの記録、ELFと配布物の対応を示す。性能の比較は行わない。
3. **不要機能削減の小PR**: consumerと復旧を確認したpackageから変更。e2fsprogs/Btrfs convert、protocol/JIT/CLI/旧算法等を個別採否し、正常・空・拒否・故障時を回帰する。外部入力の攻撃面と容量を確認する。
4. **hardening/速度最適化の小PR**: SSP/FORTIFY/PIE/RELROの実効不足を先に埋め、stack-clash/CFI、package別-O2/O3/LTO等は同条件測定で判断。速度優先、512 MiB上限、build費用、互換と復旧を示し、trade-offは利用者へ提示する。

[段階1の追加照合](stage1-remainder.md)には、OCIの両arch・CIの間接参照・製品rootfsの母集団と照合限界を記録した。
[段階4の最適化候補の予備比較](../../experiments/2026-12-19-t57-stage4-optimization-screen.md)では、
`-O2`、部分LTO、SquashFSの候補を構築したが、製品の動作と速度の比較は未完了のため採用していない。
[最適化比較の製品基準](../../experiments/2026-12-20-t57-stage4-optimizer-baseline.md)では、現行構成のA/B起動と回復、読み出し、書き込みを測定した。
[OpenSSL・RAUCの `-O2` 比較](../../experiments/2026-12-20-t57-stage4-optimizer-o2.md)では、製品サイズの増加を確認し、採用を保留した。
[同じ範囲の `-Oz` 比較](../../experiments/2026-12-20-t57-stage4-optimizer-oz.md)では生成物の縮小を確認した。実機の性能は未計測で、採用を保留した。
[部分LTOの製品比較](../../experiments/2026-12-20-t57-stage4-optimizer-partial-lto.md)では、対象3本のELFの合計が縮小したが、rootfsと更新bundleのサイズは変わらなかった。採用は保留。
[SquashFS level 19の製品比較](../../experiments/2026-12-20-t57-stage4-optimizer-squashfs-level19.md)ではrootfsと更新bundleが縮小せず、採用を保留した。
[SquashFS 512 KiBの製品比較](../../experiments/2026-12-20-t57-stage4-optimizer-squashfs-512k.md)では生成物が縮小した一方、起動時の読み出しが増えたため、採用を保留した。
[コンパイラーの保護とCPU指定](../../experiments/2026-12-20-t57-stage4-compiler-options.md)では、`-fhardened` を予備試験で見送り、配布ヘルパー3本のCPU指定を追跡した。PGOは実機データ待ち。
R17/R18の静的棚卸しはR30全体の完成を待たず進められる。性能比較はR30の観測contractと入力/負対照を先に揃える。新しいbuildの許可、QEMU/実機の受入、固定版更新はこの文書だけでは実行しない。
