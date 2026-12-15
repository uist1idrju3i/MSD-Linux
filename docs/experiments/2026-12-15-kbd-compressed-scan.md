# kbdの圧縮内容の参照検査

[実験の一覧へ戻る](README.md)

## 計画と採否

基準はmainの`38c4e8b6cef68f2046f1b0bd43a957447238bf58`。
[PR #380](https://github.com/uist1idrju3i/MSD-Linux/pull/380)の失敗jobは`152230044022`、
runは`49452718203`。性能測定ではなく、署名と検査の経路を調べる。
同じ署名前moduleへ、新しく生成したRSA鍵で5回署名し、同じXZ設定で圧縮する。
署名前のhashが1種類、証明書・署名後・圧縮後のhashがそれぞれ5種類なら、
鍵の再生成だけでもbyte列が変わると判定する。完全なkernel buildを5回行う試験ではない。
同じ署名前moduleを2回圧縮する対照も置く。
圧縮metadataだけにtokenがあるときは削除を許し、
展開内容に本当の参照があるときと、展開できないときは削除を拒否する。

## CIで確認できたこと

CI logには`GENKEY certs/signing_key.pem`がある。
製品kernel設定は`CONFIG_MODULE_SIG=y`、`CONFIG_MODULE_SIG_FORCE=y`、
`CONFIG_MODULE_SIG_ALL=y`、SHA256、RSA、`CONFIG_MODULE_COMPRESS_XZ=y`、
`CONFIG_MODULE_SIG_KEY="certs/signing_key.pem"`。
kernelの`certs/Makefile`はこの既定pathを指定したときにOpenSSLで鍵を生成する。
鍵を残した増分buildでも毎回再生成するという意味ではない。

停止した検査は`i2c-designware-core.ko.xz`を参照元として報告した。
旧検査器はfile全体の生byteを検索するが、一致tokenはlogに出していない。
artifact一覧の取得はHTTP 200、zipの取得は認証が必要でHTTP 401だった。
`gh`にも認証がないため、失敗時のmoduleと一致tokenは未取得である。
現在のartifact設定は主にimage・kernel・設定・legal-infoを保存し、targetのmoduleを直接保存しない。
このCI失敗を圧縮byteの誤検知と断定していない。

## 実行方法

```sh
docker/msd-dev python3 board/cardputerzero/tools/bench/module-signing-variation.py --linux output-kernel-hardening-product/build/linux-custom --module output-kernel-hardening-product/target/lib/modules/6.18.64-v8/kernel/drivers/i2c/busses/i2c-designware-core.ko.xz --out output/kbd-signing-variation-01
docker/msd-dev env PATH=/work/output-kernel-hardening-product/host/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin /usr/bin/python3 tests/release-signing/run.py
```

既存のwarmな製品build出力のmoduleとhostの`sign-file`を使う。
kernelの再構築、製品設定の変更、QEMUや実機の検査は行わない。
試験用の秘密鍵は一時領域だけに置き、署名後に消す。
公開証明書のhashと署名済みmoduleだけを記録する。

## 結果

```text
MODULE_SIGNING_VARIATION=PASS trials=5 unsigned=1 certificates=5 signed=5 xz=5
```

[CSV](2026-12-15-kbd-compressed-scan.csv)に5回の全hashを保存した。
[metadata](2026-12-15-kbd-compressed-scan.json)には入力・sign-file・kernel設定のhashと版を収録した。
hostはLinux 7.0.0-48-generic、kernelは6.18.64-v8、
OpenSSLは開発用imageの3.5.10、Pythonは3.13.5。
同じ署名前moduleを同じ設定で2回圧縮した対照のhashは一致した。
5回の圧縮後sizeは9716〜9720 bytesで、中央値は9716 bytesだった。
鍵と証明書の再生成が、同じmodule本体でもbyte列を変えることを確認した。
ただし、元のCIのmoduleで同じtokenが出たことまでは確認していない。

### 偶然一致の見積もり

失敗CIの一致tokenは未取得なので、そのtoken固有の確率は出せない。
検査対象には4-byteの`chvt`、5-byteの`vlock`、それ以上の長さの名前がある。
長さLの特定tokenが独立で一様なN byteの列に出る期待数は
`(N-L+1)/256^L`。前後の英数字とunderscoreを除く境界も独立と仮定すると、
内側の位置ではさらに`(193/256)^2`を掛ける。
期待数が十分小さいとき、これを少なくとも1回一致する確率の近似に使える。
実際の圧縮列が独立一様だと検証したわけではなく、概算のmodelである。

手元のmoduleの圧縮size、N=9728を使った特定token 1個あたりの例を示す。
このsizeも失敗CIのsizeとは限らない。

| L | 境界を考慮した確率の近似 |
|---:|---:|
| 4 | 0.000001287（約78万分の1） |
| 5 | 0.000000005027 |
| 6 | 0.00000000001963 |

複数の名前・file・buildを検索すると機会は増える。
上の値は検索全体の失敗確率でも、今回の原因の確率でもない。
展開後のmoduleにも署名のbyte列は残るため、修正で偶然一致が皆無になるとは主張しない。

## 修正とhost試験

`.xz`・`.gz`・`.zst`はhostの`xz`・`gzip`・`zstd`で展開してから同じ正規表現で検索する。
BuildrootのHOST_DIRまたはtargetの兄弟にあるhost/binを優先し、なければPATHを使う。
展開失敗・decoder不足では停止し、kbdのfileは消さない。
symlinkは従来どおりlink先の名前を検査する。
真の参照で拒否した場合は、次の診断に使えるよう一致tokenも表示する。

host試験は3形式それぞれで空内容・非参照・本当の参照・
連結streamの後半にある参照・壊れた圧縮を確認した。
metadataだけの参照、圧縮suffixのsymlink、zstd不足も検査した。
metadataの対照ではgzipの元file名を`setfont`、展開内容を`module body`とし、
生byteにはtokenがあるが、展開内容にはない条件を作った。

```text
Ran 55 tests in 23.770s

OK
```

zstdを含む全55件を実行した。通常のhost試験でPATHにzstdがない場合は、
実zstdの試験1件だけがskipになる。上記の実行では既存のBuildroot host版を使った。
製品設定、CI設定、署名の強制、署名鍵の生成方法は変更していない。

## 失敗した試行と未確認

最初のhost試行はPATHの先頭にBuildroot host/binを置いたことで、
開発用imageのPythonではなく、縮小構成のBuildroot Python 3.14を選んだ。
`ModuleNotFoundError: No module named '_lzma'`で開始前に停止した。
実行環境を確認し、host試験は開発用imageの`/usr/bin/python3`へ固定した。
検査器自体もPythonの任意moduleに依存しない外部decoder方式に変更した。
Buildroot Pythonでの検査器のimportと引数処理も確認した。
これは製品build全体の再検査ではない。

PR #380では次を試みたが、終了4で認証を要求され、runは再実行されていない。

```sh
gh run rerun 49452718203 --failed --repo uist1idrju3i/MSD-Linux
```

```text
To get started with GitHub CLI, please run:  gh auth login
Alternatively, populate the GH_TOKEN environment variable with a GitHub API authentication token.
```

新しい秘密情報は要求せず、認証できる担当者へ再実行を引き継ぐ。
失敗時のtoken取得、PR #380の再実行後の結果、修正した製品imageの全buildは未確認。
今回の検査はhostのみで、QEMUや実機の検証ではない。

## 証拠と再生成

CIの根拠は[失敗job](https://github.com/uist1idrju3i/MSD-Linux/actions/runs/49452718203/job/152230044022)。
署名試験は上記のscriptと固定した入力hashから再実行できるが、
新しい鍵を生成するため、公開証明書と署名後のhashが元と一致することは要求しない。
CSVのSHA-256は`9e14146a6b2aa6082a6dadc9bc33e3559bf34b6264026400f9f75fa6096ae0bc`。
metadataのSHA-256は`f546f0c3e7decb81546abbc6a2803ca5ca56d3421bbf9eab3ba15136794de9ab`。
