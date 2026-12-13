# 時刻取消通知の修正後のDNS段階3受入れ

- 状態: 更新入口修正後のfresh A-01/B-02と各diskの再起動採用は成功。B-01の起動停止は別記し、原因は未解明。実機は未確認。
- 日付: 2026-12-13
- 関連: [月別索引](2026-12-index.md)、[時刻通知の修正](2026-12-13-msd-time-cancel.md)、
  [直前のDNS失敗](2026-12-13-dns-stage3-acceptance.md)、
  [初回548秒の記録](2026-12-09-dns-stage3.md)

## 目的と採否の基準

msd-time修正branchの`d1953c8e269f426e262dc9d01dbe33abbfd921a2`をDNS branchへ通常mergeする。
製品imageを再buildし、DNS helperのsource、BusyBoxのpatch適用結果、
time/DNS/anchor/BusyBoxのtargetとSquashFS、SD両rootfs slotを照合してから検査する。
この受入れに製品codeの追加変更はしない。

正しい入口のanchor_qemu.pyでfresh Aを3回、Bを3回実行する。
新IDはaccept-timecancel-A-01〜03、B-01〜03。
A-01は同じdiskで実際に再起動し、checkpoint採用とhash一致も要求する。
DNSSEC正負、NTS sys同期、RAM追跡、通常時write増分0、操作中保存、
不正checkpointの保持、英日併記の省略表示、unbound-checkconfの成功を全回で要求する。
6回と再起動がすべて終了0のときだけ、正本・pending-work・Wikiを実装済みへ更新する。
1回でも失敗したら診断を保存して後続を実行しない。privacy監視は維持する。
初回・再起動・失敗を分け、所要時間の中央値・最小・最大はslot別に示す。
回数は利用者指定の3回ずつであり、統計的同等性や性能の結論には使わない。

## 固定条件と手順

Buildroot 2026.11・GCC 15.3.0・kernel 6.18.64-v8、
Debian 13.8の開発imageでQEMU 11.1.3、raspi3ap・512 MiB・CM0 DTBを使う。
QEMU binary hashは`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。
warmなoutput-rauc-tls-productでBusyBox、msd-dns、msd-timeをdircleanする。
ccacheは直前に1日超のentryを削除して34 MiBへ減らした状態で、
以前のbuild時間と比較しない。local DoT fixtureを使い、provider・基準DSは変えない。
各試行で同じbuildのSDをfresh copyし、既存の試行先がある場合は実行しない。
runner・hookは試行中に変更しない。

```sh
docker/msd-dev make -C output-rauc-tls-product busybox-dirclean msd-dns-dirclean msd-time-dirclean
docker/msd-dev make -C output-rauc-tls-product all
docker/msd-dev python3 tests/msd-dns/anchor_qemu.py --build output-rauc-tls-product \
  --out output/dns-stage3/accept-timecancel-A-01 --slot A --fixture --checkpoint-reboot
# A-02、A-03、B-01、B-02、B-03はそれぞれ新しいoutを指定し、checkpoint-rebootは省く。
```

## 計測器と未確認の点

既存runnerのprivacy監視・失敗診断・checkpoint hash検査を維持する。
write counterは操作前後に増える正の対照と、続く30秒idleの増分0を各回で検査する。
不正checkpointは保存拒否後もbyte単位で残る負の対照を使う。
過去の失敗・無効試行は上記の別記録に残し、今回の成功数へ混ぜない。
548秒の初回との原因の一致は、当時のlogで分かる範囲だけを照合する。
実機・長期RFC 5011 rollover・LCD・keyboard・I2C・firmware tryboot・物理電源断は未確認。

## 結果

製品sourceは通常mergeの`b5543b6cde3f8f01f1534937cc364d38c1ceb530`。
buildとimage照合は終了0。source、patch適用後のBusyBox、targetとSquashFS、
SDのA/B両rootfsが一致した。verify_product_07.pyは以前の検証器の別の写しで、
NTS launcherのsourceとbinaryを照合対象へ追加した。製品codeは変えていない。

```text
DNS_CHECKPOINT_REBOOT slot=A status=0 seconds=116
DNS_QEMU slot=A fresh=1 status=0 seconds=939
DNS_QEMU slot=A fresh=1 status=0 seconds=962
DNS_QEMU slot=A fresh=1 status=0 seconds=933
DNS_QEMU slot=B fresh=1 status=0 seconds=998
DNS_QEMU slot=B fresh=1 status=0 seconds=927
DNS_QEMU slot=B fresh=1 status=0 seconds=937
DNS_TIMEFIX_ACCEPT_SIX_AND_REBOOT=1
```

Aは最小933・中央値939・最大962秒、Bは最小927・中央値937・最大998秒。
A-01の939秒はfresh本体で、別の再起動116秒は混ぜない。
各freshの全文logを読み、DNSSEC正負、NTS sys同期、RAM追跡、通常通信でのSD write増分0、
操作中checkpointとその後30秒idle増分0、不正状態の保持と英日skip、
unbound-checkconf、秘密漏出検査の成功markerを照合した。

| 試行 | PCAP packets | 平文DNS 53 |
|---|---:|---:|
| A-01 | 8159 | 0 |
| A-02 | 8647 | 0 |
| A-03 | 7781 | 0 |
| B-01 | 8058 | 0 |
| B-02 | 7830 | 0 |
| B-03 | 8095 | 0 |

local DoT fixtureは動的portを使うためdot853は全回0。
fixtureの背後はGoogle DoHであり、製品providerの実網受入れではない。
試験CA、profile、fixture launcherはguestのRAMへbindした写しだけで、製品imageに入れていない。
同意後のcheckpoint試験はRAUC installを終了17のstubへ置き換え、保存経路を通した。
実bundleの更新成功やfirmware trybootの検査とは扱わない。

### 再起動による採用

freshで保存したcheckpointのSHA-256は
`3615287df147a60d1efaca74d82630a57d8318005b2eea8d6e95ca5ab524f458`。
同じdiskで再起動し、REBOOT_CHECKのsha256sum -cが成功してから、時刻を設定してUnboundを待った。

```text
/data/msd-dns/root.key: OK
DNS_ANCHOR_SEED=checkpoint
DNS_ANCHOR_REAL_REBOOT_ADOPTION=1
```

再起動側でもRAM fileのUID 205・mode 600、unbound-checkconf、privacy検査が成功した。
集計時はdigest文字列そのものをreboot.log内に探して一度失敗した。
同logはsha256sum -cのOKだけを表示するため、freshのdigestとreboot-result.json、
REBOOT_CHECKの実行順序、上記の成功出力を照合する方法へ訂正した。製品の失敗ではない。

### 入力の照合値

| 対象 | SHA-256 |
|---|---|
| anchor source | `f7a9a413a54cccb1488c6e7189315656f93523f89a8073ffaae5eae81601291e` |
| image内anchor | `ec5e2cd4114ebf805a796de687b32138e8b2111aa7e4e6eba23fb23458cec309` |
| patch適用後のimage内BusyBox | `5ae679916752a4b16e9568787d5bcc0dafcddf21f26a44d62ebc5d4796302274` |
| image内time launcher | `103461d81f4dbcf1ab8e8aa094cf8c4cff46c0330eaa2b500719dc1a6fa95f92` |
| SD両slotのrootfs | `1a53e11a85b8062e3d89f74ef6bd630c3ca6e5c3a23bdde26aaa04b714d6fa4c` |

### 初回548秒との関係

元のqemu-A-01/fresh.logを再読した。RTC不在の待機とDNS unavailableはあるが、
launcher.log、time-known、process情報、ECANCELEDの記録は残っていない。
後続の652秒の失敗ではsettime側のOperation canceledとmarker不在を採取した。
今回、その経路の修正を取り込んで6回と再起動が成功したことは確認できる。
548秒の失敗も同じ原因だったと示す記録はなく、原因不明・限定再試行では再現せずとして残す。

## 証拠の保存

生log・process記録・PCAP・結果はoutput/dns-stage3/accept-timecancel-A-01〜03、
B-01〜03に保存した。入力とimageの照合はresume-07-build-hashes.json、
全fileのhashと6結果はresume-07-final-evidence.jsonへ保存する。
保全用のtimefix-evidence-inputへlog・JSON・PCAP・公開CAをコピーし、個別SHA-256を照合する。
秘密keyとdiskはarchiveへ入れず、元の試行先に残す。再生成は本文の手順を使う。

全file一覧のSHA-256は`bb4c60ab09c56bf6d0d7f60cf1d2f3666816f26a0bf302aef056d128351f029d`。
tests/msd-dns/evidence.pyで成功A/Bとguestのbinary hashを検査して、
timefix-final-evidence.tar.gzを作成した。52 fileを格納し、読み戻した全fileのhashが一致した。
archiveのSHA-256は`3a9b17c1ed4bc5e380988f26f01c41e57a0fe506cbecca5540b885b9c4be5103`。
検証器のsource、製品sourceとpatchの写しもsource-snapshots.jsonに含めた。
原本は削除していない。保全用copyを作り直す場合も新しいwork・archive名を使う。

## review後のcheckpoint保存中断

mainを通常mergeした3bc951cでも、保存時の表示は中断不可なのにDEFERが0のままだった。
実helperのfile fsync前とrename後のdirectory fsync前でLD_PRELOADにより停止し、
updaterへSIGINT・SIGTERM・SIGHUPを送った。修正前は6条件すべてで、
保存の再開を待たずにupdaterが終了した。file fsync前は一時fileを作成済みの経路である。
旧checkpointを置き、RAM側のcountだけを変えて保存を必要にした。

保存stageの開始前からDEFERを1にし、既存の待機loopと安全な区切りでの中断を使う。
file write・fsync・rename・directory fsyncが完了するまで子を終了させない。
中断不可の英日表示を維持し、signal受信時には保留中の英日表示を出す。
checkpoint保存後に中断し、RAUC installとslotへの書込みには進まない。

追加したhost試験は6条件で待機継続、妥当な新checkpoint、残存一時file 0、
旧inactive slotの非変更、install未実行を検査する。
正常・保存省略・保存失敗の既存試験も維持した。

```sh
docker/msd-dev python3 tests/rauc-update/run.py UpdateTests.test_dns_checkpoint_cancellation_waits_for_durable_save
docker/msd-dev python3 tests/rauc-update/run.py
docker/msd-dev tests/msd-dns/run.sh
```

修正前は1試験・6 subtestが失敗。修正後はRAUC 53試験成功（skip 1）、
DNS 26試験とanchor 10試験が成功した。raw logはoutput/pr374-checkpoint-before.log、
pr374-checkpoint-after.log、pr374-checkpoint-dns.logへ保存した。
前節のQEMU 6回はb5543b6の結果であり、この中断修正後のQEMU再試験ではない。
SIGKILL・物理電源断・実SDの耐久性はこのhost試験の対象外。

## 保存結果の表示中の中断

e0559b8では、保存が終わった後のstage.outの表示中に中断すると、
要求を保留したままinstallへ進んだ。catを待たせるhost試験で
SIGINT・SIGTERM・SIGHUPの3条件ともinstall実行を検出した。
installの直前とrun_stageの開始時にCANCELLEDを確認するよう修正した。
表示は既存の英日併記の「安全な区切りで中断」を使う。
同じ試験の中断なしの対照はinstallへ進み、中断3条件はinstallせず、
非実行slotが変わらない。RAUC全体は54試験成功（skip 1、59.677秒）、
DNSは26試験とanchor 10試験が成功した。実行コマンドは前節と同じである。
logはoutput/checkpoint-output-before.log、output/checkpoint-output-rauc-final.log、
output/checkpoint-output-dns-final.logに保存した。QEMUの再試験はしていない。

## 更新入口修正後のimage再受入れ

製品sourceは06105a80c31a6bf614a653b42cd4ff8ac7ab77fa。
更新入口を変更したため、変更後のimageをbuildし直した。
利用者指定の最小確認としてfresh A/Bを各1回とし、
両方で同じdiskの再起動とcheckpoint採用まで要求した。
新IDはaccept-entryfix-A-01とaccept-entryfix-B-01。
採否の基準は両fresh・両再起動の終了0、保存hashの一致、平文DNS 0、
privacy監視の成功であり、1回でも失敗したら後続を実行しない。
所要時間を性能の結論に使わない。

### 固定条件とbuildの照合

前述と同じBuildroot 2026.11、GCC 15.3.0、kernel 6.18.64-v8、
QEMU 11.1.3・raspi3ap・512 MiB・CM0 DTB、local DoT fixtureを使った。
QEMU binary hashは前述のd3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36。
warmなoutput-rauc-tls-productを再利用し、BusyBoxとmsd-dnsをdircleanした。
msd-timeはsource一致を照合して再利用し、ccacheの統計は採っていない。
build前のSD imageは別のxzへ保存してhashを照合した。
buildとimage検証は終了0。製品codeとrunnerは変更していない。

```sh
docker/msd-dev make -C output-rauc-tls-product busybox-dirclean msd-dns-dirclean
docker/msd-dev make -C output-rauc-tls-product -j6
docker/msd-dev python3 output/dns-stage3/verify_entryfix_product.py
docker/msd-dev python3 tests/msd-dns/anchor_qemu.py --build output-rauc-tls-product \
  --out output/dns-stage3/accept-entryfix-A-01 --slot A --fixture --checkpoint-reboot
docker/msd-dev python3 tests/msd-dns/anchor_qemu.py --build output-rauc-tls-product \
  --out output/dns-stage3/accept-entryfix-B-01 --slot B --fixture --checkpoint-reboot
```

検証器はverify_product_07.pyの別の写しに、
更新入口のoverlay hashとSD両rootfs内のfile hashの検査を追加した。
overlay、target、SquashFS、SDのA/B両rootfs内のmsd-rauc-updateは、
すべて次のSHA-256と一致した。

```text
378bf7c6f83fd36f8374bf35c5576399f79fc4556871c0941b338310036020ce
```

SDのA/B両rootfs全体もSquashFSと一致した。
source、適用後のBusyBox、DNSとtimeのbinaryも照合した。
詳細はoutput/entryfix-image.logとoutput/dns-stage3/entryfix-build-hashes.jsonへ保存した。
版の採取では開発用image内にrgがなかったため、kernelの版だけPythonで読み直した。
版の記録はoutput/entryfix-versions.logに残した。

### 初回の再受入れと停止

```text
DNS_CHECKPOINT_REBOOT slot=A status=0 seconds=116
DNS_QEMU slot=A fresh=1 status=0 seconds=959
DNS_QEMU slot=B fresh=1 status=124 seconds=2200
```

AはDNSSEC正負、NTS sys同期、RAM追跡、操作中checkpoint保存、
書込みの正の対照と続くidle増分0、probe-only、不正checkpoint保持を確認した。
PCAPは7831 packets、平文DNSは0。privacy監視も成功した。
同じdiskの再起動では、次の保存hashに対する照合のOK、
DNS_ANCHOR_SEED=checkpointとDNS_ANCHOR_REAL_REBOOT_ADOPTION=1を確認した。

```text
e3f952070b7874e84162afd541ca81c708b8e42b8a3035af53e718aaf4c75c7c
```

Bはfreshが2200秒でtimeoutし、終了124となった。
serial logでは起動25.357623秒からRCU stallが繰り返され、
swapper/0、rcub/0、kworkerの120秒超の待機も出た。
DNS検査の最初のmarkerであるDNS_RTC_ABSENT_WAIT=1はない。
failure_phaseのmeasurementはrunnerの初期値で、DNS検査到達の証拠ではない。
RCU stallの原因と、更新入口修正との関係は未確認である。
QMP終了はできず、SIGTERMで回収した。processはreaped=true。
秘密漏出検査は成功したが、BのDNSSEC・checkpoint・平文DNS件数は未確認。
指示どおりBの再起動と再試行には進まず、受入れ未完了として停止した。
この停止時点ではcommit・pushと、その後のCI監視は行っていない。

### 証拠と未確認の範囲

各試行のlog、process情報、PCAP、diskを元の出力先へ保存した。
入力・build情報・imageを含む45 fileを
output/dns-stage3/entryfix-failure-evidence.tar.gzへまとめ、
展開せずに全fileのhashを読み戻して照合した。archiveのSHA-256は次の値。

```text
4d3e631a1dd21d21fbd6f59ddf0c5cb7065bbab2bf12274b3521c8f954e8db7b
```

file別の一覧はoutput/dns-stage3/entryfix-failure-evidence.json。
実機・LCD・keyboard・I2C・firmware tryboot・物理電源断は未確認。

## B-01の切り分けとB-02の再受入れ

### 受入れ結果とは別記するB-01の失敗

B-01の失敗は消さず、成功した受入れA-01/B-02とは分けて残す。
原因の切り分けでは次を確認した。

- serialのstall直前の最後の行は
  `[    5.127957] bcm2835-power bcm2835-power: ASB register ID returned 0x00000000`。
  最初のstallは25.357623秒、次の行の`3-....`はCPU 3を示す。
  login promptもDNS検査開始markerもなく、RCU stall通知は70件。
- boot-test.pyはready・login・sudo確認後にinspectorを呼び、
  anchor_qemu.pyはその中で更新入口を呼ぶ。init scriptには更新入口の呼出しがない。
  変更箇所の実行が直接の原因という説明は、この呼出し順とlogに合わない。
  kernelのhashも以前の成功時と同じdcb28b4c794fb7a239153049935197a71360ae406bb1356db1b4c2bb2e4bf32c。
  ただし、これだけで起動停止の原因や間接的な関係を確定・除外はできない。
- Docker履歴ではbuild終了18:17:28、A終了18:35:38、
  B開始18:35:39・終了19:12:21（いずれも2026-12-13 UTC）。
  Bの時間帯に別containerの起動はなく、自分のbuild・A/Bも直列だった。
  native processの当時の一覧はなく、host上の全並行処理を否定する証拠ではない。
- 該当日のsarは12 CPUを報告した。B実行中の18:40〜19:10の10分間隔sampleで、
  load-1は1.01〜1.15、全CPUのidleは67.63〜80.94%だった。
  過負荷を示す記録はないが、stall直前の瞬間負荷は不明。
  sa13はheaderが前日だったため除外し、日付を確認したsa14を使った。
- accept-timecancel-B-01〜03の全文logにはRCU stall通知がない。
  QEMU 11.1.4のicount失敗logにも同通知はなく、
  LUKS2 format開始後のtimeoutだったため、今回と同一原因とは言えない。
  一方、旧network試行qemu-broken-b-04には337.692562秒・CPU 1の
  RCU stallが11件あった。data領域の読み取り検査中で、今回とは段階が異なる。
  この既存の失敗も原因未解明であり、同じ不具合とは断定しない。

### 静かなhostでのB-02

再buildせず、SD・SquashFS・kernelを前節の保存hashと照合して一致を確認した。
利用者指定の再試行は1回だけとし、出力先は新しいaccept-entryfix-B-02。
開始直前は利用可能CPU 6、affinity 0〜5、load 0.038/0.309/0.714、
他のQEMU・make・ninja・cc1は0だった。
過去のsarの12 CPUと現在利用可能な6 CPUは区別する。
10秒ごとの105 sampleでも、該当process名は試験自身のQEMUだけだった。
実行中のload-1は0.115〜2.967。瞬間的な並行処理の不在までは保証しない。

```sh
docker/msd-dev python3 tests/msd-dns/anchor_qemu.py --build output-rauc-tls-product \
  --out output/dns-stage3/accept-entryfix-B-02 --slot B --fixture --checkpoint-reboot
```

```text
DNS_CHECKPOINT_REBOOT slot=B status=0 seconds=114
DNS_QEMU slot=B fresh=1 status=0 seconds=929
```

freshと再起動は終了0、RCU stall通知0、privacy監視成功。
DNSSEC正負、NTS、RAM追跡、操作中保存、write増加の正の対照とidle増分0、
probe-only、不正checkpoint保持も成功した。PCAPは7796 packets、平文DNS 0。
同じdiskの再起動でroot.keyのhash照合がOKとなり、
DNS_ANCHOR_SEED=checkpointとDNS_ANCHOR_REAL_REBOOT_ADOPTION=1を確認した。
保存hashは3fa2eb370323030ccff50a2f6ab656a17a96a1d37f9080b61bcbb43d114d530f。
QMPで終了し、fallbackなし・reaped=true。再現しないことを原因解明とは扱わない。
今回の再受入れは前節のA-01と今回のB-02、およびそれぞれの再起動で成立した。
性能比較・実機の確認には使わない。

### 追加の証拠

host履歴はoutput/entryfix-b02-host-history-correct.log、
output/entryfix-b02-docker-history.log、実行中監視はoutput/entryfix-b02-host-live.jsonl。
集計はoutput/dns-stage3/entryfix-b02-final-evidence.json。
入力・比較log・B-02のdisk等41 fileを次のarchiveへ保存し、全hashを読み戻して照合した。

```text
output/dns-stage3/entryfix-b02-final-evidence.tar.gz
SHA256=701783b262c24a516ecbe553c1d6e578147a1c388b99224208e23b8e6af5262b
```
