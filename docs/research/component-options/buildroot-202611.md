# Buildroot 2026.11の追加optionと既定値

[option索引](README.md) / [依存監査](../dependencies/buildroot.md) /
[比較実験](../../experiments/2026-12-07-buildroot-202611.md)

## 対象と代替案

Buildroot `bbbdab36565d4941b6b0449a0eedb5aac8a10c2e`から
`fdd5941e9753447802dc5fdcd67da3fc31f86659`への更新である。
2026.08.xの保守終了に備えて2026.11を採用し、2027.02 LTSへの更新は別に監査する。
Yoctoや自前の更新frameworkへは置換しない。RAUC 1.15.2と製品のlayoutを維持する。
採否の成立確認は実験記録を参照し、optionの表だけで互換性を確認済みとはしない。

一次資料は固定refの[CHANGES](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/CHANGES)、
[OpenSSL](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/package/libopenssl/Config.in)、
[zstd](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/package/zstd/Config.in)、
[SquashFS](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/fs/squashfs/Config.in)、
[Linux](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/linux/Config.in)である。
上流Kconfig、recipe、実行時の設定は区別する。

## Buildrootで公開する変更

| Option・設定 | 既定・変更 | 製品の扱い・理由と再確認条件 |
|---|---|---|
| `BR2_DOWNLOAD_FORCE_CHECK_HASHES` | option自体は既存。2026.11ではhash file自体がない場合も失敗する | 有効にする。downloadを行うkernel・firmwareと外部packageのhashを省略しない。local方式はdownload archiveを作らないため、追跡sourceとgitlinkを別に固定する |
| `BR2_PACKAGE_LIBOPENSSL_ENABLE_TLS_DEPRECATED_EC` | 新しいKconfig。既定y。target Configureへ`no-tls-deprecated-ec`を渡せるようになった | 明示的にn。RFC8422で非推奨となったTLS groupを必要としない。ML-DSAやML-KEM、P-256/P-384、製品の優先group指定は別であり削除しない。相手に非推奨groupしかない要件が出た場合だけ再判断 |
| `BR2_PACKAGE_ZSTD_PZSTD` | 新設、既定n。C++とthreadを必要とする | nを維持。SquashFS生成はhostのmksquashfsで行い、targetに追加の圧縮CLIを配布する要件はない。targetで並列圧縮が必要になれば容量・RAMと実機速度を比較 |
| host-zstdのpzstd | hostでは常にbuild・installする。任意のsystem zlib/lzma/lz4検出を止める | recipeを採用。host依存の混入を減らす。targetのpzstd有効化とは別。製品の永続writeを追加しない |
| `BR2_TARGET_ROOTFS_SQUASHFS_VERITY` | 新設、既定n。verity hash treeとroot hashを別fileに生成する | nを維持。既存のRAUC verity bundleと、起動時dm-verityの信頼起点は別物。root hashの信頼できる配送・kernel/init・layoutまで設計してから採用を判断する |
| `BR2_TARGET_ROOTFS_SQUASHFS_VERITY_EXTRA_ARGS` | 上記有効時のveritysetup追加引数。既定空 | 上位optionを採用しないため指定しない。hash algorithmを今回のCMS digest判断と混同しない |
| `BR2_LINUX_KERNEL_LATEST_6_18`、`BR2_LINUX_KERNEL_LATEST_6_12`、`BR2_LINUX_KERNEL_LATEST_6_6`、`BR2_LINUX_KERNEL_LATEST_6_1`、`BR2_LINUX_KERNEL_LATEST_5_15`、`BR2_LINUX_KERNEL_LATEST_5_10` | LTS系列を選ぶ新しい選択肢 | 選ばない。Raspberry Piの固定tarballとboard hashを維持する。vanilla kernelへ替える要件が出た場合に再検討 |
| `BR2_LINUX_KERNEL_LATEST_SERIES` | 上記等が選ぶ内部helper。直接の利用者設定ではない | custom tarball構成では選ばれない。Linuxのhashは6.17の前後に整理されるが、boardの固定hashを削除しない |
| `BR2_LINUX_KERNEL_LATEST_CIP_RT_VERSION` | CIP 6.12で独立したRT選択肢を廃止。PREEMPT_RTはmainlineに統合済み | 旧新とも未選択。製品kernelの選択やRT設定を変えない |
| `BR2_PACKAGE_UTIL_LINUX_IRQTOP`、`BR2_PACKAGE_NCURSES`、`BR2_PACKAGE_SLANG` | irqtopとcfdiskでncursesに加えてslangを利用可能。irqtopはncursesなしならslangを選ぶ | irqtop/cfdiskを新しく選ばず、slangも追加しない。既存のpartx等には不要。対話disk管理を製品要件に含めるときに再比較 |
| 既定architecture | i386からAArch64へ変更 | 解決済みconfigは引き続き`BR2_aarch64=y`、`BR2_cortex_a53=y`。別architectureを採用した変更ではない |

SquashFS verityの二つのoptionは、filesystemの別hash成果物を作る設定である。
kernelのfs-verity機能や、既存RAUCのbundle用verity metadataと同じ設定とは扱わない。

## 上流機能と実行時設定

| 部品・機能 | 採否・理由 | 再確認条件 |
|---|---|---|
| GCC 15のC23既定、unionの`{0}`初期化、AArch64 ILP32非推奨 | C23への変更を互換性リスクとしてfull buildで確認する。LP64/Cortex-A53を維持し、`-fzero-init-padding-bits=unions`を全packageへ一律に追加しない | 実際に依存する初期化・build失敗が見つかった場合に呼出側と一次資料を確認 |
| GCCの`-flto-incremental=`、`-fdiagnostics-add-output=`、`-fdiagnostics-set-output=` | 利用しない。fresh製品buildと既存LTOの比較に別のcacheや診断成果物を混ぜない | 反復開発の時間・SARIFを独立に測る場合 |
| binutilsの`--build-id=xx`、`--image-base`、`--stats`、`--no-stats`、`LD_STATS` | 既存のlink方式を維持。新しいbuild-id形式や追加logは導入しない | binary識別方式、linker互換性、build時間を別途比較する場合 |
| glibcの`/etc/tunables.conf`、`glibc.elf.thp`、`glibc.cpu.aarch64_bti`、`LD_DEBUG=security`、`LD_PROFILE_OUTPUT` | 追加設定しない。A53にない拡張を要求せず、既定動作をまず比較する。profileやdebug logの永続writeを追加しない | 対象CPU変更、実機RAM・性能測定、管理用診断が必要になった場合 |
| zstd 1.6のlegacy format既定無効・API整理 | 上流recipeを維持。配布する現行SquashFSやRAUC bundleを過去のzstd frameの互換試験と扱わない | legacy圧縮fileを製品入力に含める場合 |
| libconfuse 3.4のraw section、include関数、binary/fixed-width整数、JSON形式list | host-genimageの既存config構文を維持。新しいparser機能を必要としない | image layoutやgenimage configの要求が変わる場合 |
| GLibのC11必須化、nanosecond timeout、GKeyFile masking/drop-in、新しい文字列・FD API | library更新を採用。RAUCの既存呼出を独自APIへ書き換えず、新たな設定fileやD-Bus serviceを追加しない | RAUC更新または当該APIを使う製品機能の追加時 |
| Python build/installer/packaging/setuptools/wheel | host Python 3.14、PEP 517の非隔離buildを維持。Python 3.10最低要件を満たす。`pkg_resources`削除、dry-run廃止、marker/metadata検証強化をfull buildで確認する | 新しいPython consumer・backendを選ぶ場合 |
| wheel `--local-version`、build `--quiet`・`--metadata`・build constraints・installer環境変数 | 指定しない。Buildrootが固定する非隔離backendを維持し、network installerや別環境を導入しない | frontend/isolated buildの方針を変える場合 |
| ccacheのremote helper、`@layout=local`、`--dry-run`、SARIF、C23 `#embed`検出 | 安全性修正を採用。共有downloadと既存local ccacheを利用し、新たなremote storageは設定しない | cache運用・診断を独立に変更する場合 |
| host-lzip 1.26の数値separator、`-h`/`--help`、`--list`の末尾data・size表示 | 展開用途を維持。人間向け表示のparseや新たなCLI指定を追加しない | inventory等が表示をparseする場合 |
| pyproject-hooks 1.3/1.3.3のbackend警告・例外・in-tree path検証 | 修正を採用し、backend変更はしない。Python 3.8以上の最低要件は満たす。subprocess_runnerをthread-safeと仮定しない。1.3.3は版・配布tagの同期だけでcode変更なし | frontendや並列backend呼出を変更する場合 |
| SDK Pythonのtail-call、free-threaded、experimental JIT、remote debug、slower-safety | 新しく選択しない。既定の安全flagもdisable-safetyで回避しない。製品にPythonを追加しない | SDKの再buildや新しいPython consumerが必要な時 |
| Pythonのforkserver・遅延annotation・pickle 5・tar data filter、3.14.5の世代別GC復帰 | 採用版の既定を維持。旧forkや無制限の展開へ戻さない。SDKとBuildroot host Pythonを区別 | 並列処理・annotation introspection・archive consumerを変更する時 |
| headersのopenat2/pidfd/close_range・GPIO v2・MTE等 | 宣言を含む5.10 UAPIを採用。新しい呼出・権限・kernel機能を有効化せず、A53へMTEを要求しない | 製品consumerが新APIを必要とする時 |
| builderのGDB LZMA/xxhash分岐、system-readline、Python zstd | 固定済みSDKを使い、独自のSDK再buildやtarget debugger追加はしない | debuggerやSDK構築の要件が変わる時 |
| host expatの64-bit size API・XML 1.0r5・xmlwfのbuffer/output変更 | 名前文字集合と安全側の既定を採用。Parse64等の新呼出・xmlwfの新入力は追加しない。未修正security警告を解決済みとしない | XML consumerや入力契約を変更する時 |

upstreamのoption追加をKconfigで新しく公開したoptionと数え直さない。
SDK内包物の追加API・option・既定値も[SDK監査表](../dependencies/buildroot-202611-sdk.md)で
採否と再確認の対象を分ける。host側の詳細は[最終監査](../dependencies/buildroot-202611-host.md)に記録した。
OpenSSL 3.5.9と3.5.10のConfigureはbyte一致し、既存の
[Configure表](openssl-configure.csv)と[最小化表](openssl-minimal-options.csv)の
3.5.9採取値を書き換えない。148 tokenの母集団と既定宣言は3.5.10にも共通である。
新しいKconfigで制御できる`tls-deprecated-ec`の製品判断だけは上表に分ける。

## defconfigの正規化

2026.11でolddefconfigとsavedefconfigを実行した。savedefconfigは
`BR2_DEFCONFIG`で指定する追跡fileへ保存する。別の`candidate/defconfig`は作らない。
順序はKconfig順へ変わり、既定値・selectで成立する明示行は省かれる。
architecture/CPU、BusyBox init、Image形式、gettyの有効化とconsole port、
firmware overlay、e2fsprogs fsck、OpenSSL provider、
util-linux、RAUC D-Bus/GPT無効は、解決済みconfigで以前の値を維持する。
packageの追加・削除はshow-info全106 entryで別に比較する。

意味を変える指定はhash強制の有効化、TLS非推奨groupの無効化、
不要になった版override指定の削除である。外部toolchainのGCC/headers能力symbol、
未選択packageの表示条件・legacy symbol、外部treeのpath/versionは別に全差分を保存する。
`BR2_PACKAGE_OVERRIDE_FILE`は既定の`$(CONFIG_DIR)/local.mk`へ戻る。
実験出力にlocal.mkがないことを確認し、別のoverrideを紛れ込ませない。
