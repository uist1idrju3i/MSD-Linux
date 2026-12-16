# 併用方式のDNS・NTS切り分け

[併用方式の元の記録](2026-12-15-dual-network-qemu.md)の追加調査。
基準commitは`17f761c293c6f4f3e8a6776f320a2b58c9e9ca89`。
製品sourceを変更せず、元のmonitorとWi-Fi managerの試験専用写しを使う。

## 計画と条件

DNSは、Wi-FiのNATと経路の欠落、公開DoTへの到達失敗、resolver hookの変更、
Unboundの古いTCP socket、公開IPv6の不通を候補にする。
新規TLS接続とUnbound自身の接続を分けて採取する。
切断直後、別の未cache名、再起動後、IPv4のみの試験設定を比較する。
DNS queryは45秒を上限とし、`rcode=0`を成功とする。
再起動後は`available=1`を待つ。profile切替中に送ったUDP queryの消失を、
古いTCP socketだけの問題と判断しない。

NTSは元の公開serverへの失敗と、fixtureにNTS-KE serverがないことを分ける。
既存のhost用NTPsec 1.2.6を使い、外へ公開しないDockerの内部networkに
四つのserverを置く。試験CAと、4個の名前を含むserver証明書をその都度作る。
製品の`tos minsane 3`、TLS 1.3、認証付きNTP、firewallを維持する。
試験guestのRAM上でCAとserver名だけを差し替える。
`leap<3`、`0<stratum<16`、非zeroのpeer、NTS-KE成功、
認証済みNTP受信数の増加を確認する。
切断後は130秒以上待ち、新しい認証済み受信を調べる。
同一host clockを四つに複製する試験であり、独立した時刻源の試験ではない。

各条件は原因を切り分ける機能試験として1回ずつ行う。
性能差や統計的な同等性を判断しない。
warmなBuildroot出力と、元と同じkernel・rootfs・wpa_supplicant 2.12.2を使う。
製品imageの再buildや設定のcommitは行わない。
初回に作った失敗runを残し、修正後は新しい出力先を使う。

## 入力と再現

OS、QEMU 11.1.3、Buildroot 2026.11、GCC 15.3.0、kernel 6.18.64、
imageのhashは[元の条件](2026-12-15-dual-network-qemu.md#条件)と同じ。
wpa_supplicant 2.12.2の更新commitは
`27d6919a22d41d9be96d251caa0da569c764ad7e`。
CPU負荷が異なるrunも含むため、経過時間を性能比較には使わない。

DNSの再現コマンドは次のとおり。出力先は存在しない名前にする。
通常の製品設定、cold restart、IPv4限定の診断設定を順に比較する。
診断設定もguestのRAMへのbind mountだけで、製品fileは変更しない。

```sh
docker/msd-dev python3 tests/msd-network/dual_qemu.py \
  --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim \
  --seed output/wpa-2.12.2-hwsim/disk.img --mode candidate --auth wpa2 \
  --scenario services --out output/dual-services-wpa2-new
```

NTSのhost側serverは、既存のNTPsec 1.2.6のnative buildを使う。
sourceは`output/nts-work/ntpsec-NTPsec_1_2_6`、
生成物は`output/nts-work/host-tools/sbin/ntpd`。
今回は既存のnative生成物を再利用した。保存済みの`host-build-final/config.log`は
`./waf configure --out=/work/output/nts-work/host-build-final
--prefix=/work/output/nts-work/host-tools --libdir=/work/output/nts-work/host-tools/lib/ntp
--enable-seccomp --enable-early-droproot --enable-pylib=ffi --disable-doc
--disable-manpage --disable-mdns-registration --notests`を記録している。
再生成するなら同じ設定でconfigure、build、installを行い、
使ったELFのhashも比較する。製品packageの追加や更新ではない。
serverはhost時計をstepしないよう、`CAP_SYS_TIME`を含め全capabilityを落とす。
`tos orphan 5 orphanwait 1`で仮のstratum 5を返す。
測るのは認証と経路、clientの状態であり、UTC精度ではない。
UDPの48-byte応答で`leap=0 stratum=5`も確認した。

```sh
python3 tests/msd-network/dual_nts_qemu.py \
  --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim \
  --seed output/wpa-2.12.2-hwsim/disk.img \
  --ntpd output/nts-work/host-tools/sbin/ntpd --auth wpa2 \
  --subnet 172.30.77.0/24 --out output/dual-nts-local-wpa2-new
```

SAEでは`--auth sae --subnet 172.30.78.0/24`と別の出力先を使う。
四つのserver addressはsubnetの11〜14、QEMUを動かすcontainerは15。
guestからはQEMU user networkとAP namespaceのNATを経由する。
Docker内部networkにhost portは公開しない。
NTS対照ではQEMUの両uplinkを`ipv6=off`にし、server名をIPv4へ固定する。
この対照を公開IPv6でのNTS継続の証拠にはしない。
各runでCAと2日間有効なserver証明書を生成し、guestのCA束へ追記する。
秘密鍵とcookieは出力先だけに置き、commitしない。
終了時にはそのrunのserver containerと内部networkを片付ける。
試験CAを指定したOpenSSLのhostname/chain検査は成功した。
同じ証明書を製品buildの公開CA束で検査すると、
`unable to get local issuer certificate`、終了2となった。
これはCA検査器の対照であり、guestのNTPsecで不正CAを試した結果ではない。

## DNSの調査で確認した実行経路

| 候補 | codeと観測 | 判断の範囲 |
|---|---|---|
| Wi-FiのNAT・上流経路 | `dual-fixture.c`がAPの`uplink0`を`10.78.0.15/24`、defaultを`10.78.0.2`にする。IPv4/IPv6 forwardingとmasqueradeを設定。pcapにAP uplinkからCloudflareへの双方向TCP/853を観測 | IPv4 DoT全体の恒久的な不通ではない |
| DoTのTLS | guestとAP namespaceからCloudflareへ新規TLS 1.3接続とhostname検証が成功 | launcherのprobeとUnboundの要求を同一視しない |
| Unboundのbind | 製品`unbound.conf`に`outgoing-interface`なし。loopbackの`interface`は受信側。`launch.c:reachable()`もsocket作成後に`bind()`せず`connect()`する | wiredへの明示的な固定はない |
| firewall | guestのoutputはaccept、input/forwardはdrop。切断後も`msd-firewall check`成功。AP側は別network namespaceのNAT | 製品の出力dropで説明できない |
| resolver hook | dhcpcd.confの`script`から`msd-network-resolv`を呼ぶ。`resolv.c`の引数なしのhookは書かず、`init`だけが固定のloopback指定をatomic renameする。切断前後の内容も同じ | 正常な側の上流DNSを消す実装ではない |
| 古いsocket | `/proc/net/tcp{,6}`をUnbound PIDのfd inodeと照合。TIME_WAITだけでは所有socketと数えない。fresh restart後の失敗も採取 | 保持だけで全timeoutを説明することはできない |

公開IPv6の上流は利用できない。APの`fec0:78::/64`とguestの
`2001:db8:77::/64`はfixture用であり、Internetのreturn routeではない。
IPv4と同じ成功条件を、外部IPv6へ無条件に適用してはいけない。

製品のDNS launcherはprofileをprobeし、切替時にUnboundをstop/startする。
元runの`available=0`、`service stopped`、次profileの`available=1`、
`start of service`と、query timeoutが同じ区間に現れる。
ただし、この並びだけでは個々のUDP queryがstop/startで失われたと確定しない。
切断後の全queryが失敗したわけでもなく、同じWi-Fi単独の後続queryは成功した。
切替窓、IPv6到達性、cold cacheを切り分けるため、別名と再起動を比較した。

`launch.c:probe_profile()`は四つのaddressの結果を集約する一方、
`format_profile()`は到達できなかったaddressも含めて四つともUnboundへ渡す。
そのため、profileの`available=1`は全endpointの到達性でも、
local Unboundを通したDNSSEC検証付きqueryの成功でもない。
これをready判定としてどこまで使うかは、製品側の設計課題である。

## DNSの再測定と判断

各runはWPA2。単位はguest uptimeで測ったms。
同じrun内で、cold restartの次に`do-ip6: no`だけを変えて再起動した。
DNSSEC、DoT、hostname/CA検証、forward先のIPv4 addressは維持した。

| run末尾 | Wi-Fi直後 `www.kernel.org` | 通常設定のcold restart後 `www.debian.org` | IPv4限定のcold restart後、同じ名前 | IPv4限定 `www.iana.org` |
|---|---:|---:|---:|---:|
| `wpa2-02` | 940、成功 | 46380、timeout | 1070、成功 | 630、成功 |
| `wpa2-03` | 2400、成功 | 46970、timeout | 2450、成功 | 990、成功 |
| `wpa2-04` | 2160、成功 | 46140、timeout | 1960、成功 | 1320、成功 |

`wpa2-04`はdebug logをqueryごとに退避してから読み出した。
製品のlog上限64 KiBで古い部分だけを繰り返し読む問題を避けるためである。
退避前の内容もserialへ出し、guestのRAMにも別名で残した。
それでも上限後の詳細は取得できておらず、logの末尾をquery完了時刻と見なさない。

同runのUnbound PID 1481は、cold restart後の新しいprocessである。
logで次の実行経路を確認した。

1. `www.debian.org A`を受け、IPv4の`1.1.1.2:853`へTLS認証付きで送信。
   同じIPv4接続から`NOERROR`とA/RRSIGを受信した。
2. validatorがtrust anchorをprimeし、`org. DNSKEY`を要求。
3. `2606:4700:4700::1112:853`を選び、3秒後にTCP error。
   ほかのIPv6候補を含む再試行も発生した。
4. 13秒後にはIPv4から`org. DNSKEY`を受信したが、local queryは46140 msでtimeoutした。
   上限後のlogがないため、その後の検証chainの各待ち時間までは確定していない。

**切り分けの結論**：Wi-FiのIPv4 NAT・DoT不通でも、resolver hookによる削除でもない。
新processでも再現するため、wiredの古いTCP保持だけを原因にはできない。
公開IPv6が使えないfixtureで、Unboundがその候補も選ぶcold DNSSEC queryに失敗が集中し、
試験用のIPv4限定設定で回復した。固定のWi-Fi-only障害ではなく、cacheとfamily選択に依存する。
ただし、初回の一つ一つのtimeoutを、このtraceだけで同じ原因と確定はしない。

反証用にAPへ`unreachable 2000::/3`を追加し、通常の`do-ip6: yes`へ戻した。
`wpa2-03/04`の同じqueryは47350/47400 msでtimeoutした。
単に上流のIPv6を早く拒否すれば直る、という仮説は支持されなかった。
IPv4限定の回復を「NATの修正で全familyが正常になった」とは記録しない。
この診断用unreachable routeは製品のfirewallや経路には追加していない。

元のfixtureにInternet IPv6の受入れ能力がない点は試験環境の制約である。
一方、到達しないfamilyを含むprofileで`available=1`となり、
freshなlocal DNSSEC queryが45秒以内に返らない点は、製品側にも残る再現可能な課題である。
製品不具合と試験環境だけの問題を排他的に断定するところまでは到達していない。

## 元のNTS失敗と試験serverの役割

元の設定は四つの公開NTS serverを指定する。
したがって「fixture内にNTS-KE serverがない」だけでは失敗の原因にならない。
実際の元logには、公開IPv6 addressへの`Network is unreachable`と、
`Temporary failure in name resolution`がある。
公開serverへの到達・名前解決に失敗した実行経路は確認できるが、
各serverのすべての再試行を同じ原因とは断定しない。

NTPsecの`nts_client.c:open_TCP_socket()`は`getaddrinfo()`後、
`find_best_addr()`が選んだ一つのaddressに接続する。
同じ呼出しの中で、失敗したIPv6の後にIPv4を総当たりしない。
この点はIPv4/IPv6の両方に到達できる条件と分けて評価する必要がある。
今回のlocal serverは名前解決・公開Internet・CAを制御した対照であり、
元の失敗をserver不在だけに帰属させる試験ではない。

## local NTSの再測定

WPA2は`dual-nts-local-wpa2-04`、SAEは`dual-nts-local-sae-02`。
全snapshotで`leap=0 stratum=6 nts_ke_probes_good=4`、
`nts_ke_probes_bad=0 nts_client_recv_bad=0`だった。

| 認証 | 観測時点 | peer | 認証済みNTP受信数 | kernel `STA_UNSYNC` |
|---|---|---:|---:|---:|
| WPA2 | 切断前 | 18650 | 51 | 1 |
| WPA2 | USB off、130秒hold後 | 0 | 60 | 1 |
| WPA2 | Wi-Fiでpeer再選択 | 18649 | 72 | 1 |
| WPA2 | USB on、130秒hold後 | 18647 | 80 | 0 |
| SAE | 切断前 | 25494 | 51 | 1 |
| SAE | USB off、130秒hold後 | 0 | 60 | 1 |
| SAE | Wi-Fiでpeer再選択 | 25491 | 78 | 0 |
| SAE | USB on、130秒hold後 | 25491 | 86 | 0 |
| SAE | 最終snapshot | 25491 | 87 | 0 |

切断前のpeer選択待機はguest uptimeでWPA2 315秒、SAE 316秒。
130秒holdの後、Wi-Fiでの再選択までさらに163秒、282秒待った。
USB off command開始からpeer再選択step終了までのhost時間は
WPA2 300.3秒、SAE 420.0秒だった。通信回復の瞬間を連続測定した値ではない。
USB on後のhold時点では両方ともpeerがあり、続く最終確認も成功した。

**NTS認証済みの通信は片側切断後も受信が増え、peerも再選択された。**
ただし130秒時点で`peer=0`を観測したため、「同期状態が途切れず続いた」は不合格。
切断前のpeer選択時もkernelは未同期で、WPA2のWi-Fi再選択時にも未同期だった。
最終的には両方で`KERNEL_TIME_STATE=0 STA_UNSYNC=0`を観測したが、
この結果を初回からkernel同期済みだったという意味には使わない。
NTS-KE成功数が4のまま認証済みNTP受信が増えることは、
既存のcookieによる通信の継続と整合する。毎回のkey交換成功を意味しない。

## 設計への影響と残件

1. fixtureのDNS受入れでは、Internet IPv6のない条件を明示し、
   IPv4限定の診断対照と、IPv6対応の本試験を分ける。IPv6対応を偽装しない。
   今回、全familyを保ったfixture修正によるDNS合格までは得ていない。
2. 製品側の修正案は、network/familyごとの到達性とlocal DNSSEC queryをready判定へ反映し、
   使えないendpointへの再試行と応答待ちに上限を設けること。
   `available=1`だけを継続性の証拠にせず、切替時のstop/startでlocal queryを失う窓も検査する。
   IPv6やDNSSECを製品全体で無効化する案ではない。製品sourceは今回変更していない。
3. 元の公開NTS失敗は到達性とDNSに依存していた。local NTSでTLS/認証の機能は確認したが、
   公開serverでの再受入れ、実際のIPv6、独立した三つ以上の時刻源は残件。
4. link切替に伴う認証済み受信、peer再選択、kernel disciplineを別々に扱う。
   許容するholdoverと再同期待ち時間を決めてから製品を実装する。
   今回の再選択時間は各1回で、性能上限や実機の値ではない。
5. このDNSの結果からsource policy routingが必要とは判断できない。
   resolver hookを上流DNSの共有状態へ変更する根拠もない。
   gateway不通時のmetricだけでは足りない、という元の結果は変わらない。

## 生データと再集計

- [観測CSV](2026-12-15-dual-network-services.csv)：4256行。初回失敗と未完了も含む。
- [transport CSV](2026-12-15-dual-network-services-transports.csv)：2068 flow。
  TCP/UDPの送受信bytes、packet数、SYN/RST、時刻。pcapの数だけでTLS/NTS成功とはしない。
- [run別JSON](2026-12-15-dual-network-services.json)：10 runの結果、入力とlog/pcapのSHA-256。
- [再現入力のhash](2026-12-15-dual-network-services-inputs.json)：最終採取時のscriptと設定。
  過去の診断scriptの各版を復元したものではない。

`output/dual-services-wpa2-{01,02,03,04}`と、
`output/dual-nts-local-{wpa2-01,wpa2-02,wpa2-03,wpa2-04,sae-01,sae-02}`を
`dual_report.py --out <新しい名前>.csv <各run directory>`へ渡す。
NTSの子directory `qemu`ではなく、その親を指定する。
集計CSVの`kind=transport-flow`を別CSVへ分け、残りの全行を観測CSVにする。
両CSVの列を変えず、行の総数6324と重複なしを照合する。
分割前の生成物も`output/dual-services-combined-01.csv`へ退避した。
大きなserial/pcapと、試験専用の秘密鍵はcommitしない。

## 失敗した試行と限界

| run | 観測と扱い |
|---|---|
| `dual-nts-local-wpa2-01` | OpenSSLの出力先directoryがなく、CA作成前に失敗。guestのNTS結果ではない |
| `dual-nts-local-wpa2-02` | rootless DockerのUID対応が合わず`PermissionError`。Docker daemonのrootless情報から実行UIDを選ぶようfixtureを修正 |
| `dual-nts-local-wpa2-03` | 両側接続でpeer選択とNTS認証成功。切断130秒後は認証済み受信が51→60へ増えたが`peer=0`。snapshotの終了1でrunnerが後続の再同期待機に進まなかった |
| `dual-nts-local-sae-01` | 同じ130秒snapshotで51→60、`peer=0`を観測し終了1。後続の待機に進めなかったため、同期の継続を合格にしない |

修正版は130秒のsnapshotの失敗も記録したうえで、元から設けた
120回、5秒間隔のpeer再選択待機に進む。待機の上限を伸ばしていない。
時計の初期値もboot前ではなく、setupを送る直前のhost UTCへ変更した。
各shell commandの実行時間は、この待機の600秒に別途加わる。
DNSの診断scriptは、終了値0でもquery単位の失敗を記録する。
run全体の終了0をDNS/NTS受入れ合格と読み替えない。

130秒後の失敗は消さない。`leap=0`だけを同期成功とせず、peerとkernel状態を併記する。
`flash=0x400`はNTPsecの`BOGON11`で、peer distanceまたは初期化時のdispersion判定。
`ntp_proto.c:peer_unfit()`の条件と対応する。認証不良のflagとは異なる。
ただし、どの内部値がthresholdを超えたかをこのflagだけから断定しない。
同じhost時計から作った四つのserverは、独立した三つの時刻源の証明ではない。

実機RF、brcmfmac、Internet IPv6、時計精度、SD/FTL、消費電力、画面は未測定。
今回の診断ではwrite-zeroを再受入れしていない。
