# R08: HTTPS取得子のファイル隔離

## 目的と受入条件

[隔離前の基準](2026-12-21-r08-privilege-baseline.md)では、UID/GID 201の対照プロセスで `/data` を一覧できた。共有DACは変えず、RAUCのHTTPS取得子だけで一覧・読取り・書込みを拒否する。

実子の `CapBnd=0`、`NoNewPrivs=1`、親子ソケットとCA・名前解決の読取りを確認する。対照では一覧・既知ファイル読取り・書込み・rename・link・ブロック装置・不要な継承FDの拒否を確かめる。Landlockが使えない場合は英日併記でローカル更新を案内し、HTTPS要求を0件とする。A/Bの署名済みHTTPS更新から再起動・確定まで、ローカル更新・回復、無操作時のSD書込み0と正の対照、カーネル強化の非退行も受入条件とする。機能確認は各経路1回で、性能の比較には使わない。

## 条件と再実行

- 基準: `89b0bd07d6d4067823379aa6da54baddaa2f5b47`。Buildroot 2026.11、RAUC 1.15.2、GCC 15.3.0、Linux 6.18.64-v8。基準の `O=output/r08-baseline` を再利用してRAUCを作り直した。
- 開発イメージ: `ghcr.io/uist1idrju3i/msd-dev@sha256:df5a1a652cc43d68ac91d7632c59e83baf1155d3c694c89b46a9b6d365670ea2`。QEMU 11.1.3、raspi3ap、512 MiB。USB Ethernetの試験網で外部へは接続しない。
- [取得試験器](../../tests/rauc-buildroot/fetch-user-qemu.py)はスロットごとに別のSD写しを用意し、初回起動と再起動では同じ写しを使う。TLS 1.3サーバーが要求を受け取った時点で実子を採取する。試験サーバーの応答は署名済みbundleではない。

```sh
make -C output/r08-baseline rauc-dirclean
make -C output/r08-baseline -j4
for slot in A B; do
  python3 tests/rauc-buildroot/fetch-user-qemu.py --build output/r08-baseline \
    --slot "$slot" --boundary confined --out "output/r08-fetch-$slot"
done
python3 tests/rauc-buildroot/fetch-user-qemu.py --build output/r08-baseline \
  --slot A --boundary no-landlock --out output/r08-fetch-no-landlock
tests/rauc-buildroot/run.sh
```

## 結果

[生値と失敗試行のCSV](2026-12-21-r08-fetch-boundary.csv)。取り込み条件はまだ満たしていない。

- 先行ビルドではA/Bの初回・再起動の4経路でHTTPS要求を受け取った。Bの再起動時、子はUID/GID 201・group 201、`CapEff/CapPrm/CapBnd/CapAmb=0`、`NoNewPrivs=1`、`Seccomp=0` だった。親の `CapBnd` は `000001ffffffffff`。実子の出力に `HTTPS fetch Landlock applied (ABI 7)` があった。
- 同じ採取でFD 0は `/dev/null`、1/2はRAMのログ、3は親子ソケット、4/5はeventfd、6は別のソケットだった。パッチは転送初期化前に4以上を閉じる。その後libcurlはwake-up用FDを作るが、採取した全FDの生成元を一つずつ追跡したわけではない。
- Landlockを無効にした先行2試行はHTTPS要求0件だったが、試験器が待ち時間を超え、英日併記の案内とRAUC終了値を確認できなかった。要求0件だけでは合格に数えない。
- 再ビルド（08）のA初回と再起動では、Landlock無効時にRAUCが終了値1を返し、英日併記でローカル更新を案内した。試験サーバーへの要求は両方とも0件だった。この対照は `rauc info` を使い、製品の更新入口全体は通していない。
- 先行ビルドのBでも初回・再起動・資格情報回復・回復後の再起動がいずれも終了値0だった。
- 先行ビルドでAの資格情報回復と回復後の再起動は終了値0。署名済みHTTPSの完全更新は準備段階の容量不足と待ち時間超過で止まった。ローカルbundleの更新、同一規則による禁止操作と継承FDの対照、名前解決、最終イメージでのSD計測は未確認。
- カーネル強化ゲートはA/Bとも186件合格、固定基準から据え置きの85件が不合格で、ゲートは終了値0。RAUC Buildrootのホスト試験は36件で終了値0。更新ホスト試験には、Gitメタデータが見えない試行と、DNS保存の10件が不合格になった試行がある。変更による回帰かは未判定。

### 容量確保後の再試験

比較元は `bdad4c4eb6ba0fba51662227232db65d7e9ec2a3`（#415取り込み後のmain）、候補は `dfc70b29b1418ca2f47718fc72d279ddb0f56180`。候補のツリーは先行実装と同一で、再ビルド（08）のカーネル・rootfs・SDイメージは下表のSHA-256と照合した。

再試験の前に、削除対象の小さなログや設定などを原本のまま退避した。未照合の台帳は18,930行で、各項目にSHA-256と「原本と未照合」を記録した。再生成できる205ディレクトリ、128,682,840,064バイトを削除した。削除エラーは0件。最終ビルド、ダウンロード・コンパイルのキャッシュ、使用中の開発イメージは残した。空き容量150 GiBには達しなかった。

- 固定した開発イメージで、双方を独立したGitチェックアウトから `git rev-parse HEAD && tests/rauc-update/run.sh` で実行した。双方とも終了値0。DNS信頼点の保存を含む54件のスイートも、双方で不合格0件、スキップ1件だった。先行の候補と段階4の基準ログでは、保存中の中断6件と保存・障害注入4件の不合格が一致した。今回の比較では10件とも再現せず、原因は未確定。ネットワーク対応ホストRAUCを指定しなかったため、最後の転送試験10件のうち7件もスキップした。
- 再ビルド（08）のA/B初回・再起動はすべて終了値0、HTTPS要求は各1件。初回・再起動はAが570秒・104秒、Bが540秒・125秒。実子のUID/GID 201、`CapBnd=0`、`NoNewPrivs=1` とLandlock ABI 7の適用を試験器が確認した。IPアドレスを指定する未署名応答の試験なので、名前解決や署名済み更新の結果には数えない。
- 署名済み試験bundleの `rauc-streaming-qemu.py prepare` は、1回目はBuildroot出力が読み取り専用、2回目は作業ツリーのGitメタデータが見えず外部サブモジュールの版を取得できなかったため、どちらも終了値1。3回目は出力を書込み可能とし、対応するGitメタデータを参照できる状態にして終了値0。試験用CA・ホスト名・再起動の記録用フックを入れたSD写しの準備であり、完全更新を示す結果ではない。
- `python3 tests/msd-dns/qemu.py --build output/r08-baseline --out output/r08-dns-A --slot A --fixture` と同じ条件のBは、試験用DNSを設定した後、問い合わせ前の `unbound-process` でともに終了値1（Aは554秒、Bは569秒）。AではPID 668の停止と同じ秒にPID 794が起動し、BではPID 668が停止した翌秒にPID 779が起動した。両方とも失敗前にUnboundの資格情報を表示していない。[段階4の追試](2026-12-20-t57-stage4-dns-sysctl.md)では、走査が再起動をまたぐと新PIDを見落とすことを確認した。今回は走査時のPIDを記録していないため、同じ原因とは断定しない。名前解決は合格に数えない。
- 再ビルド（08）のA初回起動後、製品の認証済みシリアル経由で `sync` し、5秒待って `/sys/class/block/mmcblk0/stat` の第7列を採取した。60秒後の増分は0セクター。次に `/data` に4,096バイトを16ブロック、直接入出力と `fsync` を指定して書き、削除と `sync` の後に904セクター（462,848バイト）の増分があった。試験全体は終了値0（492秒）。Bと再起動後のアイドルは測っていない。
- `board/cardputerzero/qemu/boot-test.py --recovery-reset` で、再ビルド（08）のA/B初回・資格情報回復・回復後の再起動を確認した。A/Bとも終了値0。回復後は旧パスワードが拒否され、新パスワードでのログインと `sudo` が成功した。
- ローカル更新の先行試行は `A-normal` でQEMUの待ち時間を超え、終了値1。製品の利用者認証を使う別試行では、AからのインストールとBの再読取り、Bの試行起動と確定、Bの通常再起動を確認した。中断経路ではBへの5,476,352バイトの書込み後にQEMUを止め、旧Aの起動を確認した。中断後の再インストールから試験全体の終了までは、この記録では判定しない。
- `rauc-streaming-qemu.py seed` は初回のパスワード設定プロンプトで先へ進まず、終了値124。試験器は開発用の `root-dev` を選ぶが、このモードでは製品の初回パスワード設定に応答しない。続く署名済みHTTPSのインストールは開始していない。完全更新、同じ規則での禁止操作と継承FDの対照は未確認のままとする。

```sh
python3 board/cardputerzero/tools/bench/rauc-writer-qemu.py \
  --build output/r08-baseline --bundle output/r08-baseline/images/msd-update.raucb \
  --image output/r08-baseline/images/sdcard.img --output-dir output/r08-local-product
```

### ハッシュ

既存のターゲット用CFLAGSを保持してビルドした生成物を、先行QEMUの生ログと区別する。再ビルド（08）は終了値0。先行QEMUの成功をこの生成物の結果には数えない。

| 対象 | SHA-256 |
|---|---|
| 再ビルドログ | `164f0cd4a0dcf6aed92e58e29a3715fc8c9312216df92ddcac81b6f66090ad44` |
| QEMU | `23cbc528607cf91c6344408b0b51611f6e6494697667fa371256cc82c875647f` |
| Image | `14b6abcd52508d53f99fb7a1dc980a224e4e1001b05d35ac15c68df9136292c5` |
| Linux生成設定 | `dd4a068173b9852f461bd9a60a7e60e53284534d463de57f5456b0fc7d76ed5d` |
| rootfs.squashfs | `24b96789daac32fc997931b76d3bfacf582b19520c2595fd50886995e6719a79` |
| msd-update.raucb | `3db496c7998892982b7b81f95f79e6910a9af8efec1fbfbba3a0ffc6fe179c41` |
| sdcard.img | `6072d50cff484a66080685b30edd7a90845f9218ffb49012524d9ab02d4cb693` |
| 先行HTTPS A 初回 | `4613bc8cfda3028950ca4684fc2614feae9aadcc1137f2bcf2dfcf59049cc879` |
| 先行HTTPS A 再起動 | `40911b66640420acbeac704ef571b258f3faa6441a2107b71e04d75a24be2e91` |
| 先行HTTPS B 初回 | `03994aa38fae33849130c3715b9de92320d49b306f2aa6b043553251fadfd46` |
| 先行HTTPS B 再起動 | `5cdeafb3a9386fe13c630ab797eb10034c316fb78c3badbea1c32000fd08e2a1` |
| Landlock無効試行02 | `aff930b1f89c13edb6c041e517e1761594b9abb2d1c4c4c946ff05647bee2b60` |
| Landlock無効試行05 | `18689610ec30863734239b32384b7adefad15a97b5de696300e5bcea5531ca3b` |
| 再ビルド（08）のLandlock無効・A初回シリアルログ | `7c10cf9d685f0ecc40949d9843a1dd7c15ab593d14923bae2d0a948c6b7d7704` |
| 同じ試行のHTTPS要求記録 | `b76ff1034902c9878fab15910c878ffd2990dece60af093c81e9ffb09db75282` |
| 再ビルド（08）のLandlock無効・A再起動シリアルログ | `4a20f48130b1ed553e0d63615c2498fd64281bade062630316f9e0cfcdb63016` |
| 同じ試行のHTTPS要求記録 | `e8bf1345616666bd80b5336cb898ebffa3908beb924c61491f65a73769ac5fb0` |
| カーネル強化ゲート | `dd786f95e2aa421325f83dab2133adba8441e6098a738a3dc4628b8e3fd57e93` |
| 再試験の更新ホストログ（main） | `70b843cbc5f9fb327c918b35b89ff56f65080fbdbfd420df9ee1e81de6db87f3` |
| 再試験の更新ホストログ（候補） | `efa1eb5afd77c697fd189041c3b79ac36d70cc960f39c695f2d4af8941481da0` |
| 先行の更新ホストログ（候補） | `81e6b4b90fe637835beda2d5dab75af5836e0b2d8158bf96c3226fecc45ef963` |
| 先行の更新ホストログ（段階4の基準） | `974987187730de0ab80cd127ead2e427b3bbdf73db3568b8fb97b784d3757d04` |
| 再ビルド（08）のHTTPS A初回シリアルログ | `7056ad5de7b7224a3b9c5515c78d09a87323d8a89f41b0b6036f8059e9db6028` |
| 同じ試行のHTTPS要求記録 | `9caf277bb1ba30aee5349d36de135c9d851404b4769c9a9e74b64e3988d77f44` |
| 再ビルド（08）のHTTPS A再起動シリアルログ | `ec943cd9c3f575cdff76e3def241d8bf04e370d594bb8d2f1ceb31f0d3a8f8b6` |
| 同じ試行のHTTPS要求記録 | `b0fc13bef37abbcef910e9932889bbeca4d539c2cdbe3cd01b80f13a1e139d63` |
| 再ビルド（08）のHTTPS B初回シリアルログ | `e56c18aa2ee17dde5d243e7803d52ab07372864244b84cffbc9170a96ff8dfb2` |
| 同じ試行のHTTPS要求記録 | `181f5e2772f3d284d721a074cc9e9776b43979e8e09517fad937d1647c45bd08` |
| 再ビルド（08）のHTTPS B再起動シリアルログ | `32768cfcacf6445c8aa2296f8d61f53f9102b64d6a4458694926d275b0ba861d` |
| 同じ試行のHTTPS要求記録 | `744401cf4aafb5362056f4025627b109c96c2704b166932ab6bf3eb61e2bde1d` |
| 署名済み試験bundleの準備1回目 | `e331a88c76d1164957627fe09bdc51b67a8e8d07fc0da264787d328ba3f2c83e` |
| 署名済み試験bundleの準備2回目 | `370dce2855d04c4b09a07136591485b076c1a09b73459b2a6ce2637ad405ab50` |
| 署名済み試験bundleの準備3回目 | `2e4ee14ac786b69eebc10d4da76586dc63bd20cec40a06874f8c5dc1d24d87c9` |
| 再ビルド（08）のDNS試験・A初回シリアルログ | `f0a68573c10f63630bb3f358f041d11b9b9427a601284a7cf0d81c7c9b68273a` |
| 再ビルド（08）のDNS試験・B初回シリアルログ | `fdeb46559841e7a6911a17967653dd1ea741cff22e6ea6ce843210071a1c618b` |
| 再ビルド（08）のアイドルと対照書込み・A初回シリアルログ | `82da58fc89d9e8fb863064fc14006f68f853fd8ab1232d360682efce442c09d9` |
| 再ビルド（08）の資格情報回復・A試験ログ | `883ff51c234d72a11158809798295c04837a8e329d2abde800eaa9fd3cbb7a73` |
| 再ビルド（08）の資格情報回復・B試験ログ | `145fd1c460e455fbc0914b39bc2f2b530cf639e23f92490f8d92642e97963862` |
| ローカル更新の先行試行ログ | `d2264cbd3167712b4b8d86701d4d9b97d58864665a51ba511cab4e3d09569d1a` |
| ローカル更新AからBのインストール | `39ae82249d4dce0fa4ba4e04c8ea18c0809564b952012673fc0dd30e367390d9` |
| ローカル更新Bの試行起動と確定 | `56d67923c9caae65dc170c96110a0e0bfe931b03b06043d7d7badcc16b7e7847` |
| ローカル更新Bの通常再起動 | `85f7afe2be62c5f57e710f2421f132b60269f46acf2cc89391978d5bcc61d541` |
| ローカル更新の中断注入記録 | `46bd92e21273bbe7535c2397c990fe0801ff2c187ea2aea0a604bf7e22aa6255` |
| ローカル更新の中断後の旧A起動ログ | `68cc96875e9dbace43e0a378c754a7d5486b38fc6a161f560366f884e8712ae0` |
| 署名済みHTTPS試験の初期化シリアルログ | `12480611c9643b81258dcf88b4e3405c35fd0aee4f9aa08e2256962540e152e1` |
| 退避ファイルの未照合台帳 | `75b2b7d4b40966fb4727068237a0c2b0f2dff5972f7aecd511048e5ac4e97645` |
| 削除済みディレクトリの台帳 | `4d6b681461c8f6f6a9dcdcd2fdf470b49ff250d3b446da1ec85675a5c4f5e963` |

QEMUの結果は実機の回復、電断、SD内部の書込み、実機ネットワークの検証ではない。
