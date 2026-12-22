# 開発環境とCIの依存監査

## 2026-12-22の開発用調査ツール追加

固定snapshotを変えずに `powertop`、`linux-cpupower`、`iw` を開発用イメージの最終stageに追加した。製品rootfsの追加や電力設定の変更ではない。版、追加依存、license、検査範囲は[新旧比較](../../experiments/2026-12-22-t71-dev-image-power-tools.md)を参照。追加したAPTパッケージも、既存の両CPUの開発用イメージ監視で検査する。

## 2026-12-07の開発image更新

固定版と11.1.4を同じ製品イメージで[追試](../../experiments/2026-12-22-t41-qemu-icount.md)した。両版が初回起動で時間切れになったため、二分探索には進まず、固定版を維持する。

Debian snapshot・base digestを更新し、QEMUは11.1.3を維持する。11.1.4はicount timeoutにより既知の保留とした。[全中間履歴の分類と採否](dev-image-20261207.md)、[実験と新旧比較](../../experiments/2026-12-07-dev-image-update.md)、[当時の245件のAPT一覧](development-apt-20261207.csv)を参照。以下の231件と当時のscanner結果は履歴として保持する。

## 2026-11-26のhost試験用header追加

開発imageに`libcryptsetup-dev`を追加し、LUKS2 helperの実library試験をCIで必須にする。snapshotと製品用cryptsetupの版は変えない。[選択理由・設定・license・確認範囲](data-unlock-host.md)を別記し、以下の過去の監査とAPT一覧は保持する。

## 2026-11-26のsnapshot更新

最新main `9abf168`から独立した変更で、開発用OCIの固定snapshotを`20261121T225354Z`から`20261124T215723Z`へ進めました。#309の`libcryptsetup-dev`追加は含めません。QEMU builderと最終stageはともに、Kerberosの4 library、zstdのruntime・development package、`linux-libc-dev`の計7 packageを更新します。各sourceの中間版を含むDebian changelogは1 entryずつで、全件を確認しました。7 packageのcopyrightは旧新・両stageでhashが一致します。

[全APT差分・変更履歴・optionの採否・license・再現手順](../../experiments/2026-11-26-dev-image-snapshot.md)を記録しました。amd64の最終stageは231件、QEMU builderは236件のままです。同じ固定Trivy 0.76.2・同じDBではgate対象が77件から0件になりました。総検出は1,983件から1,727件で、脆弱性ゼロではありません。HIGH/CRITICALかつ修正版ありの脆弱性、HIGH/CRITICALの秘密情報・設定不備というgate条件は変更していません。

amd64のimage build、host 13 suite、lint、QEMU A/B起動を確認しました。arm64は署名付きAPT indexの修正版確認までで、image build・scanは未実施です。製品のkernel更新、full Buildroot build・legal-info・SBOM/VEX再生成、実機の検証は含みません。snapshotの日付監視は既存の`check-pins.py`を使い、packageの脆弱性は両archのTrivy監視で別に追います。以下の過去の台帳と当時の検出件数は保持します。

## 2026-11-12の現況

`main`の`1ffccae4d0ed5c2a3dc9ccc03cee4fbb46865169`では、[固定版チェッカー](../../../.github/scripts/check-pins.py)がkernel-hardening-checkerのtagを取得します。下記の「monitorへ反映する必要がある」は11月2日の改善案で、現在は実装済みです。[回帰試験の記録](../operations/github-actions-audit.md#変更の検証範囲と次の順番)と、全依存の監視が未完了であることを区別します。

以下のActions 11参照・859 npm名・1,574 name/versionは、固定した当時のsource一覧です。現行の7本のworkflowには、外部Action 6参照と[ローカルAction](../../../.github/actions/setup-dev-image/action.yml) 1参照があります。ローカルActionのcache参照は、この外部6参照にも含まれます。`pages.yml`と`site-status.yml`は現在のtreeに存在しません。旧一覧の件数を現行の依存数とはせず、再帰的な母集団・実bundle・内包licenseの再監査を残します。

## 両arch監視と公開権限の変更

2026-11-12の変更では、公開済みOCIの定期検査をamd64・arm64の両方へ広げ、PRでbuildするjobからGHCR書込・OIDC・attestation権限を除きました。公開jobはmain限定です。[監視資料と公開境界](../../../docker/README.md#ociの監視と公開)、[Actionsの監査追記](../operations/github-actions-audit.md#2026-11-12のoci公開境界の変更)に実装と未確認を分けて記録します。

この変更はworkflowと回帰試験の修正です。旧APT台帳のarm64分の再調査、Go builder・QEMU builder・runnerのscan、Action実bundleの監査を追加したものではありません。以下のamd64の231件と当時の測定値は変更しません。

## OCIとAPT

2026-11-12の現況：aptとzlibの保守修正のため、開発用OCIのsnapshotを`20261103T023120Z`から`20261107T075304Z`へ更新しました。固定baseのaptはsnapshotの変更だけでは更新されないため、QEMU builderと最終stageのinstall対象に明示します。[今回の全APT差分と確認範囲](../../experiments/2026-11-12-dev-image-snapshot.md)を別記し、以下の231件の旧台帳と当時のscanner結果は保持します。日付だけの監視をpackage単位の脆弱性監視の代わりにはしません。

対象はamd64の最終開発用image、`ghcr.io/uist1idrju3i/msd-dev@sha256:c5beb4973cad6bef273fd0efc51deb89e334de5f5b1700de2f41980410d65d77`。Dockerfileの列挙だけでなく、dpkg databaseの導入済み231件を調べた。architecture、multiarch suffix付きのpackage名、導入版、候補、suite、結果は[CSV](development-apt.csv)と[JSON](development-apt.json)に保存した。

Debian trixie、trixie-updates、trixie-securityのInReleaseをDebian archive keyringで `gpgv` 検証し、署名対象のSHA-256とbyte数をPackages.xzと照合した。署名検証したindexを読んだ結果、228件は同じで、次の3件に新しい配布版があった。upstreamの最新majorを比べる表ではない。

| package | 導入版 | trixie内の候補 | suite |
|---|---|---|---|
| libbrotli1:amd64 | 1.1.0-2+b7 | 1.1.0-2+deb13u1 | trixie-security |
| linux-libc-dev | 6.12.113-1 | 6.12.115-2 | trixie-security |
| tzdata | 2026e-0+deb13u1 | 2026f-0+deb13u1 | trixie-updates |

keyringのSHA-256、gpgvの版、各署名・indexのURLとhash、Date/Valid-UntilはJSONにある。今回の取得時点でupdates/securityのValid-Untilは未到来だった。通常のtrixie InReleaseには同じ期限欄がない。署名とhashだけでは古いmetadataの再送を排除できないため、継続監視では期限、信頼できる時刻、最大経過時間、取得失敗を判定する必要がある。今回の補助スクリプトは期限を自動強制するmonitorとして実装したものではない。

初回はdpkgの `name:amd64` とindexの `name` が一致せず127件を照合できなかった。照合キーからmultiarch suffixを外して再実行し、231件全てに候補があることを確認した。architecture自体の記録は削除していない。失敗した初回集計を最新版不明の件数として採用しない。

### scannerの結果と延期した修正

[run 41492762353](https://github.com/uist1idrju3i/MSD-Linux/actions/runs/41492762353)のsanitized report、image provenance、Trivy version、CIログを読んだ。Trivyは0.76.1、DB更新は2026-11-02 13:15:56 UTC。脆弱性のレコード2,184件（OS 2,183、Go 1）、credential検出0、misconfiguration検出0で、修正版のあるCRITICALはBrotliの `CVE-2026-111497` 一件だった。これは一意のCVE件数でも、製品rootfsの検出件数でもない。

報告の成功は脆弱性ゼロを意味しない。Brotliは今回更新せず、[Issue #59](https://github.com/uist1idrju3i/MSD-Linux/issues/59)で未対応を追う。重要な検出が先頭100件の打ち切りで隠れない報告と、秘密値を含めない全件記録は[PR #183](https://github.com/uist1idrju3i/MSD-Linux/pull/183)で扱う。raw Trivy JSON、秘密値、image tar、DBはリポジトリへ保存していない。

2026-11-03にR25の範囲を開発用OCIの公開ゲート解消へ広げ、`DEBIAN_SNAPSHOT=20261103T023120Z`でamd64を再構築した。旧imageから変わったのは`libbrotli1`と`linux-libc-dev`で、Trivy 0.76.1の公開ゲート対象は0件だった。その後、PR #194とmerge後のmain CIでamd64/arm64のgate、各archのSBOM attestation、multi-arch indexのBuild Provenance、Buildroot buildが成功した。QEMU bootと実機動作はR25のOCI更新の確認範囲外であり、実施していない。job IDとsnapshot選択、package差分、変更履歴は[実験記録](../../experiments/2026-11-03-dev-image-security-update.md)を参照する。

Goの `CVE-2026-39824` はx/sys moduleの検出である。公式[Go advisory](https://pkg.go.dev/vuln/GO-2026-5024)の対象OS・symbolと、対象binaryのGOOSを別に確認する。module版が古いという情報だけでLinuxの当該binaryに到達可能な脆弱性があると決めない。

### final image以外の対象

[Dockerfile](../../../docker/msd-dev.Dockerfile)にはGoのactionlint stage、DebianのQEMU build stage、最終msd-dev stageがある。Go builderは1.27.3-trixie、Debian baseはtrixie-slimでdigest固定。固定値確認で各digestを照合するが、最終imageの231件だけで中間stageのAPT・Go module・compilerを網羅したとはいえない。bootstrap時のCA取得とsnapshotからの取得も区別する。

QEMU 11.1.2に対する候補は11.1.3。actionlint 1.7.12、ShellCheck 0.11.0、hadolint 2.15.1、Trivy 0.76.1、Go 1.27.3は今回の比較範囲では同じ。全固定値とbase digestは[取得結果](pinned-versions.md)にある。snapshotの日付が意図どおりであることは、snapshot内のpackageが最新であることを意味しない。

kernel-hardening-checkerはv0.6.17.1、固定commitは `afc376f2a935994793343cfeb05953583cc30191`。upstreamはtagで公開しており、Release APIでの失敗とは別に[tags](https://github.com/a13xp0p0v/kernel-hardening-checker/tags)を照合して同じ安定tagを確認した。tag公開方式をmonitorへ反映する必要がある。

## pipとGo module

最終OCIのpip一覧ではzizmor 1.31.1のみだった。別途、[ロゴ生成用requirements](../../logo/tools/requirements.txt)のfonttools 4.68.0もPyPIの候補と同じだった。Dependabotの監視ディレクトリはそれぞれ別であり、ロゴ生成用packageが標準OCIに入っているとは扱わない。zizmorのwheel内のRust crate、ShellCheck・hadolintの配布binary内の依存は、pip/dpkg/moduleの三一覧だけでは完全に列挙できていない。

actionlintの `go version -m` を読んだ結果は[11 moduleの一覧](actionlint-go-modules.json)にまとめた。module pathごとのGo proxy `@latest` では、例えばx/sysはv0.42.0からv0.49.0、x/syncはv0.20.0からv0.24.0、go.yaml.in/yaml/v4はv4.0.0-rc.3からrc.9という候補があった。pre-releaseをstableと読み替えず、module pathのmajorが変わる候補は別途比較する。依存更新はactionlint upstreamの組み合わせと回帰試験を優先し、監査のためにbinaryを勝手に差し替えない。

## Actionsの再帰的な一覧

workflowの `uses:` からSHAを読み、固定commitのaction.ymlを取得し、compositeの子 `uses:` を再帰的に辿った。8直接参照と3子参照、計11 manifestである。Nodeを使うmanifestの `runs.using` はnode24だった。checkoutやcache等のnameだけでなく、subpathとcommitをキーに重複を判断した。[actions-recursive.json](actions-recursive.json)にmanifestの取得証拠とlockfileのpackage全件がある。

| 参照 | 固定tag相当 | 子参照 |
|---|---|---|
| actions/checkout | v7.0.1 | なし |
| actions/upload-pages-artifact | v5.0.0 | actions/upload-artifact v7.0.0 |
| actions/deploy-pages | v5.0.1 | なし |
| actions/upload-artifact | v7.0.2 | なし |
| actions/cache/restore | v6.1.0 | なし |
| actions/cache/save | v6.1.0 | なし |
| actions/attest-sbom | v4.1.0 | actions/attest v4.1.0 |
| actions/attest-build-provenance | v4.2.2 | actions/attest v4.2.1 |

直接参照は今回見つかった安定releaseと同じ。cacheはreleaseの時刻順の先頭がv5.1.0でも、v6.1.0が存在するため先頭だけを採用しない。子Actionの版が直接参照より古い例もあるが、upstream compositeを当リポジトリで勝手に書き換える提案ではない。

### lockfileと実bundleを分ける

source package-lock.jsonを読むと859 package名、1,574組のname/versionがある。restore/saveの同じlockfile、複数commit、nested node_modulesの重複をそのまま合算して「依存の種類数」にしない。各packageの `dev`、`optional`、license、integrityは取得できた範囲で原値を保存した。

registryの全versionから、pre-releaseを除く数字三つの安定版の最大値と、dist-tag `latest` を別々に読んだ。[全859件の結果](actions-npm-latest.json)にはURL・時刻・応答hash・source_versions・候補・engine・deprecated情報がある。取得失敗は0件、候補の `latest` tagと最大安定版が異なるものが5件、最大安定版にdeprecated記載のあるものが15件だった。tagやdeprecatedの意味はpackageごとに確認する。

lockfileのdev dependencyにはtest・build用もある。反対に実行されるdist/index.jsにはbundledコードが入るため、`dev: false` の抽出だけでも実行範囲を確定できない。今回の一覧を実bundleのSBOMやnpm脆弱性scanと呼ばない。ソース依存を直接当リポジトリで更新するのではなく、Actionの更新判断、upstream advisory、必要なら実bundleの別検査に使う。

## runnerと今後のCI監査

今回のscanログはubuntu-26.04、OS 26.04.1、runner 2.338.2、image版20261025.179.1だった。labelの固定とimageの不変性は別である。[runner-images](https://github.com/actions/runner-images)の一覧・included softwareを参照し、実行ごとのimage版も記録する。runner全体の依存を今回列挙したわけではない。

hadolintとTrivyは開発用OCIとは別のdigest固定containerでも動く。これらの内包package、中間stage、arm64 OCI、wheel/native binary、実bundleは、最終amd64 OCIのscanで全て覆えるとは限らない。GitHub Actionsの全権限、実行条件、cache境界、費用、失敗時通知はこの依存監査とは別に見直す。

再確認する場合は、固定commitのmanifestとlockfileを取り直しhashを照合する。npmのJSONはコードとして実行せずmetadataとして読み、HTTP errorやtimeoutを「最新」と処理しない。APTでは署名・index hash・size・期限を別々に検証し、multiarch名の負の試験を含める。今回の一覧は監視プログラムではなく、取得時点と範囲を固定した監査記録である。

[依存関係の一覧へ戻る](README.md)
