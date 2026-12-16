# 有線とWi-Fiの併用方式のQEMU事前検証

- 状態: QEMUで切替を観測。DNSとNTSは受入れ未達
- 日付: 2026-12-15
- 関連: [省電力の調査](../research/component-options/power-management.md)

## 目的と事前の判定条件

製品sourceを変更せず、試験用の写しだけで有線ready時のWi-Fi停止を外す。
無変更の対照と候補を同じimage、kernel、AP、QEMUで比較する。
WPA2とSAEのそれぞれで有線100、Wi-Fi 600のdefault routeが残ること、
実際の新規TCP通信が有線を通り、有線断後はWi-Fiを通ることを判定する。
既存TCPの継続は要求しない。PSとroaming、BT、画面の設定は変えない。

切替は各認証方式で5回採取し、最小・中央値・最大を示す。
各操作後90秒を新規通信の成功期限とし、期限超過も失敗として残す。
gatewayだけの障害は現状の観察とし、自動切替を成功条件にはしない。
firewallの検査と故障時の停止、manual disconnect/forgetの抑止を維持する。
通常boot、idle、同時接続、切断復帰の永続block writeは0 sectorsを条件とする。
明示的な保存は別のprogress区間として区別する。
構築可否と故障検査は各1回とし、性能比較には使わない。

## 条件

基準は`origin/main`の`27f21a4f7195d0edf8f01a3abd6ec0dcfbc6f1b7`。
試験は`tests/msd-network/dual_qemu.py`、`dual-guest.sh`、`dual-fixture.c`で行う。
製品のbuild treeには書き込まず、各runのsource写しとRAMのbind mountを使う。
対照は製品binaryのまま、候補は有線停止policyだけを外した写しを使う。
既存の2.12.2受入れ用imageとreusableな試験accountのseedを両側で共用する。
したがって、基準commitのwpa_supplicant 2.12そのものの受入れではない。
buildのpatch適用一覧を各runで照合する。失敗したrunのlogは消さない。
入力hash、source写し、生成patch、QEMUのserial/QMP/pcapはrunごとに保全する。
書込み計は既存hwsim基盤の既知の4096-byte書込みで校正する。

### 使用した版と入力

wpa_supplicantは**2.12.2**。更新commitは
`27d6919a22d41d9be96d251caa0da569c764ad7e`である。
追加依頼の時点でimageを作成済みだったため、再buildせず、
branchへの追加mergeも行っていない。Buildrootの版変更ではない。
試験の基準commitと、imageに適用済みのwpa更新commitを区別する。

| 条件 | 値 |
|---|---|
| host | Ubuntu 26.04.1 LTS、開発用Docker環境 |
| QEMU | 11.1.3、TCG、raspi3ap、512M、icount=off |
| QEMU binary SHA-256 | `d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36` |
| Buildroot / GCC / kernel | 2026.11 / aarch64-linux-gcc.br_real 15.3.0 / 6.18.64 |
| 製品のO= | `output-kernel-hardening-product`。既存のwarm buildを共用。dirclean、reconfigure、ccacheの性能比較はしない |
| fixture | `output/wpa-2.12.2-hwsim/fixture.img`。同じ場所のreusable account入り`disk.img`をrunごとに複製 |
| Image SHA-256 | `be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19` |
| rootfs.squashfs SHA-256 | `e920e3b84bb1cf4ff106936837ac9cd4f738f242594dfb7dba6419978d6449cb` |
| wpa_supplicant ELF SHA-256 | `5f7c8516116877f40e75fa4454c1699d7c54649c9a659cac82be428502a3fafa` |

各runの入力、source、fixture、binary、log、pcapのhashは同名JSONに置く。
主な結果は[CSV](2026-12-15-dual-network-qemu.csv)と
[入力・証拠JSON](2026-12-15-dual-network-qemu.json)、初期試行は
[失敗・置換CSV](2026-12-15-dual-network-qemu-failures.csv)と
[JSON](2026-12-15-dual-network-qemu-failures.json)に分けた。
[300秒上限のCSV](2026-12-15-dual-network-qemu-deadline.csv)と
[JSON](2026-12-15-dual-network-qemu-deadline.json)は別に置く。
[失敗の説明](2026-12-15-dual-network-qemu-failures.md)も参照する。
`run_status=0`は治具が最後まで実行できたという意味であり、
DNSやNTSまで合格したという意味ではない。

### 変更した写しの範囲

monitorは、初回のWi-Fi起動条件と、有線readyの変化時にWi-Fiを停止・再起動する
blockを変更する。有線状態の採取、firewall検査、event監視、故障時cleanupは残す。
Wi-Fi managerは`sync_policy()`の停止条件とresume条件の2行だけを変える。
設定、PS、roaming、retryの処理、generation、3回と300秒の上限は変えない。
各runの`candidate.patch`で検査できる。製品sourceとbuild出力のbinaryは変更しない。

有線はQEMUのUSB NICとSlirp、Wi-FiはhwsimのSTA/APである。
APを別net namespaceへ移し、別のSlirp uplinkを介してNATする。
TCPのIPv4宛先はDocker内のprivate echo server、IPv6宛先は
`2001:db8:88::2`である。応答の`path`とguestの`getsockname()`、
`getifaddrs()`の結果を組み合わせ、送信interfaceとsourceを採取する。
IPv6有線のpeer `::1`はSlirpがhostへ接続した先で、guestのsourceではない。
これは公開Internet上のend-to-end IPv6の成功ではない。

## 同時接続と実通信

対照`dual-control-wpa2-04`は439秒、候補`dual-candidate-wpa2-04`は888秒、
`dual-candidate-sae-02`は854秒で治具の終了状態0だった。
対照SAEは実施していない。候補の両認証方式で同時接続を確認した。

| 項目 | 観測 |
|---|---|
| 有線IPv4 | `usb0 10.0.2.15/24`、default `10.0.2.2`、metric 100 |
| Wi-Fi IPv4 | `wlan0 10.77.0.2/24`、default `10.77.0.1`、metric 600 |
| IPv6 prefix | 有線`2001:db8:88::/64`、Wi-Fi `2001:db8:77::/64`。stable/temporary/link-local addressをCSVへ保存 |
| IPv6 default | 有線`fe80::2` metric 100、Wi-Fi `fe80::ff:fe00:100` metric 600 |
| Wi-Fi RA治具 | lifetime 300、prefix valid 600 / preferred 300、MTU 1400、RDNSS `2001:db8:77::53`、search `poison.invalid` |
| RAの証拠 | 有線はpcapから解析。Wi-Fiの無線RAはAPの送信logとdhcpcd/addressの観測で、uplinkのEthernet pcapによる無線受信の証明ではない |

SAE候補の有線IPv6 sourceには
`2001:db8:88:0:f434:392a:157e:3836`等のtemporary addressが使われた。
sourceの具体値はrunで変わる。有線を落とすと、IPv4は`10.77.0.2`、
IPv6はprefix `2001:db8:77::/64`のaddressを使い、`interface=wlan0 path=wifi`となった。
復帰後は`interface=usb0 path=wired`へ戻った。
初回だけ有線のprefix routeを外し、default経由のIPv6 TCP成功も確認した。
`ip route get`だけで判定していない。既存connectionの継続は試験対象外である。

### carrier相当のdown/up

実物のPHY carrier断ではなく、guestの`ip link set usb0 down/up`である。
時間はguestのmonotonic uptimeで、操作直後から新規IPv4/IPv6 TCPが両方成功するまで。
試験processやTCGの負荷を含み、実機の時間予算ではない。

| 条件 | 方向 | n | 最小 / 中央値 / 最大（ms） |
|---|---|---:|---|
| 対照WPA2 | Wi-Fiへ | 5 | 14610 / 16700 / 17790 |
| 対照WPA2 | 有線へ | 5 | 9010 / 9350 / 11150 |
| 候補WPA2 | Wi-Fiへ | 5 | 590 / 650 / 700 |
| 候補WPA2 | 有線へ | 5 | 8130 / 9680 / 11240 |
| 候補SAE | Wi-Fiへ | 5 | 390 / 670 / 770 |
| 候補SAE | 有線へ | 5 | 7760 / 9650 / 11470 |

### address、DHCP、USB、gateway

有線IPv4のaddressを削除したときは、IPv4だけWi-Fiへ移り、
IPv6は有線のまま通信した。linkを再設定すると有線IPv4が復帰した。
USBは`authorized=0/1`でNICの消失と復帰、新規通信を確認した。
追加の`timing` scenarioで操作開始からの時間を採る。

`dual-timing-wpa2-02`は288秒、終了0だった。構築可否の追加確認各1回であり、
5回反復のcarrier試験と性能比較しない。WPA2のUSB除去は1070 ms、復帰9090 ms、
IPv4 address削除は780 ms、復帰11920 msだった。削除時のIPv6は有線を維持した。
初回の時間計測2試行のsetup失敗も別CSVに残した。
`dual-timing-sae-02`も288秒、終了0。SAEのUSB除去は1250 ms、復帰8670 ms、
IPv4 address削除は600 ms、復帰8890 msだった。いずれも各1回である。

DHCPはWi-Fi側のleaseを20秒に縮め、serverを停止して35秒後に確認した。
有線の通信は残った。Slirp有線のDHCP lease失効によるfailoverは未測定である。
この観測を、有線DHCP障害の全条件に広げない。

gateway相当の障害はQMP `filter-buffer`で有線backendの送受信を保留した。
link/address/default routeは残ったまま、WPA2/SAEとも新規IPv4/IPv6 TCPが失敗した。
35秒後の再確認でもWi-Fiへ逃げず、metric 100の有線経路を選び続けた。
filterを削除すると、3秒待った後の有線TCPは両familyで成功した。
**metricだけではgateway到達不能を検出しない。** 自動切替を求めるなら、
検出対象、回数、復帰条件、誤検出と攻撃への対処を別に設計する必要がある。

## DNSと時刻

この節は初回測定の結果である。[追加切り分け](2026-12-15-dual-network-services.md)では、
Wi-Fi側のIPv4 DoT到達、cold restartとIPv4限定設定、試験CAとlocal NTS serverを比較した。
初回のtimeoutと未同期は以下のとおり残し、追加試験と混ぜて合格にはしない。

両候補で、両側接続時の`example.org`はDNS query終了0、
Wi-Fiだけの`www.kernel.org`はtimeoutで終了1、
有線復帰後の`www.debian.org`は終了0だった。
有線の成功時には`rcode=0 ad=1`を観測した。
UnboundはDoTを使う製品設定のままだが、Wi-Fiだけでの継続は不合格である。

`/run/resolv.conf`は切断前後とも`127.0.0.1`と`::1`を維持した。
`resolv.c`は`init`だけがこの固定内容を書き、引数なしのhookは何もしない。
interfaceごとの上流DNSを共有fileから削除する実装ではない。
RAのpoison DNS/searchがhost resolverへ入ることもなかった。
ただし、固定fileが維持されたことは外部DoT到達性の証明ではない。
Wi-Fi時のtimeoutをhookの競合と断定していない。

NTSは両候補とも開始時から`leap=3 stratum=16 peer=0`、
`nts_ke_probes_good=0`のままだった。切断後も正常に継続するとは確認できない。
host診断ではIPv4の`time.cloudflare.com:4460`へTCP接続できた一方、
IPv6の`2606:4700:f1::1:4460`は`errno=101 Network is unreachable`だった。
これはゲストのNTS失敗をIPv6だけが原因と確定する証拠ではない。
Internetへ到達できるIPv6と、十分な基準同期時間を持つ環境で再試験が必要である。
認証なしの時刻や平文DNSへのfallbackを追加していない。
host診断logのSHA-256は
`98ff919918ffd05b870f96eeeb898e914b539d899a8ff88e5cb96e33b535db6b`。

## 既存制御、書き込み、PS

- firewall規則のflushとmonitorのSIGKILL後、wpa_supplicant/dhcpcdの停止を確認した。
  両認証方式の追加timing試行では新規IPv4/IPv6 TCPの拒否とaddress/routeの消去も確認した。
- disconnect/forget後、有線USBの抜き差しでも同じboot内で再接続しなかった。
  明示的なconnectは許される。保存後のservice再起動をboot復元と取り違えない。
- 保存diskを新しいbootで起動した`dual-restore-wpa2-01`と`dual-restore-sae-01`は、
  それぞれ177秒、180秒で終了0。通常のloaderでReady、新規IPv4/IPv6 TCP、
  disconnect後のservice再起動でもOfflineを確認した。通常動作のwrite deltaは0だった。
- 誤passwordは3試行で拒否された。admin commandの所要時間はWPA2で34.454秒、
  SAEで18.850秒だった。300秒の復元deadlineは、別bootでcontrol socketを隠す
  fault injectionで検査した。WPA2は301110 ms、SAEは301290 msで制御失敗を観測した。
  これはsocketを隠した直後からの値で、設定の読込みと1秒の確認間隔を含む。
  socketを戻して5秒待っても自動再接続せず、write deltaは0だった。
  `dual-deadline-wpa2-01`は388秒、`dual-deadline-sae-01`は390秒で治具の終了状態0。
  hostの既存88試験にも短縮時計によるdeadline検査がある。
- guestの親block counterはboot時0、既知の4096-byte書き込みによる校正後736 sectors。
  idleの増分0、通常操作の各snapshotもdelta 0だった。
  明示保存のprogress窓だけは両候補で880 sectors増え、その後のbaselineからは増分0。
  bootの0は再利用accountによる通常bootで、初回account作成の書き込みを含まない。
- `iw`は収録していないため、試験専用nl80211 `GET_POWER_SAVE` helperで読んだ。
  対照・候補とも`DUAL_PS state=0`、つまりhwsimの読戻しは無効だった。
  kernelの`CFG80211_DEFAULT_PS=y`を、稼働中のPS有効の証拠とはしない。
  PS/roamingの設定を変えておらず、roaming動作や実機FullMACのPSは未検証である。

## 設計への反映と限界

新規の非bind TCPは両familyで使用可能な側へ移った。
この治具の成功だけを理由にsource policy routingを追加する必要は見つからなかった。
ただし、別の実上流prefixと戻り経路、source固定のsocket、IPv6 Internetは未検証である。
一般にsource policy routingが不要と確定した結果ではない。

次の実装判断では、gateway到達性のpolicyとDNS/DoTのWi-Fi単独失敗を先に分けて扱う。
NTSは基準から未同期なので継続性の結論を保留する。
切替成功をもって製品への併用実装の受入れ合格とはしない。
QEMU/hwsimは実機RF、brcmfmac、USB物理link、SD/FTL、Bluetooth、画面、
消費電力の証拠ではない。これらの製品設定やbuild optionは変更していない。

## 再現

既存の製品buildとhwsim fixtureを用意し、未使用の出力名で実行する。
元imageの構築手順は[wpa更新時の固定記録](https://github.com/uist1idrju3i/MSD-Linux/blob/27d6919a22d41d9be96d251caa0da569c764ad7e/docs/experiments/2026-12-15-wpa-supplicant-2.12.2.md)を参照する。
fixtureの構築は`tests/msd-network/hwsim_qemu.py`、account seedは
`persist_qemu.py`の方式を使う。保存復元にはBuildroot hostのfakerootを使う。

```sh
docker/msd-dev python3 tests/msd-network/dual_qemu.py \
  --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim \
  --seed output/wpa-2.12.2-hwsim/disk.img --mode candidate --auth wpa2 \
  --out output/dual-new-wpa2
```

`--auth sae`でSAE、`--mode control`で対照、`--scenario timing`で追加時間計測となる。
controlは5回のlink切替までであり、候補だけが故障・保存・lease試験を行う。
復元試験は、成功した候補runの保存済み`disk.img`をseedにして行う。

```sh
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot \
  python3 tests/msd-network/dual_restore_qemu.py \
  --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim \
  --seed output/dual-new-wpa2/disk.img --auth wpa2 --out output/dual-new-restore
python3 tests/msd-network/dual_report.py --out output/dual-new.csv output/dual-new-wpa2
docker/msd-dev python3 tests/msd-network/dual_test.py
```

復元runnerの`--scenario deadline`は、試験用rootfsの起動scriptに故障注入を追加する。
monitorの起動後、loaderの呼出し前にwpa_supplicantのcontrol socketを別名へ移す。
`select_interface()`が選べない状態で300秒の上限を待ち、失敗後にsocketを戻しても
自動再接続しないことを調べる。時計や製品C sourceのdeadline値は変更しない。

元runは`output/<run ID>/`にあり、serial/QMP、source写し、candidate patch、
guest log、pcap、入力hashを保全した。巨大image/logはcommitしない。
hostのnetwork試験は`docker/msd-dev python3 tests/msd-network/run.py`で実行した。
