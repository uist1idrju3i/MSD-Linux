# 署名済み無線規制DBの製品イメージ検証

- 日付: 2026-12-23
- 関連: [部品の採否](../research/component-options/wireless-regdb.md)、[Task 79](2026-12-22-t79-no-bluetooth.md)

## 目的と採用条件

製品イメージの起動時に見つからなかった `regulatory.db` を、上流の署名とともに配布する。既存の署名検証を維持し、カーネルがDBを読み込んで国を選べることを確かめる。

採用条件は、カーネル強化の新規失敗が0件（基準はA/B各186成功・85失敗）、対象ELFの検査成功、A/Bの初回起動・回復・再起動、仮想Wi-Fiの全ケース成功。A/Bと仮想Wi-Fiの保存シリアルで従来の欠損2行と署名エラーが0件であることも確かめる。仮想Wi-Fiでは署名必須の生成設定とゲストのファイルハッシュを照合し、nl80211で `JP` への変更と `00` への復帰を読み返す。証明書の読み込み通知だけではDBの署名検証が通ったとは判定しない。使い捨てディスクのアイドル中の書き込み増分は0とし、書き込みを行う対照では正の増分を求める。

## 条件

基準は `0d99d0dc22dd7b0f3eac68a60f168e480b9d42f1`。製品defconfigのパッケージ選択だけを変える。カーネル設定とBroadcomのファームウェアは変えない。出力先 `output-product` を新規に作り、ダウンロードキャッシュのみ共用する。構成と動作の合否を扱うため、各起動経路と仮想Wi-Fiは1回ずつとし、所要時間を性能として比較しない。

Buildroot 2026.11は `fdd5941e9753447802dc5fdcd67da3fc31f86659`、Raspberry Pi Linuxは `a40f735325391b1705161b07f36ed45e1bf04521`。開発用イメージは `ghcr.io/uist1idrju3i/msd-dev@sha256:ada68ef21943afe7369d8ec3130a78b84d6d7e9539dd0be59d36e2521a6a3402`。ホストはamd64のUbuntu 26.04.1 LTS、Linux 7.0.0-48-generic、rootless Docker。QEMU 11.1.3は `raspi3ap`、512 MiB、TCG、`icount` 無効で使う。

## 手順

固定開発用イメージで実行する。Git worktreeを使う場合は、ソースとGitメタデータをホストと同じ絶対パスにマウントする。

~~~sh
make -C vendor/buildroot BR2_EXTERNAL="$PWD" O="$OUTPUT_DIR" msd_cardputerzero_defconfig
make -C "$OUTPUT_DIR" -j6
make -C "$OUTPUT_DIR" legal-info
board/cardputerzero/tools/check-kernel-fragment.sh board/cardputerzero/linux.fragment "$OUTPUT_DIR/build/linux-custom/.config"
python3 board/cardputerzero/tools/bench/no-bluetooth-qemu.py --build "$OUTPUT_DIR" --out "$EVIDENCE/a" --slot A
python3 board/cardputerzero/tools/bench/no-bluetooth-qemu.py --build "$OUTPUT_DIR" --out "$EVIDENCE/b" --slot B
python3 tests/msd-network/hwsim_qemu.py --build "$OUTPUT_DIR" --out "$EVIDENCE/hwsim" --signed-regdb
~~~

## 配布物の確認と構築時の問題

[固定Buildrootのハッシュ](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/package/wireless-regdb/wireless-regdb.hash)に照合した2026.09.03の配布物から、DBと署名を展開した。固定カーネルの `wens.hex` から取り出した証明書を指定し、OpenSSLの `cms -verify` で署名を検証した結果は `CMS Verification successful`。これはホストでの配布物検証であり、QEMU内のカーネルによる検証とは分けて扱う。

| 配布物 | バイト | SHA-256 |
|---|---:|---|
| `regulatory.db` | 6,348 | `7e236caecd939c8ec98be4870bf30422f28ffef2565a38aaaa2d9ddabd0c2641` |
| `regulatory.db.p7s` | 1,085 | `50332f0db09b8bcc719235ec4985c27377f2cc2f42abb7b5dcf951866c5a888a` |

最初の構築はコンテナーから固定M5Stack submoduleを参照できず `M5STACK_CARDPUTERZERO_VERSION is empty` で停止した。submoduleを初期化し、worktreeとGitメタデータを同じ絶対パスにマウントして再開した。この構築では読み取り専用のGitメタデータを更新しようとしたため `index.lock: Read-only file system` が出た。構築結果と、生成された設定・イメージの照合を別に記録する。

## 生成設定と配置先

Buildrootは生成設定でCRDAを無効にしたまま、`target/lib/firmware/` にDBと署名を導入した。完成したSquashFSから取り出した `/lib/firmware/` の両ファイルは、配布物および配置先と一致した。

構築の再試行では、製品カーネルを構築できた後、RAUC開発用鍵の配置先がGitの無視対象でないため、`git check-ignore -q` が失敗した。`/output-product/` を無視する一時的な除外ファイルをGitに渡して構築を再開し、終了値0で完成した。追跡するGit設定や製品設定はこの対処で変えていない。失敗時の構築ログのSHA-256は `f457c91f36904d42925afb8641c206988e8ddf81f4cdac2088750477e50525fb`、成功時は `5b36e26c4779f2cc52a9265efc08724773112d602cfbea418a2b27d832c65ad9`。

構築時のソースは基準コミットと製品defconfigへの1行追加。基準との差分のSHA-256は `50c9f1f41da729becab5a0a3803b319322cc678ab4db6dfd2fac7f038e25f2ad`。GCCはBootlin 2026.08-1の15.3.0。QEMU実行ファイルのSHA-256は `2eff884d459da3b0253f5dd066736f9a07adbcfba725c5c276f0eb247268c936`。

| 生成物 | バイト | SHA-256 |
|---|---:|---|
| Buildroot `.config` | 138,561 | `35b9b3a710626fd7d8e6a62e737c10a328ea7d50a3bdd4a634921dbecdf5c06b` |
| `Image` | 19,257,856 | `d50f0777247115a3a97d9b6ee83dde90cf82648f40153cc2097affd9d353457f` |
| `rootfs.squashfs` | 26,542,080 | `b870253c20e9715429aa6c6b03edfda5c54f26ea9328a96557be6e23f186aa0e` |
| `sdcard.img` | 1,241,513,984 | `3d5b498a3c09b8ed87e0194706bfc524c149b23a9213e72a918db93e637c5d59` |

完成したSquashFSから取り出した `wpa_supplicant`、`msd-wifi`、`msd-network-launch`、`msd-firewall-monitor` は、いずれもAArch64のPIEで、RELRO、即時束縛、実行不可スタックを確認した。

`make legal-info` の `manifest.csv` と、製品CIと同じ手順で生成したCycloneDX SBOMに、wireless-regdb 2026.09.03とISCライセンスが載った。SBOMの配布元とアーカイブのSHA-256も固定レシピと一致した。

| 記録 | SHA-256 |
|---|---|
| `legal-info/manifest.csv` | `cb59fc2edf15c0d2be451596a6b6f248a70d208a5663a1f042bb14d69ffae42c` |
| `buildroot-show-info.json` | `882e2c5853d752157f51dd7722a333a5c768bb839d8a5640e03c4e0d2bdd92a6` |
| `sbom.cdx.json` | `681183c977a62014fc05887f153bb135749470755bc5cd018038af77d8be6b94` |
| ELF検査の出力 | `81d53aa134ded0f643c26b06764e22ba89ff235a6d98772cd1fae82d5d717440` |

Linux 6.18.64の生成設定のSHA-256は `b42f416f6c712167aababac6c6625ff6605c1cca6c69fa595e29a3fc85827b5b`。署名必須と同梱鍵の両設定が有効で、Task 79の製品設定とバイト単位で一致した。kernel-hardening-checker v0.6.17.1でA/Bとも186成功・85失敗、新規失敗は0件だった。両slotのJSONのSHA-256は `06edabf1d0b949bd01b638f6a531535791f5544f09e302437f2daee4b18b3ca9`。

カーネルfragment検査は `expected CONFIG_NODES_SHIFT=1, got n` の1件で失敗した。Task 79の生成設定を同じ検査器に渡しても同じ1件が出た。固定カーネルではこの項目は `NUMA` に依存し、製品では `NUMA` を無効にしている。今回の変更ではカーネル設定や検査を変えない。

## A/B起動と書き込み

最初の検証は、Dockerへの証拠保存先を相対パスで渡したため、ゲストを起動する前に失敗した。コンテナー側の配置先を絶対パスにして、同じ生成物で実行した。

| スロット | 初回起動 | 回復 | 再起動 | アイドル増分 | 書き込み対照 |
|---|---:|---:|---:|---|---|
| A | 440秒 | 79秒 | 118秒 | 0, 0, 0, 0 | 856, 0, 0, 856 |
| B | 439秒 | 78秒 | 119秒 | 0, 0, 0, 0 | 856, 0, 0, 856 |

全6起動で終了値0、QMPによる終了、プロセスの回収を確認した。増分は順に `mmcblk0`、`mmcblk0p5`、`mmcblk0p6`、`mmcblk0p7` の書き込みセクター数。6本のシリアルログに、DBの欠損・形式・署名エラーはなかった。

| スロット | 起動 | シリアルログのSHA-256 |
|---|---|---|
| A | 初回 | `5195d12bf7f1b625e634ecf62e61f522e927aa7bc1067b958d3f914788893448` |
| A | 回復 | `8338e8092c9f6fa28657cb0ea0126b3cf33b46539092d0ae741e84c15ae75680` |
| A | 再起動 | `028113ce04253b015b02c2cfa424aca7d0ea0bc575600f45d46fef2caeca7ddf` |
| B | 初回 | `db3534cf1ef332dbbb1cbff22d0512ea3bdd371d095af4c3ebb1ba145aaf7789` |
| B | 回復 | `f051bb07542061b1d0a3ecff71667c740f7cae601996cef8936d1c5e3e56bfb2` |
| B | 再起動 | `408ecc53ee73f5d33b111bddc02c1e19cb493ccf6c1c927c0ed0a18172ee0f7b` |

## 仮想Wi-Fiと採否

mac80211_hwsimは968秒で終了値0。ゲスト内でDBと署名のハッシュを照合した後、`HWSIM_REGDOMAIN=JP`、`HWSIM_REGDOMAIN=00` を順に得た。固定カーネルは署名を通らないDBを採用しないため、署名必須設定と照合済みのDBで `JP` を読み返せたことを採用の証拠とする。仮想Wi-FiのシリアルにもDBの欠損・形式・署名エラーはなかった。Wi-Fiの既存ケースとファイアウォール監視も合格し、`HWSIM_WRITE_CALIBRATION=PASS` と `HWSIM_IDLE_WRITES=0` を得た。

| 記録 | SHA-256 |
|---|---|
| `hwsim/serial.log` | `74a7544752bc77cbedcbde1d7b658bda195ed18c8190a1689b8eac5867473acb` |
| `hwsim/guest.log` | `f4288fabdceb6c34556f0eaf8ac5913f98a66a24d0e25cfafb3887609fdaeb1d` |
| `hwsim/result.json` | `403b78e9581c9a90593428236f02890234285920bc2e2c9deb3ba57677257cf3` |
| `hwsim/metadata.json` | `89dc2c7e20cf56d7b568b6ea1984d5234fc66546e513c8950a32a2dae2411381` |

起動時間と書き込み増分は[生の測定値](2026-12-23-wireless-regdb.csv)に記録した。シリアルとゲストの出力は非公開で保管し、上記の手順で再取得できる。今回の採用条件を満たしたため、署名済みDBを製品に収録する案を採る。

## 検証の範囲

QEMUで確かめるのは、カーネルが上流の署名済みDBを読み込み、仮想無線で規制ドメインを変更できることまで。実機の国別チャネル・送信電力、Broadcomファームウェアへの反映、物理SD・FTL・実電断、LCD、キーボード、I2C、firmware tryboot、Standard/Liteの実機受入れは確かめられない。
