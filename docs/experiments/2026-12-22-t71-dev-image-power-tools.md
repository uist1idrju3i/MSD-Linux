# Task 71：開発用イメージに電力・無線調査ツールを追加

## 目的と対照

CPUと無線の状態を調べる道具を開発用コンテナーにそろえる。製品のBuildroot設定、
起動処理、電力・無線設定には手を加えない。基準ソースは
`7ecf15b40df356b9114953860d022645223f9ad7`。Debian snapshot
`20261218T024810Z`、Debianベース、QEMU 11.1.3を維持した。
同じsnapshotを使う公開イメージのOCI index
`sha256:df5a1a652cc43d68ac91d7632c59e83baf1155d3c694c89b46a9b6d365670ea2`
を比較の基準とした。

## 採否と実行時設定

| 実行ファイル | 開発用での用途 | 代替案と採否 |
|---|---|---|
| `powertop` | wakeupの内訳を見る。報告を生成する場合はRAMに置く | `/proc`やtracefsから個別に調べる方法は対照に残す。全体を見渡すためツールも置く。推定W値を物理測定に使わず、`--auto-tune`と自動起動は使わない |
| `cpupower` | `frequency-info`、`idle-info`でカーネルが公開する状態を読む | sysfsの直読は対照に残す。開発コンテナー向けにはDebianの完成品を使い、製品カーネルのソースから別途ビルドしない。`frequency-set`、`idle-set`は実行しない |
| `iw` | `get power_save`などのnl80211照会に使う | `iwconfig`は旧Wireless Extensions向けでnl80211の代わりにならない。既存の製品接続管理は維持し、`set power_save`、スキャンや接続変更は起動試験では行わない |

ソースビルドやBuildrootの構成項目を変更せず、Debianの既定のビルドで配布された
バイナリーを使う。APTは既存の`--no-install-recommends`を維持するため、`iw`の
推奨する`wireless-regdb`は追加されない。`powertop`のパッケージに同梱される
systemd unitは`--auto-tune`を実行するが、amd64のイメージでは有効化されていない。
開発用コンテナーはsystemdで起動しない。実行時に必要になるホスト側の権限は追加していない。

## パッケージ差分と根拠

APTの署名付きindexで両CPUの候補を確認した。次の8件以外に既存行の変更や削除はない。
パッケージ名のCPU接尾辞、ソース版、著作権文書のSHA-256は全一覧で確認できる。

| パッケージ | amd64 | arm64 | 役割 |
|---|---|---|---|
| `iw` | `6.9-1` | `6.9-1+b1` | 無線調査。arm64の`+b1`はバイナリー版で、ソースは両方`6.9-1` |
| `linux-cpupower` | `6.12.122-1` | `6.12.122-1` | CPU状態の調査。`trixie-security`の候補を採用 |
| `powertop` | `2.15-4` | `2.15-4` | wakeup調査 |
| `libcpupower1` | `6.12.122-1` | `6.12.122-1` | `cpupower`のライブラリー |
| `libnl-3-200` | `3.7.0-2` | `3.7.0-2` | netlinkライブラリー |
| `libnl-genl-3-200` | `3.7.0-2` | `3.7.0-2` | generic netlinkライブラリー |
| `libpci3` | `1:3.13.0-2` | `1:3.13.0-2` | PCI情報のライブラリー |
| `pci.ids` | `0.0~2025.06.09-1` | `0.0~2025.06.09-1` | PCI ID一覧（共通） |

いずれも新規採用で、既存ツールの更新区間はない。固定snapshotで取得した
[powertop](https://snapshot.debian.org/package/powertop/2.15-4/)、
[iw](https://snapshot.debian.org/package/iw/6.9-1/)、
[linux](https://snapshot.debian.org/package/linux/6.12.122-1/)のDebianソース差分を
署名付きindexのSHA-256と照合した。`powertop`のDebian差分にはgettext 0.23向けの
ビルド修正、unitの配置・復帰時の調整があるが、自動調整は採らない。`iw`の6.9は
上流版の取り込み。`linux`は安定版・セキュリティ修正を含むが、そのカーネル自体は
イメージに入らない。Debianの著作権文書では`iw`はISC、`powertop`はGPL-2系を含み、
`linux-cpupower`の文書はLinuxソース全体の複数のライセンスを記載している。
製品のlegal-infoとSBOMの再生成は対象外とした。追加したパッケージの監視先は
[既存の開発用イメージ監視](../../.github/workflows/dev-image-scan.yml)とする。

## ビルドと確認結果

amd64は `MSD_DEV_IMAGE=msd-dev:task71-amd64 docker/msd-dev build` で構築した。
arm64はx86_64ホストのBuildKitとQEMU user-modeで検証した。詳細は下記の失敗と留保を参照。

| CPU | 基準件数 | 確認した件数 | 一覧 |
|---|---:|---:|---|
| amd64 | 245 | 253 | [全一覧](../research/dependencies/development-apt-20261222-amd64.csv) |
| arm64（公開版 + APT追加層） | 244 | 252 | [全一覧](../research/dependencies/development-apt-20261222-arm64.csv) |

両CPUとも、`dev-image-inventory.py collect`のCSVとJSONの行は全件一致した。
arm64では同じ採取処理の`dpkg-query`とPythonをQEMU user-modeで個別に起動した。

amd64の `docker image inspect` のSizeは1,382,110,452 byteから1,386,640,820 byte
（+4,530,368 byte）になった。圧縮済み転送量、製品の容量、実行時RAMとは異なる。
`tests/msd-dev/run.sh` は終了値0（一覧検査4件とランチャー検査）。
両CPUとも `powertop --version` は2.15、`cpupower --version` は6.12、
`iw --version` は6.9を返し、終了値は全件0。パッケージ版とは表示粒度が異なる。
amd64の固定Trivy 0.77.0では脆弱性2,731件、秘密情報・設定不備は各0件、
公開ゲート対象は0件。これは脆弱性がないという意味ではない。

### 照合用の値

| 証拠 | SHA-256またはOCI識別子 |
|---|---|
| 候補Dockerfile | `b8e9b7aa818d36aec372101e11ca1a2f9d332df8d08460b279fe0cbf1f3afc3b` |
| amd64候補のイメージID | `sha256:e9e83fb90d733683977d40c048b28e7657e1785ad1b165eee4fa9d925db7d1f8` |
| arm64基準のmanifest | `sha256:4eeaf5a81c7cb292ed597b580fac18fc4bf0e9d11af54a2360b6b75363b90fba` |
| amd64基準と候補の一覧 | `84d20d4f456a8502aaafe68902c1eca35990e4086b081ab82eb42d0a3330a375` / `b11f81cbc65efa95bc3e70a0cc1599dbca9c05d288eb2008344676e436c1691b` |
| arm64基準と候補の一覧 | `e0c034c57e7c1d27d1f845ebb4ba8f31413535d9b9b5f04f561bec956bb1bc9e` / `e81e3ec1b9d171e1467520fba89d2c04cde07b6749875d817d4e98f63f64c46e` |
| amd64ビルドと起動確認のログ | `b518b4745bf08bc42bec55467bcc1b8e8fef4d0992ca00e5b0520472a4741812` / `e5549eb26bf871c6bf078eb49eb2687955621ef7f21b39edeb6a7507fd3ab3d1` |
| arm64追加層と起動確認のログ | `4b05de26e680de947e9a358e2563b13a943b618e05837f9f2fb6ab291be61628` / `b39a44022d2ab3421e3d24c10838402b105caa4544ee7d136d4ce9e688fc8ebf` |
| arm64全体ビルドの失敗ログ2件 | `30416594e124d4f4cd0e13c7eae5b8e0cd51e34d864ae5aee1f8cd480fa26af8` / `d42651c855fcbb489ec2ea3e3cc3eec4530a9c11fa2b9d3839f6b21ed36d8f74` |

### 失敗した試行と未確認の範囲

arm64の全体ビルドは、QEMUを作るstageのコマンドがQEMU user-modeの版表示だけで
終わり、`COPY --from=qemu` が `"/opt/qemu": not found` で失敗した。
QEMU stageのキャッシュを使わない追試でも同じだった。最小Dockerfileの対照では
`RUN uname -m` に `aarch64` が出たが、`ARG QEMU_VERSION=11.1.3` を置くと
QEMU user-modeの版表示に変わった。診断用の写しで引数名だけを変えると同じstageの
APT処理が進んだが、全体ビルドの途中で打ち切った。リポジトリーの引数名は変えていない。
公開arm64版の上に同じAPT指定で8件を加えた別の確認用イメージ
（`sha256:266348fa6f341580de1776473c63088e16859d31ed4b0eaf6a7d0f052f0570bf`）では、
一覧取得と3コマンドの起動に成功した。全体ビルドと公開ゲートは、既存のネイティブarm64
CIでの確認が残る。

実機上でのCPU・無線の照会、消費電力、カーネルやデバイスによる機能差は未確認。
製品イメージは変更せず、製品の再構築・起動試験は行っていない。
