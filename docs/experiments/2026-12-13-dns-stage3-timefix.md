# 時刻取消通知の修正後のDNS段階3受入れ

- 状態: 完了。fresh A/B各3回と同一diskの再起動採用が成功。実機は未確認。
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
