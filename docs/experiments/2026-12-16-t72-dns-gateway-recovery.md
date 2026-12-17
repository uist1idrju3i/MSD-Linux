# task 72: gateway回復後のDNS再開の調査

- 状態: 1 bootで再現と自動復帰を確認。設計の判断待ち。製品は変更しない。
- 基準: PR #386の`ad13485af806d9c44a5cca6352d6bd9f151326a1`。
- 関連: [R47](2026-12-16-r47-unbound-ipv6-timeout.md)、
  [DNS設計](../design/network.md)。

この文書は調査時点の記録である。その後、利用者が通知と短周期の併用を選び、
[DNS_OFF再検査の実装と受入れ](2026-12-16-t72-dns-off-recheck.md)へ進んだ。

## 目的と事前の基準

R47 full dualでgateway障害の後にlistenerが停止した理由と復帰の条件を調べる。
既存の生log、pcap、controller、段2・3の記録を照合する。
永久に復帰しないという仮説に対し、processを再起動せず、正常なWi-Fiで180秒待つ対照を取る。
DNS_OFFで30秒以上ごとの検査に成功して復帰すれば、永久停止とは扱わない。
暗号化・認証を弱めずに待ち時間を減らす案にも設計上の選択があれば、製品は変更しない。

## 条件と手順

WPA2の機能再現を1 bootだけ行う。性能の比較ではないため5回には増やさない。
製品rootfs、msd-dns、Unbound、CA、DNSSEC設定はR47の最終受入れと同じものを使う。
製品imageと試験器のhashは各runのmetadataに残す。buildはwarmで再buildしない。
有線とhwsimの併用、公開IPv4 DoT、外部IPv6は不通という既存の条件を維持する。
QMPの有線bufferを有効にし、既存のgateway-offの手順で障害を保持する。
buffer解除、DNS照会、有線復帰確認、USB切断、Wi-FiのDNS照会、
自動復帰待ち、AD付き正常応答の順に確認する。状態の記録はRAM上で1秒sleepを挟む。
実際の間隔は処理時間を含め1.78/2.10/2.80秒（最小/中央値/最大）だった。
無操作の開始時、停止時、復帰時のblock counterを比較する。

```sh
docker/msd-dev python3 tests/msd-network/dual_qemu.py \
  --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim \
  --seed output/wpa-2.12.2-hwsim/disk.img --mode product --auth wpa2 \
  --scenario dns-gateway --out output/t72-dns-gateway-01
```

## 製品の設計とsource

[policy.h](../../package/msd-dns/policy.h)の32〜44行で、activeが次へ移る条件は次の三つ。
到達不能を10秒以上観測した場合、証明書異常、そのprofileで連続REFUSED 2回の場合である。
CERTIFICATEは同じprofileのHEALTHYより優先する。HEALTHYが一つでもあれば、
残りのaddressのUNREACHABLEだけでは移らない。

最後のCloudflareから次へ進むと`DNS_OFF=3`となる。
[launch.c](../../package/msd-dns/launch.c)の444〜451行は旧Unboundを停止・回収し、
OFFの場合は新processを起動せず、statusに`profile=unavailable available=0`を公開する。
これは暗号化・認証を外したDNSへ逃がさず、使えるproviderがないことを示す設計である。
[DNS設計](../design/network.md)の「段2の切替条件」と、
[段2の記録](2026-12-09-dns-stage2.md)の全停止・再開条件に一致する。

OFFからは永久停止しない。`launch.c`の432〜440行で、30秒以上の間隔で全profileを順に再検査する。
その一巡でHEALTHYがあった最上位のprofileを選び、新規Unboundを起動する。
復帰後の通常probeがHEALTHYなら`available=1`となる。
全profileを順番に検査する時間も加わるため、回線が戻ってから30秒以内という上限ではない。
一方、稼働中の下位providerから上位へ戻る条件は30秒以上ごとの連続3回成功である。
OFFからの再開は1回の成功でよく、両者を混同しない。

controllerはinterface変更を購読せず、時刻gate後はこの周期処理だけで再検査する。
[resolver hook](../../package/msd-network/resolv.c)は通常のdhcpcd呼出しでは何もしない。
initだけがRAMのnameserverを127.0.0.1と::1へ設定する。DNS controllerを再起動・通知する処理はない。
USB切断の試験もsysfsのauthorized操作だけで、DNS再起動は加えていない。

[段3の設計](../design/network.md)では、provider切替による再起動でもRAMのanchor stateを保持する。
通常稼働ではcheckpointを永続化しない。listener停止はtrust anchor消失やcheckpoint書込みのためではない。

## 既存のR47 full dual

参照は`output/r47-dual-product-02/guest.log`。行番号はLF区切りの生logに対するもの。

| 行 | 観測 |
|---|---|
| 836、889 | gateway-off/later、uptime 327.36/374.23秒 |
| 942 | gateway-on、390.90秒 |
| 1038〜1042 | Wi-Fi DNS照会開始399.01秒、`DUAL_DNS phase=wifi status=1` |
| 1065〜1066 | `profile=unavailable`、`available=0` |
| 1195〜1199 | 有線復帰後の421.61秒、DNS成功 |
| 1222〜1223 | Cloudflare、available=1 |

末尾のlauncher全logにはPID 1135がwall clock 1797400237で停止し、
PID 1992が1797400309で開始した記録がある。停止から再開まで72秒だった。
gateway-onのsnapshotからWi-Fi照会開始までは8.11秒しかない。
ただし、当時のlogはprobeの個別結果や分類を保存していない。
最初のCloudflare停止がUNREACHABLE、CERTIFICATE、REFUSEDのどれによるかは、
statusと停止logだけからは一意に断定できない。
以後の別の障害注入中の停止も、一律にこのgateway障害へ帰属させない。

旧wired pcapも読んだ。Cloudflareへの新規flowは05:53:28.604の後、
05:54:29.429まで記録されず、解除時に複数のSYNとRSTが集中する。
bufferは破棄ではなく遅延であり、captureもfilter順序の影響を受ける。
記録時刻をそのままguest内のprobe発行時刻とは扱わない。
pcapだけで暗号化されたprobeのrcode・証明書検証結果やprocess所属は判定しない。

## 最小scenarioの結果

製品imageのSHA-256はR47最終受入れと同じ
`e216d95ec505eafeea0710bfd21648c754cad6e73a36d8fbad47ad73fbed4562`。
Kernelは6.18.64、cross GCCは15.3.0、QEMUは11.1.3。
QEMU binaryのSHA-256は
`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。
入力・試験器・旧logを含むhashは[入力JSON](2026-12-16-t72-dns-gateway-recovery-inputs-02.json)に残す。
製品binary、CA、TLS、DNSSEC、R47の設定4項目は変更していない。
新しい試験器は状態の採取と障害操作だけを行い、controllerへ結果を注入しない。

```text
DUAL_QEMU status=0 seconds=364
```

生の値は[CSV 02](2026-12-16-t72-dns-gateway-recovery-02.csv)に全76行を残す。
4 queryの失敗2件も削らない。参照は`output/t72-dns-gateway-01/guest.log`。

| 行 | uptime秒 | 状態・照会 |
|---|---:|---|
| 318〜320 | 245.14 | PID 1258、UDP 53は2 socket。両接続のDNSは1470ms、AD=1で成功 |
| 324 | 250.19 | gateway-off snapshot |
| 575〜576 | 261.67→264.16 | PID 1258・2 socketから、OFF・PID 0・0 socketへ移行 |
| 428〜430 | 308.46 | buffer解除後もOFF。DNSは540msで失敗 |
| 434 | 315.90 | gateway-on snapshot、新規TCP成功 |
| 523 | USB切断後 | `interface=wlan0 source=10.77.0.2 path=wifi`で実TCP成功 |
| 531〜533 | 327.16 | Wi-FiのDNSは260msで失敗。OFF・PID 0・UDP 53は0 |
| 610〜612 | 336.83→340.82 | 停止状態からPID 1865・2 socketとなりavailable=1へ |
| 541 | 340.48 | readyの個別snapshotでもavailable=1 |
| 546〜548 | 342.97 | Wi-Fiのまま再照会し6050ms、AD=1で成功 |

gateway-on後とUSB切断後のどちらでも、TCPが通ることとlocal DNS listenerの再開は別だった。
USBを再接続せず、S48を再起動せずに自動復帰した。
これは「Wi-Fiでは復帰できない」「controllerが永久停止した」という仮説への反証になる。
最初の回線復帰後snapshot 308.46秒からavailable=1のsnapshot 340.48秒まで32.02秒。
Wi-Fiでの失敗snapshotからは13.32秒だった。snapshot間の差であり、
QMP操作そのものからの厳密な復旧時間でも、一般的な最大時間でもない。
最終queryは新しいprocessでcacheがない条件を含むため、従来のquery速度と直接比較しない。

gateway-offではmetric 100の有線を選んだまま、QMPでその両方向の通信を遅延させた。
新しい接続を毎回作るcontrollerのprobeも同じdefault routeを使い、Wi-Fiへ自動で逃がさない。
到達不能の継続によるOFF遷移、その後の周期probeによる自動再開とsourceの経路が一致する。
ただし個々のchildの結果を出すための製品改造はしていない。
この機能再現を、旧runの各probeの分類を直接記録した証拠には置き換えない。

全72個の状態観測でmmcblk0の書込み済みsector数は1344のまま、増分は0だった。
観測は214.01〜351.86秒の区間である。bootからのwrite-zeroやSD/FTLは確認していない。
DNSSEC・DoT・CAとhostnameの検証は変更していないが、
今回は誤CA等の全security対照を再実行したという意味ではない。

## 判定と選択肢

全provider失敗時のlistener停止と周期再開は、段2で明記した意図された動作である。
回線が戻った直後の照会が失敗することも、その再検査待ちで説明できる。
今回の範囲では、条件分岐の小さな誤りとして直す根拠は見つからなかった。
利用者が許容する再開時間を決めずに、周期や停止の意味は変更しない。

| 案 | 利点 | 欠点・判断が必要な点 |
|---|---|---|
| 現行30秒以上の周期を維持 | 既存の認証・再開契約を維持し、offline時の通信と消費電力を抑える | 回線復帰直後のDNS失敗は残る。直後の失敗と期限内の自動復帰を別に測る必要がある |
| OFF時だけ再検査の周期を短縮 | listener停止の意味、認証、provider順位を変えずに待ちを減らせる | 全3 profileのprobe回数・通信・CPUが増える。周期と許容復帰時間を決める必要がある |
| link/address/route変更で再検査 | USB切断等では30秒周期を待たずに済む。新たなgateway疎通監視は不要 | 通知経路と連続変化の抑制が必要。linkもrouteも変わらないgatewayだけの回復は検知できない |
| OFFでもlistenerを維持 | 即座のconnection refusedを避け、localの応答方式を揃えられる | 上流への送信、証明書異常、cache、SERVFAIL、provider切替の意味を再設計する必要がある。単純な停止削除は採らない |

推奨はまず再開の許容時間を決めること。USB等の変更で速く再開する要求なら、
認証probeを前倒しする案を検討できる。gatewayだけの無通知回復も速める要求なら、
OFF時のprobe周期も別に決める必要がある。
どちらも認証の成功を省略せず、上位復帰の連続3回とOFF再開の1回は区別する。
gateway疎通を新たに定期監視する案は、既存の利用者決定に反するので加えない。

## 計測器、失敗、保存

初めの正常照会と障害中のPID・socket消失、その後のAD付き正常照会を対照にした。
hostは27 testでOK、試験用shellはshellcheck終了0。
最初のCSVではCR/CR/LFのlogをPythonが改行変換し、行番号が生logのLF番号とずれた。
[初回CSV](2026-12-16-t72-dns-gateway-recovery.csv)と
[初回入力JSON](2026-12-16-t72-dns-gateway-recovery-inputs.json)を残し、
別出力02で訂正した。観測値は全て不変で、76行のrawと生logの該当行を全件照合した。
改行の回帰試験も加えた。QEMUの追加試行や、失敗queryの除外はしていない。

小さいlog・pcap・試験器・CSVをarchiveへ保存し、展開内容のhashを再照合した。
最終archiveのpath・hashは入力JSONに記録する。image・diskは含めず元の出力を保全する。
製品修正、pending-work.csvの変更、commit・push、PR作成は行わず、判断を待つ。
QEMUの結果を実機RF、Internet全体、SD/FTLの証拠にはしない。画面も視覚未確認である。
