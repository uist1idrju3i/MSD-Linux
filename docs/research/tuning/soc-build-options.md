# CM0向けのビルド設定と縮小候補

[元の文書](soc-memory-compression.md)へ戻る。

コンパイラーとBuildroot、カーネルの設定を変える場合の判断材料です。[出典と短い抜粋](soc-memory-compression.md#出典と短い抜粋)は元の文書にあります。

## Compiler・Buildroot・kernel option

| 設定 | 現状 |
|---|---|
| architecture / CPU | `configs/msd_cardputerzero_defconfig` は `BR2_aarch64=y`、`BR2_cortex_a53=y`。Buildroot 2026.08 の Bootlin selector / package file は stable 2025.08-1 を選び、GCC 14.3.0、binutils 2.43.1、glibc 2.41 の toolchain archive を指定します。Bootlin の最新 stable 2026.08-1 は GCC 15.3.0 ですが、この Buildroot source の選択版ではありません。CI 生成物内の compiler binary は未確認です。【一次】 |
| target optimization | defconfig は `BR2_OPTIMIZE_*` を選んでいません。Buildroot 2026.08 `Config.in` の既定は `BR2_OPTIMIZE_2`（`-O2`）。`BR2_TARGET_OPTIMIZATION` も指定なしです。 |
| CPU flags | `BR2_cortex_a53=y` は Buildroot CPU selection です。実際の compile command / toolchain wrapper から `-mcpu` / `-mtune` を採取できておらず、出力 flag は【未確認】です。 |
| LTO / debug / strip | defconfig に `BR2_ENABLE_LTO`、`BR2_ENABLE_DEBUG` はありません。Buildroot は LTO を選んだ package が明示対応する場合に限り使い、Config.in は build time が最大 5 倍になる場合を警告します。`BR2_STRIP_strip` は既定 `y` です。 |
| kernel | Buildroot は raspberrypi/linux commit `234188315037848e5b07d65b85d38edc64095caa` の `bcm2711` defconfig に `linux.fragment` を重ねます。fragment は `CONFIG_CC_OPTIMIZE_FOR_SIZE`、`CONFIG_CC_OPTIMIZE_FOR_PERFORMANCE`、Clang LTO、`DEBUG_INFO*`、FTRACE/KPROBES、KALLSYMS、printk の値を明記しません。生成後 `.config` の実効値は【未確認】です。 |
| localization / BusyBox | `board/cardputerzero/busybox.fragment` は `CONFIG_FSYNC=y` のみです。locale/BusyBox の追加選択はこの fragment からは確認できません。 |

Buildroot 2026.08 の `BR2_ENABLE_LTO` は package が明示対応する場合に限り有効です。`vendor/buildroot` で `BR2_ENABLE_LTO` の利用を確認できたのは `log4cplus`、`flutter-engine`、Cargo package infrastructure、`unbound`、`valgrind`、`fastd`、`netdata`、`wireshark`、`flutter-pi` です。toolchain が GCC LTO plugin / linker に対応する必要があり、external toolchain では package build がその能力を利用できることも要件です。MSD の build では LTO を有効化しておらず、実際の link invocation も未確認です。Buildroot は build time が通常の最大 5 倍になる場合があると警告します。Buildroot に package-wide PGO 設定は見つかりませんでした（2026.08 `Config.in`、manual、package 設定を検索）。GCC 14.3 docs では `-Os` は通常 size を増やさない `-O2` 最適化を使い、`-Oz` は `-Os` よりさらに size を小さくします。`-Oz` は選択 toolchain 版の GCC online manual にあります。【一次】

GCC 14.3 AArch64 options は `-mcpu=cortex-a53` を CPU tuning / architecture selection として文書化し、Cortex-A53 erratum 835769 / 843419 の修正 option も説明します。Buildroot defconfig は `BR2_cortex_a53=y` ですが、CI compiler command に実際に出る `-mcpu` / `-mtune` / erratum flags は【未確認】です。修正 option が命令列・binary size・速度に与える機種固有効果も測定していません。【一次】

Userland PGO の候補は GCC `-fprofile-generate` で instrument して代表 workload を動かし、収集した profile を `-fprofile-use` で再buildする方法です。GCC docs は並列実行時の `-fprofile-update`、build path を正規化する `-fprofile-prefix-path`、target から profile file を回収するための `GCOV_PREFIX` / `GCOV_PREFIX_STRIP` も説明しています。sampling 型 AutoFDO は `perf` sample を `create_gcov` で変換し、GCC `-fauto-profile` に渡す方式です。QEMU 収集は機能経路の profile には使えても、A53 実機の cache、周波数、SD・周辺機器の重みを代表しません。【一次】【推測】

Linux v6.18.57 の `arch/Kconfig` では `LTO_CLANG` が Clang compiler に依存します。GCC を選ぶ現行 external toolchain では kernel LTO を有効化できません。【一次】

Linux kernel 6.13 では Clang AutoFDO と Propeller の upstream 対応が merge されました（2024-11-30 の報道）。kernel docs は LLVM 17 以上を要求し、AutoFDO / Propeller の arm64 sampling を SPE または ETM 経由としています。upstream kernel integration は `CONFIG_AUTOFDO_CLANG` / `CONFIG_PROPELLER_CLANG` であり GCC kernel build には適用できません。Clang instrumentation PGO を Linux 5.14 に入れる提案は merge されず取り下げられたとの報道があり、後に merge された sampling 型 AutoFDO / Propeller と区別します。【一次・kernel docs】【二次・merge 報道】

この製品の起動に対する PGO/LTO の効果は【推測】です。zstd/xz 展開、暗号処理、アプリ処理の CPU-bound 区間には寄与する可能性があります。一方、起動全体には GPU firmware、SD 読込、driver probe、initcall が含まれます。条件が同一と確認できる Cortex-A53 / CardputerZero 向け LTO・PGO 効果の数値は【未確認】です。unused library の削除より `initcall_debug` などで遅い probe/initcall を特定する方が起動時間の調査に直結します。build size・boot ms は本リポジトリで未測定です。

### 削除・最適化候補

| 候補 | 現状 | 予想効果 | 主なリスク | 検証 |
|---|---|---|---|---|
| SquashFS XZ/LZ4 | fragment で `=y`、現在の image は ZSTD | kernel bytes は減る可能性。KiB / boot ms は【推測・未測定】 | 別 compressor image の起動・更新後の互換性 | 各 codec image を mount、update、A/B 起動し `Image` / `vmlinux` 差を記録 |
| EROFS | `CONFIG_EROFS_FS=y`。現 rootfs は SquashFS | kernel bytes は減る可能性、KiB / boot ms は【推測・未測定】 | 将来 rootfs 形式・recovery 手順 | EROFS mount consumer と update input を監査、削除 build を起動 |
| `CONFIG_OVERLAY_FS` | `=y`、`S03msd-etc-overlay` が使用 | 削除候補ではない | `/etc` の永続設定 overlay が動かない | 起動後 mount と `/data/etc` の反映を回帰試験 |
| kernel `CC_OPTIMIZE_FOR_SIZE` / `CC_OPTIMIZE_FOR_PERFORMANCE` | fragment に指定なし、生成 `.config` は未入手 | `Image` size / CPU time は【推測・未測定】 | boot CPU path や code-size / speed trade-off | 各 option を単独変更して build、機能・boot・CPU workload を測定 |
| `-O2` / `-Os`、LTO | userland は Buildroot `-O2` 既定、LTO 未選択 | image size / CPU time は【推測・未測定】 | build time、package ごとの LTO 対応差、再現性 | 同一 toolchain・config で A/B build、size・boot・CPU workload を比較 |
| GCC PGO / AutoFDO | Buildroot に共通 PGO option なし | hot userland path の CPU time は【推測・未測定】 | profile 収集・古い profile・環境依存・再現性 | 実機の代表 workload から profile を採り、同一条件で再計測 |
| Kernel AutoFDO / Propeller | Clang 17+ 向け、kernel は GCC toolchain | hot kernel path は【推測・未測定】 | 別 toolchain/patch、ETM/SPE 未確認、profile 運用 | まず実機 `perf` / trace 対応と boot bottleneck を確認 |
| LTO / PGO の運用コスト | 現在は未選択 | build time・profile collection・再現性に直接のサイズ / boot 効果なし | profile が実 workload とずれる、stale profile、CI 再現性 | build と profile の所要時間・採取条件・更新周期を記録 |

Kernel build と 2–3 候補の `vmlinux` / `Image` size 差は、現作業環境に生成済み kernel `.config` がなく、40 分以内に完了する build を見積もれないため実施しませんでした。実サイズ差は次の測定項目です。
