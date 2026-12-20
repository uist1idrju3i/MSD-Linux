# task 57: 段階4の最適化比較の製品基準

- 日付: 2026-12-20
- 状態: 基準測定済み。製品設定は変更しない。候補の採否は別に記録する。
- 生の値とハッシュ: [CSV](2026-12-20-t57-stage4-optimizer-baseline.csv)
- 関連: [最適化候補の予備比較](2026-12-19-t57-stage4-optimization-screen.md)

## 条件と判定

| 項目 | 値 |
|---|---|
| ソース | `a0e2994b9c3efb11ebb2ef2006b63cc80c8456ff` |
| Buildroot | `fdd5941e9753447802dc5fdcd67da3fc31f86659` |
| 交差ツール | Bootlin AArch64/glibc stable 2026.08-1、GCC 15.3.0、GNU ld 2.45.1 |
| mksquashfs | 4.7.5、Zstd level 22、128 KiBブロック |
| ホスト | Ubuntu 26.04.1 LTS、Linux 7.0.0-48-generic、x86_64 |
| 開発用OCI | `ghcr.io/uist1idrju3i/msd-dev@sha256:df5a1a652cc43d68ac91d7632c59e83baf1155d3c694c89b46a9b6d365670ea2` |
| QEMU | 11.1.3、raspi3ap、512 MiB。バイナリーのSHA-256はCSVに記録 |

基準は現行の `-Os` とする。候補はOpenSSL・RAUCに限った `-O2`、
認証・データ解錠・データ起動の3本に限った `-flto=1`、
SquashFSのZstd level 19（128 KiB）、512 KiBブロック（level 22）の4構成。
候補でも全体の `TARGET_OPTIMIZATION=-Os` を維持し、構成ごとに独立した出力先を使う。

実効引数、ホスト試験、A/B起動と回復、区画とrootfsのバイト一致、試験前後のハッシュを確認する。
書き込みはアイドルとRAM対照で0、SDの正の対照で装置とデータ区画の両方が
2,048セクター以上を条件とする。サイズ減少やQEMUでの時間短縮だけでは採用しない。
実機での遅延やRAM使用量の許容差は設定していない。

## 手順

1. 固定OCIで製品defconfigの写しに `BR2_JLEVEL=4` を追加し、新規出力を
   `make -C vendor/buildroot BR2_EXTERNAL="$PWD" O="<新規出力>" BR2_DEFCONFIG="<defconfigの写し>" defconfig`
   相当で構成する。実測では空の追加externalを指定した。
   新規出力で `make host-ccache` と `make -j4 V=1` を実行する。
   ダウンロードとccacheは共有したため、構築時間を比較しない。
2. GCCコマンドを抽出し、最後の `-O` とLTO引数を確かめる。
   配布用ELFを `readelf -h -l -d -n -W` で確認し、ELFとイメージのサイズとSHA-256を記録する。
3. `tests/{msd-data-unlock,rauc-update,rauc-backend,rauc-pki,rauc-buildroot}/run.sh` を
   固定OCIで実行する。SDは[スタック探査の書き込み試験](2026-12-19-t57-stage4-stack-clash.md#sd書き込み)と同じ手順で測る。
4. 対象に `OUTPUT_DIR` を設定し、`board/cardputerzero/qemu/test-boot.sh` と `test-ab.sh` を
   1組として5回実行する。試行ごとに別のディスクの写しを使い、初回と初期設定後の再起動を分ける。
   `QEMU_BOOT_TIMEOUT=1800` とし、`QEMU_SYSTEM_AARCH64` のラッパーで
   `-trace enable=sdcard_read_block -D <起動ごとのログ>` を指定する。
   別の試行で各スロットの `--recovery-reset` を実行する。
5. `board/cardputerzero/tools/bench/read-order/` の `squashfs-map.py` で使用範囲を分類する。
   `map-reads.py` で区画（Aはp5、Bはp6）のバイト一致を確認し、
   起動と対応付けに成功し対象区画を読んだ試行を `summarize-reads.py` で集計する。

## 結果

製品ビルドは終了値0。OpenSSLのコンパイル1,788件と共有ライブラリーのリンク2件、
RAUCのコンパイル36件、製品ヘルパー3本で実効 `-Os` を確認した。
RAUCのリンクには最適化引数がなく、対象コマンドに `-flto` はなかった。
rootfsは26,845,184バイト、SDイメージは1,241,513,984バイト、更新bundleは36,233,940バイト。
SquashFSマップは使用範囲26,843,965バイトを過不足なく分類した。

| 起動 | 成功／試行 | readyまでの秒数（中央値、最小–最大） | rootfsの重複を除いた読み出しバイト数（全試行同値） |
|---|---:|---:|---:|
| A・初回 | 5/5 | 429、428–454 | 7,957,504 |
| A・再起動 | 5/5 | 71、70–74 | 7,402,496 |
| B・初回 | 5/5 | 430、428–473 | 7,957,504 |
| B・再起動 | 5/5 | 73、72–78 | 7,402,496 |

読み出しの対応付け20件は終了値0。初読順は同じ条件の5回で一致せず、順序の集計4件はすべて終了値1だった。
読み出し量は記録するが、順番が一定とは扱わない。回復A/Bと試験後の入力照合は終了値0。
120秒を5回測ったアイドルとRAM対照は全区画0、SD対照は装置とデータ区画が各4,232セクターだった。

ホスト試験4組は終了値0。RAUC更新試験の初回は読み取り専用ソースに一時ディレクトリーを作れず終了値1。
書き込み可能なソースを使った最初の2回も、それぞれ10件の失敗とGit参照の6件のエラーで終了値1。
非rootでGit情報を読める構成では、基準より1コミット先で終了値0。
基準と同じコミットの作業ツリーを直接マウントした試行では、Gitの所有者チェックで終了値128だった。
固定OCI内に基準のソースを展開し、Git管理領域のみ読み取り専用で参照した非root試行は終了値0
（計8件スキップ）。失敗した試行の終了値は置き換えない。

QEMUのTCGは対象CPUの命令キャッシュやTLBのミスによる待ち時間を再現しない。
起動時間はホスト負荷を含むため、実機の速度比較には使わない。
QEMUの比較から判断するのは機能と回帰までとし、命令数を採取した場合も実機時間には換算しない。
ブロック装置カウンターは実SD内部の書き込みではない。
実機のRT遅延、RAM使用量、物理電断、LCD・キーボード・I2C・firmware trybootは未確認。
`-Os`、`-O2`、`-Oz` の速度とキャッシュの差は、[実機での比較案](2026-12-20-t57-stage4-compiler-options.md#実機での比較案)に分ける。
