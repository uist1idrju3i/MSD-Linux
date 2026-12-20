# task 57: コンパイラーの保護とCPU指定

- 状態: `-fhardened` は予備試験で不採用。製品設定は変更しない。
- 日付: 2026-12-20
- 関連: [最適化比較の製品基準](2026-12-20-t57-stage4-optimizer-baseline.md)、[生の値](2026-12-20-t57-stage4-compiler-options.csv)

## `-fhardened` と現行の保護

製品比較に使う Bootlin AArch64/glibc stable `2026.08-1`、GCC **15.3.0** の Buildroot ラッパーで確認した。14.3 の仕様をそのまま適用したわけではない。Buildroot と開発用OCIの固定版は製品基準と同じ。

| 項目 | 現行構成と `-fhardened` の差 |
|---|---|
| FORTIFY | 製品の `-D_FORTIFY_SOURCE=3` が優先。ヘッダーもレベル3を使用する。明示指定と `-fhardened` を併用すると `-Whardened` が出る。 |
| libstdc++ | [出荷用C++の64規則](2026-12-19-t57-stage4-auto-var-init.md)は既に `_GLIBCXX_ASSERTIONS=1`。単体試験では `-fhardened` が未指定時に1を設定し、明示指定との併用では `-Whardened` が出る。 |
| SSP・PIE・RELRO | Buildroot の SSP strong、PIE、full RELRO/now を維持。GCC はラッパーが渡したリンカー引数がある場合、`-fhardened` 由来のリンカー保護を追加しないと警告した。 |
| スタック探査 | [現行の一部のコマンド](2026-12-19-t57-stage4-stack-clash.md)では4 KiBの探査を明示。`-fhardened` の `-Q` 表示は無効だったが、200,000バイトのスタック配列を使う単体コードでは64 KiB刻みの探査命令が出た。 |
| 制御フロー保護 | GCC の一覧には `-fcf-protection=full` があるが、このAArch64の単体試験の `-Q` は `none`。BTI/PAC/CFIを追加した製品試験は対象外。 |
| 自動変数 | 基準では `uninitialized`。`-fhardened` で `zero` となり、[不採用とした設定](2026-12-19-t57-stage4-auto-var-init.md)が再び有効になる。`uninitialized` の明示指定を前後どちらに置いても明示値が優先し、`-Whardened` が出る。 |

試験は各条件1回。製品のターゲット用 `aarch64-linux-gcc` を `cc` として、引数の前後を変え、CとC++の単体リンクを行った。

```sh
cc --help=hardened
printf 'int main(void){return 0;}\n' |
    cc -Os -D_FORTIFY_SOURCE=3 -fhardened -Werror -x c - -o /dev/null
printf 'int main(void){return 0;}\n' |
    cc -Os -fhardened -Q --help=optimizers --help=common -x c - -o /dev/null
printf '#include <features.h>\n' |
    cc -Os -D_FORTIFY_SOURCE=3 -fhardened -dM -E -x c++ -include vector -
```

現行のFORTIFY指定を残した厳格リンクは、基準がC・C++とも終了0、候補がともに終了1。自動変数の明示指定を前後どちらに置いても `-Werror=hardened` で終了1だった。分離試験では `-Wno-error=hardened` で警告を降格できたが、製品では警告方針を緩めない。現行設定との併用に失敗し、既決のゼロ初期化も再導入するため、製品ビルド、QEMU、SD試験へ進めない。

スタック探査の分離試験では `-Os` に候補の引数を加え、次の入力を `cc -Os -S -x c - -o -` に渡した。`str xzr, [sp, 1024]` は基準0件、`-fhardened` と `-fstack-clash-protection` の各単独指定で4件だった。`-Q` の表示だけでは実効を判定しない。

```c
void escape(void *);
void f(void) { char big[200000]; escape(big); }
```

## 配布ELFとCPU指定

[段階4の追跡ビルド](2026-12-19-t57-stage4-baseline.md)（`08c3ac3fc3bb592491539db86e412d47f1ff6c28`）の `exec.trace` と `stage2_inventory.py` の集計を使用した。最適化比較用イメージとは別の製品ビルド。`target-elf` の `install-source` 対応から3本の `compile_candidates` を取り、`target-wrapper` の `caller` と `sdk`、コンパイラー本体 `cc1`、アセンブラー `as` を分けて照合した。

| 配布ELF | 呼出行→SDK行 | コンパイル記録 |
|---|---|---|
| `usr/sbin/msd-auth` | 2866669→2866671 | `cc1` 4件、`as` 4件 |
| `usr/sbin/msd-data-unlock` | 2866748→2866750 | `cc1` 4件、`as` 4件 |
| `usr/sbin/msd-data-boot` | 2866827→2866829 | `cc1` 4件、`as` 4件 |

3本とも呼出側に3種の指定はなく、SDKと `cc1` には `-mcpu=cortex-a53` があり、明示 `-mtune` と `-march` はなかった。`as` に渡った `-march=armv8-a+crc` は GCC が展開した値であり、ラッパーが追加した指定とは別。

パッケージ単位のSDK呼出しでも `libopenssl` 1,984件、`rauc` 97件すべてが `-mcpu=cortex-a53`。この2パッケージの呼出しすべてを個々の配布ELFに結び付けたわけではない。`target-wrapper` 全18,394件中、残る例外3件は `libargon2` の `-march=native`・`-o /dev/null` の試験呼出し。明示指定を検出すると既定のCPU指定を足さないというラッパーの分岐と一致する。カーネル、配布済みSDKバイナリー、実機互換性や別CPU指定の優劣はこの照合で判定しない。

## 未測定の候補

- `-Oz`: `-O2` と同じ OpenSSL・RAUC の範囲で構成を確認した。判定には製品基準と同じホスト試験、A/B起動・回復、読み出し、SD書き込みが必要。構成の確認だけでは採用しない。
- PGO: 保留。代表的な実機の負荷とプロファイルが必要なため今回は実行しない。QEMUのプロファイルを実機の代用としない。

## 実機での比較案

`-Oz` のコードが小さくなれば、実機の命令キャッシュや命令TLBに収まりやすくなる可能性がある。
一方で、同じ処理に必要な命令が増えることもある。速度もキャッシュの効果も実機で未確認。
QEMUのTCGは対象CPUのキャッシュやTLBのミスによる待ち時間を再現しない。
生成物のサイズ、ゲスト命令数（採取した場合）、機能・回帰を比較し、QEMUの時間を実機の性能判定に使わない。

1. 同じ実機・ストレージ・スロットで3構成を比較する。OpenSSLとRAUC以外の設定を固定し、
   `rauc`、`libcrypto.so.3`、`libssl.so.3` のSHA-256と `.text` のサイズを記録する。
   テストプロセスが各構成のライブラリーを読み込んだことを確認する。
2. 製品と同じライブラリーを使う試験用クライアントで、ローカルのTLS接続を同じ条件で繰り返す。
   RAUCは同じ署名済み試験バンドルをRAM上に置き、検証を有効にした `rauc info` を測る。
   SDや外部ネットワークの待ち時間を避け、処理件数と終了値を照合する。
3. CPUコアと周波数の条件をそろえ、温度とバックグラウンド負荷を記録する。
   事前の実行なしとウォームアップ後を分け、各条件を5回以上、3構成の順序を交替して測る。
   経過時間と `perf stat` の `cycles`、`instructions`、`L1-icache-load-misses`、`iTLB-load-misses` を
   処理件数で割り、中央値と最小・最大を比べる。
   `perf list` と試行でPMUのイベント対応を確認し、未対応や計数不能は0ではなく未計測と記録する。
   同時計数で多重化する場合は、イベント群を分けて同じ負荷を測り直す。

| 生ログ | SHA-256 |
|---|---|
| 追跡ビルドの `exec.trace` | `19bf968557b499adaff574054db1db2506f06e5f59c3aa88f66aa33eda70d0a6` |
| 追跡ビルドの詳細JSON | `77583a7c6f7a9784f0cac0810433ab08d432f08e76de00e08dd7650002da6712` |
| 最初の単体試験（シェルの引用誤り。判定外） | `b7e6b2c78761df193def387ce7d6ecf790ee173a791f43fb44bc9c7e4f5bedec` |
| 厳格リンク・引数順序の再試験 | `7ef762a61119e66d5788793564711d23b7915da739fa9b6a6e3e025d97f0aeb6` |
| オプションの分離試験 | `a173592421b42e21f68dea379cde259d02ab97e7b7744bdda13309dd0cb277f2` |
| スタック探査のアセンブリー | `ed7ea58b58677c0e3d3d9e46a7558be633ec7b7236f47b6bbd92426f88b5051b` |
