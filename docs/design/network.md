# DNSとnetworkの契約

[networkの境界](../research/security/network.md) / [時刻](time-sync.md) /
[optionの全表](../research/component-options/unbound.md)

## Wi-Fi接続管理（P1段階2）

[この節の本文](network-connectivity.md#wi-fi接続管理p1段階2)へ移しました。

## Wi-Fiの明示保存（P1段階3）

[この節の本文](network-connectivity.md#wi-fiの明示保存p1段階3)へ移しました。

## 有線優先とWi-Fiの待機

[この節の本文](network-connectivity.md#有線優先とwi-fiの待機)へ移しました。

## 有線とWi-Fiの併用

[この節の本文](network-connectivity.md#有線とwi-fiの併用)へ移しました。

## firewallの常時監視

受信ICMPはIPv4の3・11・12、IPv6の1〜4とhoplimit 255のRS/RA/NS/NAだけを許可する。
許可したエラーはconntrackに限定せず、invalidの一括dropより先に通す。
残りのICMPはestablished/relatedより前に捨てる。echo reply、redirect、MLDも開けない。
[RFCごとの採否と理由](../research/security/icmp.md)と
[PMTU・拒否の実測](../experiments/2026-12-14-p1-icmp.md)を参照する。

rootの`msd-firewall-monitor`が`NFNLGRP_NFTABLES`を購読する。
Wi-FiとDHCPの監視子は`pidfd`で見張る。終了通知が来た場合や
`pidfd`を取得できない場合は、lifelineを閉じて子を停止・回収する。
[Task 70の比較](../experiments/2026-12-22-t70-firewall-monitor-pidfd.md)を参照。
network起動時、connect開始時、明示retry前、nftablesの各変更通知で
`msd-firewall check`を実行する。markerだけの判定には置き換えない。
入口はmsd-network packageのC実行fileである。readyが通常fileで、
blockedが存在しないことを確認し、毎回新しいlibnftables contextで
`list ruleset`を取得する。STATELESS出力に旧AWKと同じtable・chain・hook・
priority・policyの構造条件を適用する。rule本文の完全比較は行わない。
shell、mktemp、外部nft、AWK、rmをcheck経路から除き、cacheは持たない。
直接callerにも内部10秒watchdogを適用し、signal・取得・判定の失敗は拒否する。
loadはblocked設定、設定fileの一括反映、同じ構造条件の再検査、ready発行の順を守る。
反映と再検査は別contextで、それぞれ10秒に制限する。markerは従来どおり/runだけに置く。
callerのpath・引数、実行権限、capabilityは増やさない。
[R52製品化の受入れ](../experiments/2026-12-17-r52-product-firewall.md)を参照。
[task 68の追試](../experiments/2026-12-22-t68-wpa2-control.md)では、初回WPA2の制御結果と検査時間を分けて記録した。過去の失敗原因は不明。
稼働中はcheck失敗、2秒の期限超過、通知欠損や監視異常で両daemonを停止する。
自動復旧はせず、規則を直してserviceを明示的に起動し直す。

初回検査は1回5秒、最大2回の試行を許し、成功するまでnetwork子を起動しない。
続く最初のroot専用CHECK_STARTも同じ起動時の期限と再試行を使う。
以後のCHECK_START、Wi-Fi要求、変更通知の検査は従来の2秒のままとする。
最終失敗時の停止は変えない。S45のclientは接続を5秒、replyを25秒待つ。
reply待ちは2段の起動検査の計20秒に余裕を加えた値である。
clientの待機予算は計30秒で、scheduleの遅れや子の回収時間は含まない。
S45全体の停止処理やrestoreも別であり、起動全体の30秒上限ではない。
検査前から既存の0%と中断可の表示を出し、成功後だけ100%を出す。
[R51の条件と検証](../experiments/2026-12-17-r51-monitor-initial-check.md)を参照。

監視processは各launcherとsocketpairで接続する。
launcherはdaemonの親として残り、監視終了によるsocket切断又は親終了signalで
daemonと同じprocess groupの子をSIGKILLで止める。
daemon側にも親終了時のSIGKILLを設定し、Wi-FiのUID変更後に再設定する。
dhcpcdは既存の`--nobackground`で起動する。上流codeにはpatchを当てない。
dhcpcdの親は停止後にrootで対象interfaceをdownにし、IPv4/IPv6のaddressと全tableの経路をflushする。
対象名は既存dhcpcd設定のeth*、en*、usb*、wlan*に限る。
各ip実行には1秒の期限を設け、失敗しても残りの消去を試み、英日で失敗を知らせる。
launcherごとのRAM上のlockは消去が終わるまで保持し、再起動のdaemonと古い消去処理を重ねない。

Wi-FiからのIPCはUnixのSOCK_SEQPACKETとし、固定enum、ifindex、generationだけを渡す。
長さ・enum・interface・世代を照合し、返信の不一致や監視不在では接続しない。
任意の文字列、shell、path、資格情報は渡さない。
`/run/msd-network/guard`はroot:202の0710、control socketはroot:202の0660とし、
SO_PEERCREDでもroot又はUID 202に限る。Wi-Fi側は返信元のrootを照合する。
root専用の既存管理socketの権限は変えない。
監視のlock、socket、PIDはtmpfsの`/run`だけに置く。
故障とwrite計測は[実験記録](../experiments/2026-12-14-p1-firewall-monitor.md)に記す。

## DNS段1・段2の実装

Unbound 1.26.2が自前でDNSSECを検証し、Quad9の`dns.quad9.net`へDoTだけで転送する。
段1は9.9.9.9、149.112.112.112、2620:fe::fe、2620:fe::9の853を使う。
段2は下記の固定profileから1つだけを選ぶ。複数providerを同時に設定しない。
平文fallbackを禁止し、外部からはlistenしない。127.0.0.1と::1のUDP/TCP 53だけで受ける。
glibcの`/etc/resolv.conf`はRAMの`/run/resolv.conf`へ向け、この2つのloopbackだけを書く。
DHCP/RAのDNS・domain・searchは解決に使わず、leaseとaddress取得は維持する。

`BR2_PACKAGE_OVERRIDE_FILE`と外部hashで版・configure引数を固定し、vendorは変えない。
DSA/GOST、ECS、外部cache、Python、remote control、chrootを使わない。
署名時刻skewは上流既定のままにし、serve-expiredとprefetchを無効にする。
Quad9のfilter応答がlocal DNSSECでSERVFAILになり得ることを受け入れ、
その1応答をprovider全体の障害とは数えない。

S48はS45 networkとS47 timeの後で起動し、待機はbackgroundで行う。
firewallを開始前・daemon起動直前に検査する。
RTC読取り又は利用者の概略時刻設定を示すroot所有のRAM `time-known`を待つ。
親directoryのtmpfs・所有者・mode、file型・所有者・書込みmodeを検査する。
NTS同期は待たない。DNSを先に使えるようにし、NTS serverの名前解決との循環を避ける。

### NTSのnetwork切替後の待機

有線からWi-Fiへ切り替えた後のpeer再選択はNTPsecの既定pollに任せる。
R48の利用者判断によりminpoll/maxpollは変更せず、分単位の復帰待ちを受け入れる。
待機中もkernel clockは進み続けるが、同期状態や時刻精度を保証するものではない。
130秒を復帰の固定時間や上限とはしない。
NTS認証、4 serverとminsane 3、既存の同期gate、RAM状態と通常書込み0は変えない。
[比較と採否の記録](../experiments/2026-12-16-r48-nts-holdover.md)を参照。
S45初回firewall checkの負荷依存の失敗は別件のR51で扱い、NTS設定は変えない。

## TLSと権限

不変の`/etc/unbound/openssl.cnf`を専用OPENSSL_CONFとして使う。
環境を消去し、default provider、TLS 1.3以上、SECLEVEL=2、
`SecP384r1MLKEM1024:X25519MLKEM768:secp384r1:X25519:secp256r1`を指定する。
launcherもSSL_CTXを作り、設定失敗・最低版やsecurity levelの低下を拒否する。
製品CAと`IP@853#dns.quad9.net`で証明書chainとhostnameを検証する。
groupの指定は交渉の優先案であり、PQC成立の保証ではない。

UID/GID 205の`msd-dns`はlocked、homeなし、shellなし、補助groupなし。
rootのlauncherは固定profileの公開・process管理・firewall照合を行い、ネットワークprobeは行わない。
probe子processを事前にUID/GID 205・capabilityなしへ降格する。
Unboundもexec前に降格し、NET_BIND_SERVICEだけを残す。
bounding/permitted/effective/inheritable/ambientを限定し、NoNewPrivsを設定する。
seccomp・filesystem sandboxはこの段階では実装していない。
S03は`/etc/unbound`全体をRO-bindする。
rootが固定profileを`/run/msd-dns/forward.conf`へatomic renameで公開する。
Unbound UIDにこのdirectoryでのfile作成権限を渡さない。

## 状態と書込み

cacheはprocess内だけ、logはrootが開いたRAM fileの64 KiB上限、coreは0。
log満杯のSIGXFSZとbroken pipeを無視し、SDへlogを逃がさない。
初期の時刻待機とDoT失敗時は`DNS unavailable / DNSを利用できません`をconsoleへ表示する。
非特権probeは同じCA・TLS条件で既知の正常名「.」のSOAを直接DoT照会する。
少なくとも1 addressの正常応答があれば利用可能と表示する。
domain単体のbogusはこの判定に使わない。
この表示はtransportの検査であり、全domainの解決を保証しない。
停止・再起動ではcacheを捨てる。通常稼働のSD書込みは追加しない。

root anchorは段2まで静的DSとする。IANAのXMLとPKCS7署名を検証し、
期限終了の19036を除く20326・38696を収録した。取得と信頼経路の限界は
[実験記録](../experiments/2026-12-08-dns-stage1.md)へ記録する。

## 段2の切替条件

| 順位 | authname | address | port |
|---|---|---|---|
| 1 | dns.quad9.net | 上記Quad9の4 IP | 853 |
| 2 | dns.quad9.net | 同じ4 IP | 8853 |
| 3 | security.cloudflare-dns.com | 1.1.1.2、1.0.0.2、2606:4700:4700::1112、2606:4700:4700::1002 | 853 |

active profileの4 addressを並列に検査する。1回の全体deadlineは10秒、各socketの待機は2秒。
通常は5秒間隔で開始し、遅いprobeのときは完了後に次を始める。
全addressのTCP/TLS接続又はDNS frame受信が失敗した状態を最初の失敗開始から10秒観測すると次へ移る。
通常の検知は約10秒で、tickとprobe完了待ちが加わる。
どれか1 addressで証明書chain・hostname検証が失敗した場合は、その回で次へ移る。

正常応答があれば一部IPの到達不能・REFUSEDだけでは移らない。
正常応答がなく既知名へのREFUSEDを連続2回観測した場合は次へ移る。
NXDOMAIN・SERVFAIL等の応答が混在すればREFUSEDの連続回数をリセットする。
個別のclient query、DNSSEC bogus、filtering結果を切替の入力にしない。
証明書失敗は正常応答より優先し、検証失敗を無視して同じprofileへ接続し続けない。

上位profileは30秒以上の間隔で検査し、正常応答が連続3回なら戻す。
間の失敗・REFUSED・NXDOMAIN・SERVFAILでそのprofileの復帰回数をリセットする。
複数が条件を満たした場合は最上位を選ぶ。切替ごとに全回数をリセットする。
通常の下位への切替は1 tickに1回、上位への復帰には最低3回の観測が必要である。

rootが旧Unboundを停止・回収し、root所有0644のforward.confをRAM内でatomic renameする。
同じ固定configで新しいUnboundを起動し、provider間でcacheを持ち越さない。
directory・fileのroot所有、型、group/other書込み禁止を開始時と各tickで検査する。
非rootにdirectoryでの作成権限を与えず、symlink・既存の非root所有fileも拒否する。
statusもroot所有のRAM fileとしてatomic公開する。
Cloudflare選択時は`DNS filtering provider: Cloudflare / DNSのfiltering提供者: Cloudflare`をconsoleと上限付きlogへ出す。
全profileが失敗したらUnboundを止め、unavailableを表示する。平文へは戻らない。
この停止状態では検査完了から10秒後に全profileを調べ、最上位の正常なprofileで新規起動する。
停止中にlink、IPv4/IPv6 address又はrouteが変われば、周期を待たず検査する。
NETLINK_ROUTEのkernel通知をまとめて1件の保留とし、検査完了後は最低2秒空ける。
検査中の通知は次回へまとめる。通知socketが使えなければ10秒周期だけを続ける。
通知は既存の権限で購読し、状態はRAM内だけに持つ。gatewayの定期疎通監視は加えない。
稼働中の上位profile検査は30秒以上・連続3回のままとし、通知によって前倒ししない。
これは利用中の下位providerからの復帰とは区別し、待避先がない状態からの再開とする。
[task 72の比較と受入れ](../experiments/2026-12-16-t72-dns-off-recheck.md)に条件と未確認範囲を残す。

機能検査・失敗した試行・fixtureとの差は[段2の実験](../experiments/2026-12-09-dns-stage2.md)に記録する。

## 段3のRFC 5011

状態: [#374](https://github.com/uist1idrju3i/MSD-Linux/pull/374)でmainに実装済み。[受入れ](../experiments/2026-12-13-dns-stage3-timefix.md)でfresh A/B各3回と同一diskでの再起動後の採用を確認した。
初回QEMU失敗1件（548秒）は原因不明。長期rolloverと実機は未確認。

`auto-trust-anchor-file`は`/run/msd-dns/anchor/root.key`だけを指す。
UID/GID 205が0700 directory内の0600 fileを更新し、provider再起動ではRAM状態を保つ。
root helperがcold起動時に`/data/msd-dns/root.key`を検査し、採用できればRAMへコピーする。
それ以外は不変rootfsのDSを使う。不正checkpointは英日で通知して保持し、上書きしない。
root zone、DNSKEY/DS構文、root所有・0600・単一link・64 KiB以下を検査する。
同梱DSに暗号学的に一致するKSKが少なくとも1つ必要であり、REVOKEDも照合できる。
全基準鍵を失った後継状態は採用しない。[制約の理由](../research/security/network.md#rfc-5011のcheckpoint)を参照する。

保存は署名済み更新の最終同意後、既存の英日progress窓でroot helperだけが行う。
Unboundには/dataへの書込み権限を渡さず、unbound-anchorは追加しない。
鍵集合・state・count・lastchange・zone失効状態を比較し、順序とprobe管理時刻だけの差は無視する。
差があればpendingとhold-down時刻を含むfile全体を保存する。
0600の排他的な一時fileへ完全writeし、file fsync、rename、directory fsyncを行う。
checkpoint directoryを初めて作る時は親directoryもfsyncする。
通常稼働、無操作、停止だけを理由に/dataへ書かない。操作前に電源が切れれば未保存の追跡は失われる。
RAM状態不在、不正checkpoint、同梱DSとの不一致では英日で保存の省略を表示し、更新を続行する。
既存checkpointは変更しない。保存開始後のwrite・fsync・rename失敗では更新を中止する。
DNS未起動のoffline local更新と、署名済み更新による基準鍵の回復を妨げないために分ける。

実機LCDの視覚確認、実SDのFTL、RX8130は未確認である。
