# 開発イメージとlintツールの更新

## 目的と合格条件

基準は `3973286ce8b1400f062ddee93e11683c0e1c310b`。ShellCheck、hadolint、DebianスナップショットとDebian・Goベースイメージを更新する。製品設定、Buildroot、カーネル、QEMU 11.1.3は変えない。

新規製品ビルドが成功し、A/B両slotの初回起動、回復と再起動が通ることを確認する。アイドル区間の書き込み増分は0、書き込み対照の増分は正とする。カーネル強化は基準186 OK／85 FAILから悪化させない。ELF、ライセンス、SBOM/VEXとlintも確認する。各構築・機能試験は1回で成否を確認し、性能差の結論には使わない。

## 更新内容と採否

| 対象 | 変更 | 新機能・既定値の判断 |
|---|---|---|
| [ShellCheck 0.12.0](https://github.com/koalaman/shellcheck/releases/tag/v0.12.0) | `--files-from`、`--extended-analysis=local`、EditorConfig、POSIX.1-2024のpipefail対応、新しい警告と誤検出修正 | 新しい既定の診断を使う。既存の追跡ファイル選択とsource解析の範囲を維持し、新しい入力形式やlocal限定は使わない。 |
| [hadolint 2.16.0から2.16.1](https://github.com/hadolint/hadolint/compare/v2.15.1...v2.16.1)、[2.17.0](https://github.com/hadolint/hadolint/releases/tag/v2.17.0) | SHELL継承、変数とstageの照合、Dockerfile heredoc解析、PECL・Composer・PIEの新規ルール | 現行Dockerfileに関係する解析修正を既定のまま使う。PECL、Composer、PIE、Yarn向けルールに合わせた変更は不要。 |
| DebianとGoイメージ | 同じ `trixie-slim` と `1.27.5-trixie` の新しいdigest。Debian snapshotは `20261218T024810Z` から `20261223T023020Z` | Go言語版とDebian系列は維持し、各更新元と実際にインストールされた版を照合する。 |

OpenSSLの監視では、他パッケージ専用のoverrideファイルをOpenSSLの設定と見なさない。明示されたOpenSSLの不正な指定は引き続き不明とし、指定がない場合は固定Buildrootのレシピを読む。

## 開発イメージとホスト試験

amd64の開発用イメージを `docker buildx build --load --platform linux/amd64 -f docker/msd-dev.Dockerfile .` で構築した。イメージIDは `sha256:bfbe86ec0e076201a90cba4efce548587b3f1e03d395f09f48dcfc2f7f343f65`。更新前後に `dpkg-query -W -f='${binary:Package}\t${Version}\n'` で取得したパッケージ名と版を比較した。両方とも253件で追加・削除・版変更は0件。一覧のSHA-256は両方とも `7b1e5ab5ed7c60464678dc8ea3f770e5898af7cd13239152c6fecfdb5ebefa04`。

ShellCheckの初回検査で、`pipefail` を有効にしたパイプの `grep -q`（15件）、定数の引用符（5件）、`cp -r`（4件）の診断が出た。パイプは入力を最後まで読み、検索語と判定は維持した。定数は引用し、再帰コピーはPOSIXの `cp -R` に変えた。検査範囲は変更していない。hadolintは既存設定で終了値0となった。非数値UIDの情報通知1件は残る。

更新後の開発イメージで `run-host-tests.py --jobs 2` を実行し、19組すべてが終了値0となった。固定版検査、actionlint、zizmorも終了値0。ShellCheckの修正後は追跡スクリプトの全体検査とQEMUログ検査のホスト試験が終了値0となった。

## 製品ビルドの検証環境

製品ビルドの初回ログには、Gitの `index.lock` を読み取り専用のマウント上に作れないという診断が6件出た。Buildrootの `setlocalversion` はソースディレクトリーが書き込み可能だと `git update-index --refresh --unmerged` を実行するが、この試行では対応するGitの管理領域を読み取り専用にした。

同じ開発イメージで、読み取り専用のindexと、書き込み可能なindexの複製を使って切り分けた。`setlocalversion` はどちらも終了値0で、製品リポジトリーの版文字列は同じだった。Buildrootの版文字列だけは、読み取り専用の場合に `-dirty` が付いた。`make` はこの処理の標準出力を `BR2_VERSION_FULL` に入れるため、診断自体はビルドを止めないが、`os-release` やライセンス目録で使うBuildroot版表記には影響し得る。再開時は対応する作業ツリー専用のGit管理領域を書き込み可能にした。共有領域は引き続き読み取り専用とした。

生成されたカーネル設定のSHA-256は `b42f416f6c712167aababac6c6625ff6605c1cca6c69fa595e29a3fc85827b5b` で、[無線規制データベースの検証時](2026-12-23-wireless-regdb.md)の設定と一致した。fragment照合では当時と同じく `expected CONFIG_NODES_SHIFT=1, got n` の1件が残り、終了値は1だった。この変更では製品設定と検査を変えない。

## 製品ビルドと監査結果

前回の新規出力先を残し、同じ開発イメージで `make -C output -j6` を再開した。変更した非文書ファイルの差分SHA-256は `d546b349908f8bd2cbfeb2b44e9dd52fbf84bfed9a9e7a1a3bcc8f9f3b84410f`。構築は終了値0で、再開後のログに `index.lock` の診断はなかった。製品は `/etc/os-release` を置き換え、Buildrootのライセンス目録の版には `-dirty` が付かなかった。Buildrootは `fdd5941e97`、Bootlin GCCは15.3.0。再開前の空きは180,526,764,032バイト、構築完了後は176,955,052,032バイト、製品試験後は175,128,633,344バイトだった。

| 生成物 | バイト | SHA-256 |
|---|---:|---|
| `Image` | 19,257,856 | `308c4b882362b5aec4bde9eff4a99e592e55e6a80142d24b9881358382c17d0a` |
| `rootfs.squashfs` | 26,542,080 | `88d67562a09df9520df92b709bcd8cec6f7a102712fa6dcb0bebbf8e41f9b496` |
| `sdcard.img` | 1,241,513,984 | `b700723050fa1570cece8d0ca42dc74842c5addf5ac217dd36208cdeefcc708d` |

上記3点の容量は基準と同じだった。A/Bのkernel-hardening-checker結果はともに186成功・85失敗、新規失敗0件。完成SquashFS内の `wpa_supplicant`、`msd-wifi`、`msd-network-launch`、`msd-firewall-monitor` でAArch64 PIE、RELRO、即時束縛、実行不可スタックを確認した。

`make -C output legal-info`、`legal-info-supplement.py`、`make -C output show-info`、`generate-cyclonedx`、`set-kernel-version.py` は終了値0。既存のローカルパッケージ2件のhash警告と、BuildrootソースとBootlinライセンスの未回収警告は残った。NVD APIの初回取得は中断したが、範囲を絞らず取り直し、228要求で452,896件のschema 2スナップショットを取得した。旧schemaのスナップショットは使っていない。

同じスナップショットから `fetch-nvd.py --filter-only` で基準と候補のSBOM向けに抽出し、`cve-monitor.py cve-check --no-nvd-update --include-resolved` でVEXを生成した。基準と候補とも、対象部品との組で `exploitable` 158件、`in_triage` 2件、`resolved` 17,165件、`resolved_with_pedigree` 8件。CVE・部品・状態の組に増減はなかった。CPEを持たない部分はこの照合の対象外である。

| 記録 | SHA-256 |
|---|---|
| 再開後の構築ログ | `c08cad275122cbc276364e26b751ecc3c7fe50542fd44f5f63f2e8e15a518706` |
| `legal-info/manifest.csv` | `9f48e2629172a71b6fa02cf7b655148509e58cb0732c28bca31808f05d591688` |
| SBOM | `4cb52584a2b035697007c03d07e27cbd979661d997673bab9535a4499b2e4d99` |
| 候補VEX | `6042cb7501ee9d9c527d95f3b037105421426447c58340c89878717acf2fba39` |
| 基準VEX | `9a80ab08d0e044ac5ce4b4ea97e590ded1906b5a3bc23adacfe6131275d68233` |
| NVDのmanifest | `4a5fb8cc34d9c9f450212290d388d3885e950ddd87c7ab24e27e1b63f4e7af39` |

## QEMU

`no-bluetooth-qemu.py --build output --out DIR --slot A` と `--slot B` を、QEMU 11.1.3で各1回実行した。QEMU実行ファイルのSHA-256は `083742c89b786a690aca8f04110897dbe216b59e4227c1609c968fa11b2cb306`。両slotとも初回起動、回復、再起動は終了値0。所要秒数はAが591・119・153、Bが597・118・159だった。他の候補の構築と同時に実行した値で、性能比較には使わない。セクター書き込みの増分は、両slotともアイドル60秒で全4デバイスが0、書き込み対照で `[856, 0, 0, 856]`。値は[生CSV](2026-12-23-ci-dev-dependency-refresh.csv)に記録した。

## 試験範囲

QEMUでは物理SDのFTL、実電断、firmware tryboot、LCD・キーボード・I2C、実Wi-Fi、Standard/Liteの実機受け入れを確認できない。
