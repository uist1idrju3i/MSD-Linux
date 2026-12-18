# task 57: 削減候補の動作確認

- 日付: 2026-12-18
- 状態: 最終構成の確認完了
- 関連: [構築と生成物の比較](2026-12-18-t57-stage3-reduction.md)

## 起動と書き込みの確認

A/B起動はCIと同じ開発OCI内のQEMU 11.1.3で行う。`run-qemu.sh` が
出力したQEMUのSHA-256は
`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。
ログはスロットごとに別のディレクトリーへ保存する。

| 試行 | A初回・再起動（秒） | B初回・再起動（秒） |
|---|---:|---:|
| base | 702・101 | 590・81 |
| 1 | 509・82 | 570・92 |
| 2 | 609・71 | 601・109 |
| 3 | 496・82 | 466・66 |
| 4 | 517・85 | 520・62 |
| 5 | 840・117 | 807・164 |
| 6 | 537・86 | 531・68 |
| 7 | 895・131 | 796・198 |
| 最終製品 | 438・67 | 443・76 |

表に秒数があるスロットは終了コード0。秒数は並行ビルド時の
観測値であり、起動性能の比較には使わない。
試行7は両スロットで初期ユーザー設定、通常ログイン、専用passwdでの
パスワード変更、再起動後の旧パスワードの拒否と新パスワードでのログインを
確認した。認証なしのsudoは拒否され、認証付きsudoは成功した。
BusyBoxは0755で、一般ユーザーによるBusyBoxのsuとpasswdはともに
終了コード1だった。

最終製品も両スロットで `--password-change` を指定し、初期設定、
ログイン、sudo、専用passwdでの変更、再起動後の旧パスワードの拒否と
新パスワードでのログインを確認した。両スロットとも終了コード0。

~~~sh
o="$PWD/output/component-audit-stage3/6-verified"
OUTPUT_DIR="$o" QEMU_LOG_DIR="$o/qemu-oci-boot" QEMU_BOOT_TIMEOUT=1800 \
  docker/msd-dev board/cardputerzero/qemu/test-boot.sh
OUTPUT_DIR="$o" QEMU_LOG_DIR="$o/qemu-oci-ab" QEMU_BOOT_TIMEOUT=1800 \
  docker/msd-dev board/cardputerzero/qemu/test-ab.sh
~~~

書き込み計測器は開発用イメージのrootログインを使う。製品のroot
ログインを有効化せず、計測用に別の出力先で開発用構成を作る。
ゲストのSD書き込みセクターを、120秒のアイドル区間5回と、RAM上への
書き込み、およびSD上への1 MiBの書き込みで比較する。
実機のSD上の書き込みや、周辺機器を検証する試験ではない。

~~~sh
o=output/component-audit-stage3/base-dev
docker/msd-dev env MSD_UPDATE_VERSION=1797528366 sh -c '
  python3 board/cardputerzero/tools/configure-dev.py "$1"
  make -C "$1" -j6
' sh "$o"
docker/msd-dev python3 board/cardputerzero/tools/bench/write-inventory/run.py \
  --output "$o" --run-dir output/component-audit-stage3/write-inventory-base \
  --variant base --seconds 120 --windows 5
~~~

候補ごとに対応するソースを使い、出力先・計測ディレクトリー・
`--variant` を別にする。 `raw.csv` の前後の累積値から増分を求め、
`metadata.json` の入力ハッシュと対応させる。
認証付きの試行では、`boot-test.py` の `supervise` に
`login_mode="root-dev"` を渡し、ログイン後に計測器の
`guest.sh` の写しを `/run` へ転送して実行する。
乱数対照ではディスク用の `dd` の入力だけを
`/dev/zero` から `/dev/urandom` に替える。ほかの測定窓と、
`run.py` のサンプル解釈・ディスク対照の下限は変えない。
これはアイドルと対照負荷の測定であり、起動・更新・拒否時の
書き込み量を網羅するものではない。

試行8以降で起動故障試験の `health-busy` を再実行する場合は、
新しい開発用出力に次の構成を使い、生成物から試験用fixtureを作る。

~~~sh
o=output/data-boot-acceptance
docker/msd-dev python3 board/cardputerzero/tools/configure-dev.py "$o" \
  --fragment board/cardputerzero/tools/bench/data-boot-acceptance/data-boot-acceptance.buildroot.fragment
docker/msd-dev make -C "$o" -j6
bench=board/cardputerzero/tools/bench/data-boot-acceptance
docker/msd-dev "$o/host/bin/fakeroot" -- python3 "$bench/build.py" \
  --output "$o" --destination "$o/fixture"
OUTPUT_DIR="$PWD/$o" docker/msd-dev python3 "$bench/run.py" \
  --fixture "$o/fixture/sdcard.img" --destination "$o/health" --case health-busy --jobs 1
~~~

### 最終構成の起動故障試験

最終削減構成の開発用ビルドにe2fsprogsを加え、試験専用fixtureを作った。
初回は、試験フックに版下限初期化の対応がなく、初回起動が停止した。
準備完了を待った試験は1,800.476秒で `TimeoutError`（終了1）。
フック修正後は初期設定と再起動を通過したが、試験用のlibexecに
ファイアウォール検査がなく、試行スロットの確定が延期された。
試験は462.201秒で `guest command failed`（終了1）。

試験用libexecから実際のファイアウォール検査を呼ぶようにし、
同じ開発用ビルドからfixtureを作り直した。QEMU 11.1.3で
`health-busy` は473.805秒（初回402.266秒、再起動71.492秒）で終了0。
ファイアウォール検査、試行スロットの確定と版下限の引き上げを通過し、
別のBtrfsとext4を `/data` にマウントすると健全性検査が拒否した。
製品イメージと製品のファイアウォール検査は変更していない。

- fixtureのSHA-256: `c8ae245ce7ea3deedf150eec1f04f28662851e9654abff06a0698d7735ef4112`
- 結果CSVのSHA-256: `d241b67dfa8bb115317afc5acead3cc74ec71c0f3a69233ef5033a627dfbcb98`

### 最終構成の書き込み

候補1・3〜9を含む最終製品で、初期設定と通常ログイン後、試験用SDの写しで
認証付きsudoを使い、上記の120秒×5区間・RAM対照・1 MiBの乱数SD対照を実行した。
候補4・5・7〜9の組み合わせを測ったもので、候補単独への帰属はしない。
同じ削減設定の別ビルドで、開発用のrootログイン経由でも測定した。

| 入力イメージ | アイドル5区間とRAM対照 | 乱数SD対照、512バイトセクター | 終了コード |
|---|---|---|---:|
| 最終製品 | 全デバイスで0 | `mmcblk0` と `mmcblk0p7` 各4,232、ほかは0 | 0 |
| 開発・最終組み合わせ | 全デバイスで0 | `mmcblk0` と `mmcblk0p7` 各4,232、ほかは0 | 0 |

製品試験の前後で元の製品SDイメージのSHA-256は一致した。
製品計測の原票CSVのSHA-256は
`c10cfd7b296953ba22d57ff3ef73112ecdb9ea707f7e90652a3bdb291a0cf851`。
測定対象は指定した窓のゲストカウンターであり、実SD内部や電源断は対象外。

## 試験の経過

- 段階2のイメージでhosttools版QEMU 10.2.1を試したところ、ログに
  `Internal error: synchronous external abort: 0000000096000010 [#1] SMP`
  が出て、初回起動は `TimeoutError` で終了した。削減前のイメージで
  発生したため、候補の失敗とは区別する。使用したQEMUのSHA-256は
  `93e5fe433083b02c1b894c77c22ee200d02428a5d11ddf3cb534abb465ff03d4`。
- 同じ段階2イメージは開発OCI内のQEMU 11.1.3でLUKS2の初回
  フォーマットまで進んだ。複数のビルドと並行した試行は既定の
  600秒で `TimeoutError` になった。この試行は起動成功に数えない。
- 比較用に再構築した `base` でも、QEMU 11.1.3でA/Bともに
  LUKS2の初回フォーマット中に既定の600秒に達した。
  起動を再試行する場合はログを分け、両スロットの制限を1,800秒とする。
  A/Bの再試行ではどちらも初回と再起動で準備完了マーカー、
  ログイン、QMP経由の終了を確認した。
- 試行2の製品イメージをもとにHTTPSの試験用イメージを作った。
  試験は開発用rootログインを前提とするが、製品イメージの
  rootアカウントは無効である。seedの段階で
  `MeasurementTimeout: QEMU supervision deadline reached: 124`
  となり、HTTPS通信の試験には進まなかった。開発構成でも
  seedの起動で同じ制限に達し、終了コード124だった。署名検証は
  試験用入力の準備段階の記録であり、HTTPSの成功とは数えない。
- 開発構成の初回seedログでは `msd-auth: operation failed.` の直後に
  `Boot stopped. Failed to protect /etc. Safe to power off.` が出た。
  基準と試行2の元のfixtureを調べると、どちらも `/etc/shadow` が0644だった。
  測定器が権限確定前のBuildroot `target` を写していたためで、
  製品・開発用の生成済みSquashFSでは0600だった。
  `msd-auth compose` は0600を要求するため、元の試行は
  libcurlによる通信に進んでいない。
- 基準と試行2の再試行では、生成済みSquashFSを展開するように
  測定器だけを変更した。試験用SquashFS内の `/etc/shadow` が
  両方とも0600であることを確認した。構築済みの開発用出力を使い、
  同じ開発OCIで下記の手順を両方に適用した。TLS証明書と
  RAUC開発用署名鍵は各fixtureのものを使用した。
  修正後のseedは基準・試行2ともに終了コード0で、QMPで終了した。
  seedの成功はHTTPS Rangeの成功とは別に扱う。
  fixtureの生成では、製品構築にも使うSquashFSの並べ替え表に対し、
  両方で `Cannot stat sortlist entry` が出た。例えばseedrngの設定と
  起動scriptは両方の展開先に存在せず、並べ替えの指定が無視された。
  fakerootの内部警告も両方で出た。生成とseedは停止しなかったが、
  これらの試行を警告なしの構築とは扱わない。

~~~sh
s=board/cardputerzero/tools/bench/rauc-streaming-qemu.py
for variant in base-dev 2-dev; do
  b="output/component-audit-stage3/$variant"
  f="$b/https-image-fixture"
  docker run --rm --user 0:0 --env HOME=/tmp/home \
    --security-opt no-new-privileges --cap-drop ALL \
    -v "$PWD:/work" -w /work --entrypoint /bin/bash msd-dev:local -eu -c '
      mkdir -p "$HOME"
      s="$1"; b="$2"; f="$3"
      "$b/host/bin/fakeroot" -- python3 "$s" prepare \
        --build "$b" --fixtures "$f" --output-dir "$b/https-image-prepare"
      test "$(stat -c %a "$f/root/etc/shadow")" = 600
      python3 "$s" seed --build "$b" --fixtures "$f" \
        --output-dir "$b/https-image-seed" --timeout 3600
      python3 "$s" run --build "$b" --fixtures "$f" \
        --output-dir "$b/https-image-run" --seed "$b/https-image-seed/disk.img" \
        --variant full --timeout 3600
    ' range-image "$s" "$b" "$f"
done
~~~

実測は生成済みSquashFSの展開に切り替えた作業用の写しを両方で使い、
上の `stat` を展開後に実行した。追跡中の測定器は同じ展開処理を使い、
展開直後にも権限を検査する。

この条件で基準・試行2ともに `full` はホスト側終了コード1だった。
ゲストの更新入口は `NTS time synchronization required before HTTPS install`
を表示して終了コード75を返し、HTTPSサーバーの要求件数は両方とも0だった。
時刻を設定しただけではNTS同期にならないため、どちらもlibcurlの通信に
進んでいない。試行2固有の回帰やHTTPS Rangeの成功とは数えない。
両方のseedは変更されていなかった。

次に、同じseedとバンドルを使い、ネットワークを隔離した開発OCI内で
ローカルNTPsec 1.2.6を動かした。QEMUゲストのNTS接続先とCAを
試験用に変更したが、製品の同期判定とHTTPS検証は残した。
基準では `10.0.2.2:4460` への接続後に `SSL_connect failed` と
`unexpected eof while reading` が出て、同期確認を通過しなかった。
HTTPS要求は0件で、seedは変更されていなかった。この失敗から
libcurlの必要な機能は特定できない。
同じ条件で基準を再試行したが、同じNTS接続エラーが出た。
基準の2回とも終了コードは1、HTTPS要求は0件だった。

試行2ではNTSの同期判定を通過し、Range付きの要求231件に
すべて206が返った。署名検証と版下限の確認は完了したが、適用中に
`HTTPS stage time limit reached; not activated` が出た。ゲストと
ホストはともに終了コード1で、起動先はAのまま、seedも不変だった。
Rangeの応答は確認できたが、更新の完了ではない。基準はHTTPSに
進まなかったため、制限時間に達した原因をlibcurlの設定差と
判断できない。試行2は採用せず、削減前の3項目を維持する。

## ホスト試験と書き込み試験の経過

- 最初のホスト試験はソースのアーカイブで実行したため、Git情報を必要とする
  rauc-update、release-signing、rauc-pkiが失敗した。
  同一コミットをチェックアウトしたソースで失敗suiteを再試行した。
  最初のホスト試験は19 suite中16件が成功し、上の3件は再試行で
  いずれも終了コード0だった。BusyBoxの非表示入力、ネットワーク、
  時刻、DNS、書き込み集計器のホスト試験も終了コード0だった。
  この結果にはゲストでの書き込み測定は含まない。
- 候補6の作業ツリーでホスト試験19 suiteを実行し、18件が成功した。
  rauc-backendは1秒のタイマー試験で採取したプロセスが2件で、
  `AssertionError: 2 not greater than or equal to 3` となった。
  同じ作業ツリーでこのsuiteだけを再実行したところ終了コード0だった。
  この再試行では `Ran 86 tests in 32.669s`、`OK (skipped=1)`。
  LZO・GLibの除外を検査するrelease-signingは
  `Ran 56 tests in 58.827s`、`OK (skipped=1)`。
  試行6のビルドが生成したhost RAUC・OpenSSLで署名試験も実行し、
  `signing-digest: tests=14 failures=0 errors=0 skipped=0`。
  これはhost側での検証で、製品上でのHTTPS通信は対象外。
  開発OCIでBusyBoxの非表示入力、時刻、PQC設定、書き込み集計器を
  それぞれ19、17、15、21件試験し、終了コードはすべて0だった。
- 試行9のソースのホスト試験は19 suite中18件が成功した。
  early-ioの擬似デバイス試験ではm5ioe1を読み込む段階で止まり、
  `early-io end failed; boot blocked; safe to power off` となった。
  同じコミットのearly-io単独再試行は `Ran 24 tests in 22.837s`、
  `OK`。初回の失敗原因は未確定。追加のLZO・GLib回帰試験も含む
  release-signingは `Ran 57 tests in 38.752s`、`OK (skipped=1)`。
- worktreeのGit参照を開発OCIにマウントした一巡でも18 suiteが成功した。
  early-ioの `test_each_module_failure` はモジュール履歴に
  `gpio-forwarder` しかなく、期待した `m5ioe1` がないため失敗した。
  この試験と対象の起動コードは削減前から変えていない。別の一巡では
  early-ioが成功しており、この失敗の原因は確定していない。
  試験用のext4構成を追加した後のqemu-acceptanceホスト試験は
  `Ran 17 tests in 0.110s`、`OK`。ゲスト試験とは区別する。
- 基準の開発用イメージで書き込み計測器を実行した。初回起動では
  ログイン前にデータ領域の確認が続き、300秒の制限で
  `TimeoutError: waiting for b'login:'` となった。採取した入力情報は
  残したが、書き込みカウンターは採取していない。
- 認証付きの起動試験を使った基準の再試行では、アイドル5区間と
  RAM対照は全パーティションで増分0だった。一方、ディスク対照は
  `mmcblk0` と `mmcblk0p7` で各264セクターにとどまった。
  `/data` は `compress=zstd:3` で、対照データはゼロ列だった。
  計測器の下限2,048セクターを満たさず、合格には数えない。
- 基準の3回目は、認証付きの起動試験を使い、ゲスト手順のディスク
  対照だけを圧縮しにくい乱数1 MiBに変更した。120秒のアイドル
  5区間とRAM対照の増分は全対象で0。ディスク対照は
  mmcblk0とmmcblk0p7で各4,232セクター、他は0だった。
  終了コードは0。対照を変更した別試行であり、元の計測器の合格ではない。
  採取先は出力先配下の `write-inventory-base-random/`。
  120サンプルの `raw.csv` のSHA-256は
  `bb1933bcda79bc7b5f865b97fd026272b838fa78e7d96d86ebb05430c59c0f1a`、
  `metadata.json` は
  `467c057db73f0eb88f3fb4712df9cf0f6ad9ed815199e448d5b179107821911f`。
- 試行1の既存計測器も基準と同じログイン待ちで終了コード1だった。
  同じ開発イメージを使った認証付き乱数対照は終了コード0。
  アイドル5区間とRAM対照は全対象で増分0、ディスク対照は
  mmcblk0とmmcblk0p7で各4,232セクター、他は0だった。
  `write-inventory-1-random/` の120サンプルの `raw.csv` のSHA-256は
  `770709e7c50cddfc3a388f2fec7e28eab8e5c7208c97357a395246d30ee16f97`、
  `metadata.json` は
  `d61207c73d67cebd746e7169e637848d1fb68586fd9705aa771cfdc14e4f2f25`。
- 試行2の認証付き乱数対照も終了コード0。アイドル5区間とRAM対照の
  増分は全対象で0、ディスク対照はmmcblk0とmmcblk0p7で
  各4,232セクター、他は0だった。採取先は `write-inventory-2-random/`。
  `raw.csv` のSHA-256は
  `ea733a27bd7683d0ab39529c5145a7ee39673601818e9491e92101946ab48f63`、
  `metadata.json` は
  `cf80de01ba15be7644a76b03dfc247195b04d8ce54decf0cedefddef641594a0`。
- 試行3の認証付き乱数対照は終了コード0。アイドル5区間とRAM対照の
  増分は全対象で0、ディスク対照はmmcblk0とmmcblk0p7で各4,232
  セクター、他は0だった。採取先は `write-inventory-3-random/`。
  `raw.csv` のSHA-256は
  `139f6089f5f7c02e1142db8d25517585339a7cd8a6bdd748d911c0d0c1dfe3e4`、
  `metadata.json` は
  `09105666e8f16c1704c432082bfb5aff5c27ff19bef339ea051a8a55156b08a1`。
- 試行6の認証付き乱数対照は終了コード0。アイドル5区間とRAM対照の
  増分は全対象で0、ディスク対照はmmcblk0とmmcblk0p7で各4,232
  セクター、他は0だった。採取先は `write-inventory-final-random/`。
  120サンプルの `raw.csv` のSHA-256は
  `82f5f0384ef63e3e0ddce0e964cd8c3e2081e449188cc828d2fbbff9ea96b9c3`、
  `metadata.json` は
  `c55cdc3746f51f293bf0efbab546ba7d8d8e2511b118e5f9f82467d3dfd06d6f`。
