# RAUC⑥bのHTTPS更新のQEMU予備測定

- 状態: full 1本成功。所要時間の見積りが4時間を超えたため、反復・故障注入は中止。
- 日付: 2026-11-30
- 製品source: main `922816928c5637fbdc07020dd445f109b7a90ff4`
- 関連: [⑥aの計画](2026-11-29-rauc-streaming-entry.md#⑥bの計画)、[入口の契約](../design/rauc-update-entry.md)

## 目的と採否の基準

製品のstreaming installをQEMU guestで実行し、TLS・CMS検証後の非実行slot書込み、readback、trying保存までを調べる。
hostだけの通信試験をguest installの証拠としない。

測定前に次の基準を固定した。正常25本は全件でexit 0、両imageのreadback成功、trying=B、tryboot要求を必要とする。
実行中Aのboot/rootfsと共通bootへの書込みは0とする。
故障6本は非0、trying未保存、tryboot未要求、lock解放、RAUC mount残存なしを必要とする。
cancelは実書込み又はreadback中にSIGTERMを送り、保留表示と安全な区切りでの失敗を確認する。
adaptiveは正常全件の内容一致を必須とし、転送の削減率は実測後に報告する。SD writeも同率で減るとは仮定しない。

## 条件と反復

full・同条件A/Aを各5本、adaptiveのindex cold・warm・corruptを各5本、
403・継続429・Range拒否200・切断・install中cancel・readback中cancelを各1本とした。
A/Aはfullと同じbundle・署名・URL・初期SDを使う別runである。
故障は機能確認1回であり、性能の中央値には混ぜない。

最初の有効なfullをpilotとし、build時間とpilotの実測から、残りを含む所要時間を見積もる。
4時間を超えそうなら回数を減らさず中止する。初期の上側見積りは次の式とした。

```text
build秒数 + seed起動秒数 + 失敗した予備測定のQEMU秒数
  + 25 × pilot秒数 × 1.5 + 6 × max(180秒, pilot秒数 × 1.5) + 準備・集計1,800秒
```

pilotは25本に含み、二重に数えない。失敗した予備測定が生じた場合も、その時間を除外しない。
buildも含めた合計14,400秒以内を開始条件とする。開始後も条件別の実測最大値に25%を加え、
未測定の条件はpilotの1.5倍として、残り時間を実行前に確認する。
これは計画用の見積りであり、統計的な信頼区間ではない。

開始時の空き容量は313 GiB。branchは`devin/1796010422-rauc-streaming-qemu`。
`O=output-rauc-streaming-qemu-1796010422/build`、download・ccacheも同じ親の下に新設した。
`CCACHE_DISABLE=1`、並列数6。過去のbuild出力やdownload、ccacheは再利用せず、`*-reconfigure`も行っていない。
guestは毎回新しいVMを起動した。host page cacheはdropしておらず未制御であり、CPU affinityも固定していない。

## 配信と試験用の写し

hostのloopback HTTPS serverをQEMUのguestfwdへ接続し、fixture CAをguestのTLS CA bundleへ追加した。
CMS keyringは製品buildのものを維持した。TLS・host名・時刻・CMSの検証を無効にするoptionは使っていない。
公開GitHubと同じhost名と許可URLの形を使うが、実GitHubには配信を依頼していない。

```text
https://github.com/uist1idrju3i/MSD-Linux/releases/download/fixture/update.raucb
```

fixture CA・hosts・reboot要求の記録・測定scriptは試験用rootfsだけへ加え、製品imageへ戻していない。
初期rootfsは内部版100、署名済みbundleは200。毎回同じseed SDの写しを使い、同版の再適用や版下限の迂回はしない。
確定後のrebootだけを記録用に置き換えた。
fullとadaptiveは同じboot/rootfs image bytesから作り、adaptive宣言と、それに伴うindex・CMS署名が異なる。

未実施条件もrunnerには用意した。index coldはcacheなし、warmはseedの実bytesからhostで作った
4 KiBごとのSHA-256列を`slot.boot.0`・`slot.boot.1`・`slot.rootfs.0`・`slot.rootfs.1`の
`hash-unknown/block-hash-index`へ配置する設計である。RAUCが前回保存したcacheそのものとは区別する。
corruptは同じ長さの列を1 hashずらす。長さが不正なcacheの拒否とは別の条件である。
cache前処理もhostのHTTPSから取得し、fixture用libcurl helperでCA・host名・TLS 1.2以上と取得後のSHA-256を検証する。
warm・corruptは今回のguestで未実行のため、実際のcache利用・復旧は未検証である。

403・429・200・切断は、署名済みmetadataの検証と二度目の同意を通過し、
guestが非実行partitionへの実書込みを検出した後でserver側の故障を有効にする設計とした。
これらとcancelも今回は未実施であり、host試験をguestでの故障注入の代わりにはしない。

## 計測器と集計

HTTP応答body bytes、guest USBnetの受信bytes、更新時間、system used RAM peak、partition別write bytesを分ける。
RAMはMemTotal-MemAvailableを0.2秒間隔で採り、RAUCだけのRSSとは区別する。瞬間的なpeakを保証する値ではない。
HTTP bodyはserverのTLS socketへ渡したbodyの合計であり、固有のbundle bytesやTLS込みのwire bytesではない。
guest RXにはTLSやHTTPなどのoverheadを含む。cache前処理の通信とp7 writeは更新区間から分ける。
indexとstatusはfileの論理長も前後で採るが、p7のblock layerのwriteをfile別に分離した値ではない。
partition statはguest kernelのsector数であり、実SD内部のNANDへの書込み量ではない。

seedは初回のPIN設定と暗号化を含め380秒。
計測器の正の対照として512 bytesを`dd`でp3へ書き、counterの増分8 sector、4,096 bytesを検出した。
block cacheのflushを含むcounterを、書き込んだfileの論理長と同一視しない。
その後のidleでSD全体の増分0を確認した。[原票の抜粋](2026-11-30-rauc-streaming-qemu/seed-control.txt)を収録する。

成功した反復だけを集計し、失敗・欠損・重複run IDは別に数える。
今回は成功1本のため、分布は評価しない。JSONにあるmedian・min・maxも1標本の機械出力であり、ばらつきの評価ではない。

## buildと予備測定の失敗

fresh buildの最初の実行は3,205.044秒でpost-buildのPKI検査に失敗した。
新しい出力先がgitignoreの対象外だったため、秘密鍵を置く前の`git check-ignore`が非0となった。
製品や共有設定は変えず、この出力先だけをローカルの`.git/info/exclude`へ追加した。
同じ新規buildを完了させる再開は62.288秒、終了0。合計は3,267.332秒。
古いbuild treeや開発用秘密鍵は使っていない。
共通sort表に対する`Cannot stat sortlist entry`はpack時の非fatal警告であり、⑥aと同じwrapperとsort表を使った。
個々のmoduleの有無を変更した比較ではない。

`pilot-01`は初回の測定器commit `6d3a2bc1a1533fd9435ac1bb7c07a728055dc97c`で実行した。
TLSの最初のRange応答は206、bodyは4 bytesだったが、署名末尾の再取得は接続期限20秒で計6回失敗した。
製品wrapperは139.94秒で非0となり、英日で再実行を案内した。
全partitionのwriteは0、版下限100、primary A、tryingなし、lock解放、RAUC資源なしだった。
installには進んでいないため、full installの性能値には数えない。

この時のQEMU guestfwdは単一のhost TCP backendに接続する形だった。
一方、fixtureは各HTTP応答で接続を閉じる。serverに届いたHTTP requestは最初の1件だけで、再接続は届いていなかった。
最初のTLS通信は成功しているため、CAの一律拒否だけではこの経過を説明できない。
次の予備測定では、guestのTCP接続ごとに独立したhost接続を作る`guestfwd -cmd`と、
暗号化されたbytesをそのまま渡すrelayへ変更した。

さらに測定器が既に出た失敗終了を見ずに二度目の同意を待ち続けたため、QEMUは1,800秒の期限まで残った。
製品の更新処理が1,800秒かかったのではない。この待機も修正し、失敗した1,800秒を時間枠に算入した。
元のserial、HTTP原票、diskは別名のまま残し、`pilot-02`で同じseedからやり直した。
製品binary・fixture・CA・署名・seed・HTTP serverを変えず、host転送をrelayに変えた結果、
HTTP 206が349件、body 36,325,888 bytesとなり、info・install・readback・trying保存まで成功した。
最初の失敗はfixtureの転送設定に関係するものと判断した。製品側の変更は行っていない。
HTTP/1の各応答で接続を閉じるfixtureの条件は維持しており、実GitHubのHTTP/2性能に外挿しない。

## 実行環境とsource

| 項目 | 条件 |
|---|---|
| host | Ubuntu 26.04.1 LTS、kernel 7.0.0-44-generic、6 CPU |
| host RAM | 32,468,643,840 bytes |
| 開発container | Debian 13.7、msd-dev:local |
| 開発image digest | sha256:d36ae25cd56a7fd4e1354a22fa5c38b3eaacc15f317a97e2065936d265c62e74 |
| QEMU | 11.1.3、raspi3ap、512 MiB、icount=off |
| Buildroot submodule | bbbdab36565d4941b6b0449a0eedb5aac8a10c2e |
| guest kernel | 6.18.64-v8 |
| GCC / RAUC / OpenSSL | 14.3.0 / 1.15.2 / 3.5.9 |
| mksquashfs / mcopy | 4.7.5 / 4.0.48 |

各toolの版は実行binaryから採り、[tool・fixtureのhash](2026-11-30-rauc-streaming-qemu/fixtures.json)へ保存した。
CMSには新規buildが生成した開発用署名鍵と、製品rootfsに入った対応CAを使った。
TLS fixture CAとは別であり、CMS keyringの置換や検証の省略はしていない。本番署名鍵や実Release assetの試験ではない。

製品sourceは冒頭のmain commitであり、後から追加した測定器のcommitと区別する。
成功時のdriver SHA-256は`d204787660ede8b07b8d23269e0b283c4507c542280ee91b084decc093ebe5cf`、
relayは`69703a704ef8b024c12702efc8bda412ac35dc501971823420b0f40208c61523`。
このsourceを本記録と同じbranchに収録した。fixture内の`implementation`はprepare時のrepo HEADである。
製品sourceは[build原票](2026-11-30-rauc-streaming-qemu/build-finished.json)の`source_commit`を参照する。

## 結果と時間上限での中止

| 条件 | 計画 | 有効な測定 | 判定 |
|---|---:|---:|---|
| full | 5 | 1 | pilot-02成功。残り4本は中止 |
| 同条件A/A | 5 | 0 | 未実施 |
| adaptive cold / warm / corrupt | 各5 | 各0 | 未実施 |
| 403 / 429 / 200 / 切断 | 各1 | 各0 | 未実施 |
| install中 / readback中cancel | 各1 | 各0 | 未実施 |

成功したfull 1本の値は次のとおり。比較用の中央値・最小・最大とは扱わない。

| 指標 | 生の値 |
|---|---:|
| 更新区間のguest uptime差 | 471.78秒 |
| QEMU起動・解錠・検査・更新・終了 | 552秒 |
| server HTTP body | 36,325,888 bytes |
| guest USBnet RX | 38,325,621 bytes |
| system used RAM、開始時 / sample peak | 51,548,160 / 73,457,664 bytes |
| p3、非実行bootへのwrite | 67,108,864 bytes |
| p6、非実行rootfsへのwrite | 27,164,672 bytes |
| p7、永続dataへのwrite | 1,851,392 bytes |
| SD全体へのwrite | 96,124,928 bytes |
| p1・p2・p5へのwrite | すべて0 bytes |
| status fileの論理長、前 / 後 | 0 / 723 bytes |

両imageのreadback完了、RAM上の`readback-ok-B`、trying=B、tryboot要求の記録を確認した。
primary A、版下限100、lock解放、RAUC mount・device残存なし。
QMP quit成功、VM終了0、reaped=true、fallbackなし。実firmwareでBを起動した証拠ではない。

build 3,267.332秒、seed 380秒、失敗した予備測定1,800秒、成功したpilot 552秒を式へ入れると、
上側見積りは32,915.332秒、約9時間8分35秒となった。
buildを除いた式のQEMU側だけでも29,648秒、約8時間14分である。
`within_four_hours=false`となった時点でmatrixを開始せず、残り30本は実行していない。
adaptiveの転送削減、A/Aのばらつき、故障時のcleanup・cancelをこの記録から結論づけることはできない。
4時間の許可を超える試行、回数の黙った削減、fs-compareの試行も行っていない。

## 原票と入力

- [生値CSV](2026-11-30-rauc-streaming-qemu.csv)：36行。`valid=0`のcalibration-1を正式なfull-1と分け、欠損条件は0埋めしない。
- [run別JSON](2026-11-30-rauc-streaming-qemu/rows.json)、[反復の充足数](2026-11-30-rauc-streaming-qemu/summary.json)、[時間の見積り](2026-11-30-rauc-streaming-qemu/estimate.json)。
- [fixtureとtoolのhash](2026-11-30-rauc-streaming-qemu/fixtures.json)、[製品binary・sort表のhash](2026-11-30-rauc-streaming-qemu/binaries.json)。image・bundle・TLS CA・CMS CAは個別に記録した。
- [seedとhash](2026-11-30-rauc-streaming-qemu/seed.json)、[計測器の正の対照とidle](2026-11-30-rauc-streaming-qemu/seed-control.txt)。
- [失敗したbuild](2026-11-30-rauc-streaming-qemu/build-failed.json)、[完了したbuild](2026-11-30-rauc-streaming-qemu/build-finished.json)。
- [build出力の抜粋](2026-11-30-rauc-streaming-qemu/build.excerpt.txt)：PKI拒否と、再開後のimage生成を収録した。
- [pilot-01抜粋](2026-11-30-rauc-streaming-qemu/pilot-01.excerpt.txt)、[pilot-02抜粋](2026-11-30-rauc-streaming-qemu/pilot-02.excerpt.txt)。選んだ行のみを収録し、改行をLFにそろえた。
- [HTTPの要約・先頭・末尾](2026-11-30-rauc-streaming-qemu/pilot-02-http.json)。[失敗したHTTPの要約](2026-11-30-rauc-streaming-qemu/pilot-01-http.json)は1 requestのみ。
- [省略した全文logのbytes・SHA-256](2026-11-30-rauc-streaming-qemu/logs.json)。全文は実行時のrepo内出力先に残したが、永続的に公開されるartifactとは扱わない。秘密鍵・PIN・disk全文は収録しない。

## 再生成の手順

再生成には別cloneと新しい未使用の出力先を使う。製品sourceを冒頭のmain commitへ固定した作業branchで、
本branchの測定器5 fileだけを`git archive`で取り出す。これにより製品のcommitと測定器の版を分ける。
開発imageも上記digestへ固定し、`df -h .`で空きを確認する。

```sh
git archive origin/devin/1796010422-rauc-streaming-qemu \
  board/cardputerzero/tools/bench/rauc-streaming-qemu.py \
  board/cardputerzero/tools/bench/rauc-streaming-qemu-guest.sh \
  board/cardputerzero/tools/bench/rauc-streaming-https.py \
  board/cardputerzero/tools/bench/rauc-streaming-fetch.c \
  board/cardputerzero/tools/bench/rauc-streaming-relay.py | tar -x
RUN=output-rauc-streaming-qemu-repro
```

新しい出力先`/$RUN/`をローカルの`.git/info/exclude`へ追記し、
`git check-ignore "$RUN/build/msd-rauc-dev"`が成功することを鍵の生成前に確認する。
以下の各commandのstdout/stderrを別々のlogへ保存し、全文hashは`sha256sum`で採り直す。

```sh
mkdir "$RUN"
docker/msd-dev make -C vendor/buildroot BR2_EXTERNAL=/work \
  O="/work/$RUN/build" msd_cardputerzero_defconfig
docker/msd-dev env CCACHE_DISABLE=1 make -C "/work/$RUN/build" \
  BR2_DL_DIR="/work/$RUN/downloads" BR2_CCACHE_DIR="/work/$RUN/ccache" BR2_JLEVEL=6
TOOL=board/cardputerzero/tools/bench/rauc-streaming-qemu.py
docker/msd-dev python3 "$TOOL" prepare --build "/work/$RUN/build" \
  --fixtures "/work/$RUN/fixtures" --output-dir "/work/$RUN/fixtures"
docker/msd-dev python3 "$TOOL" seed --build "/work/$RUN/build" \
  --fixtures "/work/$RUN/fixtures" --output-dir "/work/$RUN/seed"
docker/msd-dev python3 "$TOOL" indexes --build "/work/$RUN/build" \
  --fixtures "/work/$RUN/fixtures" --output-dir "/work/$RUN/fixtures" \
  --seed "/work/$RUN/seed/disk.img"
docker/msd-dev python3 "$TOOL" run --build "/work/$RUN/build" \
  --fixtures "/work/$RUN/fixtures" --output-dir "/work/$RUN/pilot" \
  --seed "/work/$RUN/seed/disk.img" --variant full
```

TLS CAと開発用署名鍵は新規生成されるため、再生成物は別のhashとなる。元の値は収録したmanifestを参照する。
最初のbuild失敗は出力先をignoreする前、pilot-01の失敗は初回の測定器commitが再現条件となる。
旧測定器は元の失敗を再現する目的以外で使わない。

時間の判定はrunnerの`matrix` actionが行う。今回の実行は次の引数で、
estimate.jsonの保存後に非0となり、次のVMを起動しなかった。
別の測定では各秒数をその回の実測に置き換える。今回の中止後にmatrixを続けることは、本記録の実行許可には含めない。

```sh
docker/msd-dev python3 "$TOOL" matrix --build "/work/$RUN/build" \
  --fixtures "/work/$RUN/fixtures" --output-dir "/work/$RUN/matrix" \
  --seed "/work/$RUN/seed/disk.img" --pilot "/work/$RUN/pilot/result.json" \
  --build-seconds 3267.3319084739977 --seed-seconds 380 --prior-qemu-seconds 1800
```

CSVと充足数の再集計はQEMUなしで行える。`rows.json`は終了状態と失敗も含めて読む。
次の例では本branch上で新しい出力先を指定し、原票を上書きしない。

```python
import importlib.util
import json
from pathlib import Path
spec = importlib.util.spec_from_file_location("meter", "board/cardputerzero/tools/bench/rauc-streaming-qemu.py")
meter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(meter)
source = Path("docs/experiments/2026-11-30-rauc-streaming-qemu/rows.json")
output = Path("output-rauc-streaming-qemu-reaggregate")
output.mkdir(exist_ok=False)
meter.save_rows(output, json.loads(source.read_text()))
csv = output / "results.csv"
csv.write_text("".join(line.rstrip() + "\n" for line in csv.read_text().splitlines()))
```

## host試験

計測器・TLS fixture・relay・集計器のhost試験は18件成功した。
counterの欠損・逆行・重複、成功marker後の異常終了、反復不足、失敗行の除外、時間超過、
Rangeの206・403・429・200・切断、TLS拒否、relayの複数接続とEOFを含む。
これらはhostでの計測器の試験であり、未実施のguest条件を成功と数えるものではない。

既存入口は45件中44成功・実kernel用1件skip、容量helperは2件成功。
容量helperが出した必須引数のusage errorは、欠損入力を拒否する負の対照の期待出力である。
既存transportは8件中1成功・7件skipだった。`MSD_RAUC_NETWORK_HOST`を指定していないためで、
省略された7件をこのfresh buildで確認済みとは扱わない。

## 未確認の点

実機のfirmware tryboot、実SDの電源断、LCD、実GitHubのsigned URLの有効時間はQEMUでは未確認である。
QEMUの転送・時間・write量は実機の値ではない。
実GitHubのasset・redirect先との通信、HTTP/2、異TLS CAの拒否、mounted状態でのwatchdog強制cleanupも今回のguestでは未確認である。
HTTPS fixtureのhost試験はguest側のこれらの未確認を置き換えない。LCDでのprogress表示は視覚的にも未検証である。
