# OCI・CIツールの設定と監視

[調査の入口](README.md)へ戻る。

現行のAPT 245件とCIの直接参照は[段階1の部品照合](stage1.md)を参照する。以下の231件は旧版の採取記録。

## 231 APT packageと直接導入するtool

[APTの設定面の台帳](apt-surfaces.csv)は、固定した開発用OCIの231 packageについて、版、機能概要、upstream、実在する実行file・`/etc` file・manual pathを記録する。83 packageに実行file、35 packageに設定fileがあり、slim imageの中にはmanual fileは残っていなかった。packageにCLIがないことと、調整項目がないことは異なる。

APTのfile一覧はsystem imageの全設定ではない。直接導入するbinary、pip、Go module、QEMUのbuild/runtime library、GitHub Actionsの同梱コード、runnerの既存tool、Buildrootが生成するhost toolも別に確認する。[依存一覧・最新版・監視の監査](https://github.com/uist1idrju3i/MSD-Linux/pull/184)と[Actions境界の監査](https://github.com/uist1idrju3i/MSD-Linux/pull/185)に対応し、ここでは設定面を扱う。

| 対象 | 主な設定・引数 | 現行の確認経路と候補・背反 |
|---|---|---|
| OCI/Docker | base digest、stage、ARG/ENV、USER、mount、network、cache、secret、platform、provenance | Dockerfileとwrapper、最終imageの実体を照合する。intermediate stageとruntime bundleを最終APT一覧だけで済ませない |
| QEMU | buildのtarget/backend/features、実行時のmachine・CPU・RAM・SD・console・network・watchdog・monitor | 固定版は11.1.3。[11.1.4の比較](../dependencies/dev-image-20261207.md)と[11.2.0の構築試験](../../experiments/2026-12-23-qemu-112-review.md)を参照。default試験はraspi3ap。machineの対応と実機のfirmware・I2C等の再現を分ける。不要backend削減は診断能力とbuild費用との比較 |
| actionlint・Go | 対象workflow、shellcheck等との連携、出力・除外、Go buildのCGO・toolchain・trimpath・ldflags | actionlint 1.7.12。Dockerfileは`CGO_ENABLED=0 GOTOOLCHAIN=local GOFLAGS=-trimpath`、`-ldflags='-s -w'`を指定。hostのGoへ暗黙更新しない |
| ShellCheck | dialect、severity、source探索、外部source、出力format、除外code | 0.12.0。追跡scriptの選定も検査範囲の一部。誤検出の個別説明なしにseverityを下げない。[新しい引数と既定動作の判断](../../experiments/2026-12-23-ci-dev-dependency-refresh.md#更新内容と採否)を参照 |
| zizmor | offline、format、対象workflow、監査条件・除外 | requirementsとhashで固定。offline検査とGitHub側の権限設定・実行時の信頼境界は別 |
| Trivy | scanner、vuln type、severity、DB、ignore-unfixed、ignore policy、exit code、format、timeout | 0.77.0のimage digestを固定。SPDX出力とvulnerability scanは別の実行。検出器、公開する情報、blocking判定を分離する |
| kernel-hardening-checker | kernel config、cmdline、sysctl、出力・mode | toolの提案をCPU・運用・費用・kernel固定版で検討する。全提案への機械的一致を製品の安全性としない |
| Python・pip | interpreter、venv、requirements/hash、index、build isolation、cache、環境変数 | direct/transitive依存と生成wheelを区別。単なるversion一覧ではnative libraryやbundleを覆わない |
| CMake・Ninja・Make | generator、cache、cross/toolchain file、buildtype、jobs、install先 | Buildroot内とOCI内で版が異なり得る。configureの自動検出がhost依存にならないか確認する |
| Git・GitHub CLI・curl等 | ref/commit、credential、protocol、redirect、retry、timeout、TLSとCA | 資格情報を必要な送信先だけへ渡す。任意URLへのtoken転送やログへの秘密値出力をしない |
| GitHub Actions | manifestのinputs、env、permissions、if、shell、timeout、concurrency、cache/artifact、実行主体 | 最上位のSHA pinだけでnested actionやbundle全体を固定したとしない。`uses`のソースと同梱`dist`の一致も別問題 |
| runner | label、OS/arch、同梱tool、更新頻度、権限 | `ubuntu-26.04`等のlabelはimage digest固定ではない。毎回のimage versionと実tool versionを証拠へ残す |

固定OCIのhelpを採取しても、別revisionでbuildしたOCIやGitHub hosted runnerの既定値は確認したことにならない。対象image、command、終了状態、出力hashを[採取記録](reproduction.md)で分ける。

## 優先する改善候補

### QEMUとAPTの設定面

[11.2.0の採用前確認](../../experiments/2026-12-23-qemu-112-review.md)ではBCM2835 watchdogパッチが適用できず、起動を測らずに11.1.3を維持した。以下の表は11.1.4の調査時の記録。

11.1.3から11.1.4の全差分を確認したが、icountのfreshが600秒でtimeoutしたため11.1.3を維持する。次表のQEMU修正の採用は全て保留し、次releaseで再確認する。APT側の変更は採用する。新しいCLI・build optionは追加しない。

| 設定面 | 変更・既定値 | 採否と理由 | 再確認条件 |
|---|---|---|---|
| virtioのQMP照会 | x-query応答でvhost内部bitをmaskし、state.sizeのrangeを検査 | 修正を取り込む。本repoに該当応答への依存はなく、新しいQMP要求を追加しない | virtio/QMP collectorを追加するとき |
| io_uring | idle waitをI/O待ちとして計上しない。liburing 2.10未満はstub | source修正を採用。ただし現行configureはliburingなし・Linux io_uring support NOであり、この機能を有効にする依存追加は見送る | I/O backendを比較するとき |
| qcow2 discard-no-unref | 共有clusterを無条件にhole punchしない | 破損防止を採用。SDのraw指定は維持し、この既存optionは使わない | qcow2内部snapshotを使うとき |
| NBD TLS・x509 | 上流のsecurity上の推奨を追記 | NBDの公開・利用を追加しない。TLSなしを許す新設定も設けない | NBDを採用するとき |
| OpenSSL QUIC | stream当たり不連続rangeを最大1024に制限 | libraryの安全側の上限を採用。本repoはQUICを使わず、調整APIも追加しない | QUICを採用するとき |
| OpenSSL TLS ticket | clientのticket lifetimeを7日・604800秒で上限とする | RFC 8446に沿う制限を採用。長期ticketを前提にする設定を追加しない | TLS session cacheの運用を変えるとき |
| Linux header `IORING_ENTER_NO_IOWAIT`・`IORING_FEAT_NO_IOWAIT` | io_uring待機のiowait計上を選択・検出する新定数。明示指定が必要 | headerだけを受け入れ、利用は見送る。QEMUはliburingなし、Go buildはCGOなし | io_uring利用を始めるとき |
| Linux header `bpf_link_info.perf_event.uprobe.ref_ctr_offset` | uprobeの参照counter offsetを返す追加field | headerだけを受け入れ、BPF probe設定は追加しない | host BPF計測を採用するとき |
| Go base Linux header `PCI_ERR_UNC_POISON_BLK`・`PCI_ERR_UNC_DMWR_BLK`・`PCI_ERR_UNC_IDE_CHECK`・`PCI_ERR_UNC_MISR_IDE`・`PCI_ERR_UNC_PCRC_CHECK`・`PCI_ERR_UNC_XLAT_BLK` | PCIe AERの追加status定数 | headerだけを受け入れる。CGOなしのactionlint buildは利用しない。iommufdのdirty範囲comment修正も設定変更を伴わない | PCIe診断を追加するとき |
| Linux header `MDIO_PMA_PMD_BT1_CTRL_TYPE_SEL`・`_100BT1`・`_1000BT1`・`_10BT1L`・`_10BT1S`・`_2P5GBT1`・`_5GBT1`・`_10GBT1` | BASE-T1種別を選ぶ定数。後半は`MDIO_PMA_PMD_BT1_CTRL_TYPE_SEL`のsuffix。旧`MDIO_PMA_PMD_BT1_CTRL_STRAP`・`_B1000`はaliasとして残る | headerだけを受け入れる。Ethernet PHY設定は追加しない | 対応PHYを使うとき |
| OpenSSL FIPS indicator | `fips=yes`の各algorithmが`fips-indicator`を明示する | library修正は採用。今回FIPS providerを追加・有効化せず、FIPS適合も主張しない | FIPS providerを採用するとき |
| OpenSSL armcap・compiler | 既存の`OPENSSL_armcap`のmanual追加、icxのassembly選択対応、MSVCの`/Gs0`削除 | CPUの自動検出を維持。GCCのLinux buildなのでicx・MSVCの採用は見送る | compiler・archを変えるとき |
| Linux header | 6.12.120・6.12.121のUAPIと保守修正 | host build用headerとして採用。製品のKconfig・driverの採否を変更しない | 製品kernelの更新時 |

- 設定値の更新だけでなく、CLIの破壊的変更、既定値の変更、runtime廃止、runner更新を監視する。上流の全major比較と、製品が採用できる系列は別の判定にする。
- scan・build・reportの取得失敗を成功にしない。pipelineの末尾だけで成否を判断せず、実workflow stepと壊した模擬入力の回帰試験を行う。
- secret検出の生の値をartifactへ出さない。検出ID・分類・位置等の公開可能な情報と、秘匿すべき内容を選別する。
- host/target、各OCI stage、bundle、SDK、SBOM、最終imageの母集団を対応づける。記録が存在しないものを「検出なし」と集計しない。

これらは監視範囲と失敗の扱いの改善であり、既知のBrotli検出を除外する理由にはならない。修正版導入は利用者の指定で延期しており、gateを緩めない。

## 2026-12-07のtool更新

既存toolを置き換えず、互換性のある更新を使う。[中間版・licenseの全確認](../dependencies/tool-deps-20261207.md)を参照。fonttoolsはsdistのLib/fontTools内のoption文字列を旧新比較し、新token 10件を以下へ対応づけた。既存tokenを別commandへ追加する変更と、module定数も別に確認した。

| 新option・設定面 | 意味と既定値 | 採否・理由・再確認条件 |
|---|---|---|
| zizmor dangerous-checkout | actions/checkoutの危険なpatternを検出する既定audit | offlineのまま採用。除外しない。workflow変更時も監査する |
| zizmor lockfile・cooldown・apm・xcode-27 | lockfileをimpostor-commit/ref-confusionへ反映。semver cooldown等を認識 | 検査修正を採用。lockfile・runner・ecosystem追加は見送る。運用変更時に再検討 |
| Trivy `--scanners crypto`・table・ignore | 鍵・証明書の弱い暗号とJKS/PKCS#12を検査。cryptoは現在の明示scanner一覧に含まれない | 有効化は見送る。既存3 scannerのgateと公開範囲を維持。cryptoの公開・判定契約を決めたとき再確認 |
| Trivy ignore読取り・API Gateway TLS | ignore読取りerrorで失敗。API Gateway security policyの既定をTLS_1_2として解析 | 安全側の修正を採用。無視file・AWS構成の新規追加は行わない |
| fonttools `SVGPathPen precision`・`--precision` | Python APIは指定時だけ丸める。CLIのprecision既定は2桁 | API未指定を維持し、compact化は見送る。17成果物のbyte一致を確認。意匠変更時に再検討 |
| fonttools `--retain-all-variation-sequences`・`pyftmerge --help`・`-h` | variation sequence保持のopt-in、merge helpの修正 | library対応を受け入れるがsubset/mergeを工程へ追加しない。多言語fontを加工するとき再確認 |
| fonttools `--show-graph`・`--progress`・`--jobs`・`-j` | master比較木、TTY進捗はopt-in。worker既定1、0は全CPU | 可変font診断を使わないため指定しない。可変fontを採用するとき再確認 |
| fonttools avar analyze・reachability・plot、`--at`・`--axes`・`--contour`・`--levels`・`--pin`・`--show-error`・`--vary` | avar順逆変換・到達域・plotのAPI/CLI。固定axisやsliceを明示指定する | 固定TTFのlogoに不要なので利用は見送る。可変fontの設計時に再確認 |
| fonttools `WOFF_MAX_DECOMPRESSED_SIZE`・`WOFF_MAX_METADATA_SIZE` | sfnt module定数。展開後300 MiB、metadata 10 MiBが既定。環境変数ではない | 安全側の既定を採用し、Noneで解除しない。信頼済み大型fontを扱うとき再確認 |
| fonttools `WOFF_MAX_COMPRESSION_RATIO`・`WOFF_MIN_RATIO_CHECK_SIZE` | sfnt module定数。比率100、1 MiB以下は比率検査対象外 | 既定を採用。上限変更・任意upload font受付は追加しない |
| fonttools subset name・private decompress | name ID 0-255を既定保持。private helperはexpectedSize必須 | public TTFont/SVGPathPenだけを維持し、新しいprivate API依存を追加しない |

## 根拠

- [開発用Dockerfile](../../../docker/msd-dev.Dockerfile)、[wrapper](../../../docker/msd-dev)、[依存監視の設定](../../../.github/dependabot.yml)、[版の固定値を読む検査](../../../.github/scripts/check-pins.py)
- [QEMUの試験仕様](../../BUILD.md#qemu-での起動確認)、[OCIの脆弱性と監視](../operations/development-image-security.md)、[SBOMの範囲](../operations/sbom-coverage.md)
- [各packageのmetadataとfile一覧](apt-surfaces.csv)。help・manual・sourceは版を合わせて参照する。全APT libraryに独立CLIがあるとはしない。
