---
name: vendor-update
description: Review and update MSD-Linux dependencies, read their complete change history, and compare build, boot, license, and security results.
---

# vendor-update（依存関係の更新）

application、library、依存、toolchainを更新するときは、対象の変更履歴とライセンスを確認し、更新前後の結果を比べます。Dependabot が作成した PR も同じ手順で確認してから、人間がマージします。

## 対象と変更履歴の参照先

| 依存 | 現在値の確認方法 | 変更履歴の参照先 | 更新の検知 |
|---|---|---|---|
| Buildroot submodule | `git -C vendor/buildroot rev-parse HEAD` と `.gitmodules` の `branch` | `vendor/buildroot/CHANGES`、リリースのお知らせ、`git -C vendor/buildroot log <old>..<new> -- package/<使用中のパッケージ> linux boot toolchain`。使用中のパッケージ版や CVE 修正も確認する | Dependabot（submodule）、固定版の更新確認 Issue（系列） |
| Raspberry Pi Linux | `configs/msd_cardputerzero_defconfig` のカスタム tarball URL、`.github/scripts/check-pins.py` の `KERNEL_SERIES` | `KERNEL_SERIES` との GitHub compare、間の release/commit、`board/cardputerzero/linux.fragment` の Kconfig シンボルの改名・削除 | 固定版の更新確認 Issue |
| rpi-firmware | defconfig の `BR2_PACKAGE_RPI_FIRMWARE`、`vendor/buildroot/package/rpi-firmware/rpi-firmware.mk` と `.hash` | Raspberry Pi firmware の変更履歴と、Buildroot の package 更新履歴 | Buildroot 更新 PR の diff で版を確認 |
| Bootlin toolchain | defconfig の `BR2_TOOLCHAIN_EXTERNAL_BOOTLIN_*`、`vendor/buildroot/toolchain/toolchain-external/toolchain-external-bootlin/toolchain-external-bootlin.mk` と `.hash` | Bootlin toolchain のリリース情報と Buildroot の package 更新履歴 | Buildroot 更新 PR の diff で版を確認 |
| Buildroot packages | `vendor/buildroot/package/<package>/*.mk` と `.hash` | `vendor/buildroot/CHANGES` と Buildroot のリリースのお知らせ | Buildroot 更新 PR の diff で版を確認 |
| M5Stack overlays | `git -C vendor/m5stack-linux-dtoverlays rev-parse HEAD` | submodule の README、release、`git -C vendor/m5stack-linux-dtoverlays log <old>..<new>`。CardputerZero の設定とドライバーも照合する | Dependabot（submodule） |
| GitHub Actions | workflow の `uses:` にある commit SHA と `# vX.Y.Z` | 各 action の release と manifest。現在の major だけでなく、後続 major も確認し、`runs.using` の Node.js runtime がサポート対象か調べる | Dependabot（GitHub Actions） |
| GitHub-hosted runner | workflow の `runs-on` | `actions/runner-images` のリリースと該当イメージの README。インストール済みツールの版も確認する | 固定版の更新確認 Issue |
| apt ホスト依存 | `.github/workflows/build.yml` の `apt-get install` | Ubuntu のリリース情報と runner image の README。ビルドに必要なパッケージとその版を確認する | 固定しない（runner image） |
| yomiyasu | `git -C vendor/yomiyasu rev-parse HEAD` | nanaism/yomiyasu の release と変更履歴 | Dependabot（submodule） |
| actionlint / ShellCheck | `.github/workflows/lint.yml` の `ACTIONLINT_VERSION` / `SHELLCHECK_VERSION` と archive SHA-256 | 各 release と公開 checksum。Dependabot の対象外なので、版や hash は手動で更新する | 固定版の更新確認 Issue |
| zizmor | `.github/zizmor-requirements.txt` と `.github/dependabot.yml` の `/.github` pip entry | PyPI の release metadata と wheel/sdist の hash。`--offline` 監査を維持し、受け入れる指摘は `.github/zizmor.yml` に理由を一行で記録する。pip Dependabot が週次で版を確認する | Dependabot（pip） |
| kernel-hardening-checker | `.github/workflows/build.yml` の `KHC_TAG` / `KHC_COMMIT` | upstream release と tag の commit。workflow の SHA assertion も更新する | 固定版の更新確認 Issue |
| NVD mirror | `.github/workflows/security.yml` と `support/scripts/cve-check` の呼び出し | mirror の更新方式。版ではなく週次データを ISO week cache に保存し、shallow fetch/reset と `--no-nvd-update` で追加 download を避ける動作を保つ | 固定しない（週次データ） |

新しい固定値を追加するときは、同じ PR で `check-pins.py` の検査対象にも加えます。

## 更新手順

1. 作業ブランチで、更新前の基準を記録します。CI の build/QEMU 結果、`tests/rauc-update/run.sh`と`tests/rauc-backend/run.sh`、成果物のサイズ、カーネル設定、legal-info、SBOM/VEX の CVE 件数を残します。
2. 更新する版の間にある変更履歴をすべて読みます。履歴が shallow clone に含まれない場合は必要な範囲を fetch するか、upstream の compare/release ページで補います。`.gitmodules` の `shallow = true` は維持します。
3. 変更点を次の四つに分けて記録します。新機能、新しいoption・設定項目、既定値の変更は採否と理由を判断します。役立つものは同じ変更で採用し、見送る場合は理由と再確認の条件を記録します。新しいoptionは「component-options」スキルの表にも反映します。
   - 破壊的な変更と、こちらで必要な対応
   - セキュリティ修正と対象範囲
   - 新機能、新しいoption・設定項目、既定値の変更と採否の理由
   - ライセンスまたはライセンス条件の変更
4. 更新します。submodule は `git -C vendor/<name> fetch --depth 1 origin <tag-or-commit>` の後に `git -C vendor/<name> checkout FETCH_HEAD` を使い、`.gitmodules` の shallow 設定を残します。GitHub Actions は full commit SHA と `# vX.Y.Z` を併記します。Security tool の版・hash・workflow pin も同じ変更でそろえます。
   - M5 submodule または kernel tarball の更新では、固定した旧・新 source の license file の差分を読み、許諾条件・例外の変更の有無と判断根拠を記録します。変更があれば package の `LICENSE`・`LICENSE_FILES` 宣言も見直します。
   - M5 の `COPYING` は `package/m5stack-cardputerzero/m5stack-cardputerzero.hash`、Linux の `COPYING`・`LICENSES/preferred/GPL-2.0`・`LICENSES/exceptions/Linux-syscall-note` は `board/cardputerzero/patches/linux/linux.hash` で照合します。
   - 確認した新 source の原文から SHA-256 を算出し、対応する license hash と出典 commit のコメントを更新します。本文が不変なら hash は維持し、照合した結果を記録します。archive hash の更新だけで済ませず、license hash の削除や検査の回避で不一致を隠しません。vendor 内の原文は編集しません。
5. 更新後に回帰テストを行い、更新前の基準と比較します。
   - CI の Buildroot build と QEMU の `test-boot.sh`、`test-ab.sh`
   - `tests/rauc-update/run.sh`と`tests/rauc-backend/run.sh`
   - `output/images/Image`、`rootfs.squashfs`、`sdcard.img` のサイズ
   - QEMU 起動から ready marker までの時間
   - kernel の正規化後の最終 `.config` 全体の差分。fragment で要求していない項目も確認し、設定の削除・依存による無効化・重複した指定を説明する
   - 更新した source を展開・同期した出力先で `docker/msd-dev make -C output legal-info` を実行し、終了値 0 と、対象 license hash の ERROR・hash 欠落の WARNING がないことを log で確認する。`manifest.csv` とライセンス差分も比較する。外部ツールチェーンや firmware の `unknown`・不足したソースは、出典と未確認事項を残す。SBOM の生成成功を配布許諾の確認と扱わない
   - SBOM/VEX の exploitable CVE 件数
6. PR 本文に、依存ごとの旧版 → 新版、変更履歴リンク、四分類の記録、新機能・option・設定項目・既定値の採否と理由、回帰テストの比較結果を記載します。新しいoptionは対応する「component-options」の表にも反映します。Dependabot PR にも同じ確認を行い、結果を確認した後に人間がマージします。

## 更新を止める条件と完了の確認

- shallow clone で履歴が不足したら、対象の tag・commit の範囲だけ取得します。差分を読めない状態で「変更なし」としません。
- 自作パッチは適用元、目的、上流での扱いを記録し、Buildroot の patch 規約と `Upstream-Status` を確認します。ヘッダーだけの修正でも、同じ差分が適用されることを検査します。外部への投稿は承認を得てから行います。
- 設定差の理由を説明できない、必須機能が消えた、ライセンス根拠が得られない場合は、解決または未確認として報告するまで採用を確定しません。
- 固定 SHA や `SOURCE_DATE_EPOCH` の設定だけで「再現ビルド確認済み」としません。独立した出力を比較した範囲を書きます。
- 完了時は、変更履歴の四分類、更新前後の成果物・最終設定・監査範囲、CI とログを確認し、実機未検証の項目を分けて報告します。
