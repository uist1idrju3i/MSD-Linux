# DNSとnetworkの契約

[networkの境界](../research/security/network.md) / [時刻](time-sync.md) /
[optionの全表](../research/component-options/unbound.md)

## Wi-Fi接続管理（P1段階2）

root専用の`msd-wifi connect/status/retry/disconnect/forget`を使う。
sudoの利用者passwordによる再認証を維持し、NOPASSWDは追加しない。
connectは`/dev/tty`でSSIDとpasswordを読み、prompt前にflush・echo解除・読戻しを行う。
SSIDは1〜32 bytes、passwordは8〜63文字の印字可能ASCIIに限る。
入力は画面へ再表示せず、中断・EOF・時間切れでもTTYを復元する。

SSIDはhex、WPA2 PSKはPBKDF2-HMAC-SHA1の4096回・32 bytes、SAE passwordはhexでcontrol socketへ渡す。
SAE/WPA-PSK、RSN、CCMP、PMF必須に固定し、応答を検査して設定失敗ではnetworkを削除する。
SAVE_CONFIGは使わない。root processはcore dumpを禁止し、mlockを試み、不要なbufferを消去する。
通常のconnectは資格情報をRAMだけに保持し、disconnect、forgetとservice停止で破棄する。
forgetの削除要求が拒否された場合は成功と表示しない。
root管理directoryは`/run/msd-network/admin`の0700、管理socketは0600とする。
supplicantの`/run/msd-network/wifi`はUID/GID 202の0700を維持する。

状態はoffline、scanning、authenticating、acquiring-address、readyに分ける。
AUTH-REJECT又はWRONG_KEYは認証失敗、完了したscanにSSIDがなければAP不在とする。
同じSSIDにPMF非対応APしかなければPMF requiredを表示する。
認証後45秒以内に利用可能addressを得られなければaddress取得失敗とする。
世代ごとにevent socketを作り直し、network IDも照合する。重複eventで期限を延ばさない。
再試行は初回を含む3回、間隔2秒・5秒、全体300秒とする。
上限後はnetworkを無効にし、明示retryを待つ。接続後の切断でも明示retryを使う。
試行数・経過秒・中断可・保存なし・offline利用可を英日で表示し、進行中はconsoleにも通知する。

addressはnetlinkの初期dump、RTM_NEWADDR、RTM_DELADDRで観測する。
IPv4はglobal又はRFC 1918、IPv6はglobal又はULAを対象とする。
link-localだけではreadyにしない。IPv6のtentative・deprecated・DAD失敗も除く。
どちらか一方が利用できればreadyとし、statusはIPv4とIPv6を別々に示す。
試行ごとにSELECT_NETWORK前のdumpを完了させ、既存addressとIFA_CACHEINFOの作成・更新stampを記録する。
COMPLETEDを確認したCONNECTED eventでもdumpを取り直す。address socketは開き直さない。
基準にないaddress、又は基準より作成・更新stampが新しいaddressだけを今回の取得としてreadyに使う。
同じaddressとstampが残っているだけではreadyにしない。stampを比較できない既存addressも採用しない。
取得通知がCONNECTEDの処理より先に届いても、新しい取得をdumpで確かめられる。
今回取得したaddressが全て消えた場合も、address取得待ちへ戻る。
これはaddressの確認であり、DNSやInternetの到達確認ではない。
dhcpcdの利用optionをaddress・経路・MTUと取得手順の制御情報に限定する。
不要なDHCPv4 code 1〜254と既知の不要なDHCPv6 optionを設定で除外する。
NDのnooptionはRA全体を拒否するため使わない。RAのDNS・search等は固定hookで利用しない。
最初のtokenでoption空間が決まるため、v4・v6・NDのnooption行は分ける。
上流にない検査processやpatchは追加せず、address・経路・gateway・prefixの処理も上流とkernelに委ねる。
MTUの1280〜1500の範囲検査は[利用者の判断](product-decisions.md#dhcpのmtu検査の廃止2026-12-14)で廃止した。
DHCPv4の68未満の丸めを含む上流の動作を維持する。
SLAACはprivate temporaryを使う。RFC 7217のsecret、lease、DUIDは/run/msd-network/dhcpcd内だけに置く。
起動時に既存interfaceとdefaultのuse_tempaddrを2にし、一時addressを送信元として優先する。
[option表](../research/component-options/dhcp-limits.md)と[実験](../experiments/2026-12-14-p1-dhcp-limits.md)で検証範囲を分ける。
有線とWi-Fiは以下の併用方式を使う。
DHCPv6のSOL_MAX_RT（82）・INF_MAX_RT（83）は、取得手順に必要なため除外しない。
既定のrequest印でOROへ要求する。値域と範囲外の無視は上流のままである。
source・configの確認と、未実施のwire捕捉は[option表](../research/component-options/dhcp-limits.md)で分ける。
後日の利用者決定で、network起動時に`net.ipv4.tcp_mtu_probing=1`を書いて読戻す。
他のTCP sysctlは変更しない。設定先はprocfsで、永続設定fileを追加しない。
ICMP black holeへの対処と、Wi-Fiの損失を誤検出してMSSを下げる危険は
[値の比較](../research/component-options/dhcp-limits.md)と[実験](../experiments/2026-12-14-p1-tcp-mtu-probing.md)へ記す。
今回の試験条件と未確認事項は[実験記録](../experiments/2026-12-14-p1-msd-wifi.md)に記す。

## Wi-Fiの明示保存（P1段階3）

`sudo msd-wifi save`は現在のRAM profileを1件だけ保存する。
既定Nの確認では、解錠後の自動接続と、既存設定の置換を英日で案内する。
確認の前後でgenerationを照合し、接続中又は設定変更後の保存は拒否する。
connectは保存しない。秘密はCLIへ返さず、root管理processのworkerが書く。

固定pathは`/data/etc/msd-network/profile`。
directoryはroot:rootの0700、fileはroot:rootの0600とする。
固定長106 bytesのschemaは、先頭7 bytesの`MSDWIFI`、1 byteのversion 1、
SSID長とpassword長各1 byte、SSID 32 bytes、元のpassword 64 bytesからなる。
未使用部分は0に限定する。PSKは保存せず、読込み時にRAMで導出する。
hexは暗号化ではないため、保存内容の保護はLUKS2と権限に依存する。
UID 202には保存fileを読ませず、既存のcontrol socketでsupplicantへ設定する。

同じdirectoryの`profile.tmp`を0600で排他的に作り、全量write、file fsync、
rename、directory fsyncの順に進む。directory新設時は親もfsyncする。
同一内容ならprofileの置換は省く。残った一時fileの掃除は明示操作だけで行う。
成功・失敗のどちらでも、開いた保存directoryのfile systemをsyncfsしてから応答する。
rename後の同期失敗は、rename前の失敗と別のerrorにし、成功とは表示しない。
workerの同期を待つ間も、管理processが段階・経過秒・中断保留をTTYとconsoleへ表示する。
書込み前は取消可、開始後のsignalは安全な区切りまで保留する。

S45はfirewallとmonitorのgate成功後に管理側へrestoreを要求する。
制御socketはbind時から0600にし、呼出し元のumaskを戻す。
clientはroot所有・socket型・0600の厳格な検査を維持する。
管理側はRAMの一度限りのmarkerを作り、保存fileを読む。
親directoryを含めてsymlinkを拒否し、root所有・書込み権限を検査する。
保存directoryとfileのmodeは上記の値に厳密一致させる。
祖先directoryはroot:rootでgroup/otherに書込みを許さない。
通常file、link数1、固定size、versionと全fieldを検査し、不正ならofflineにする。
読込みはO_NOATIMEを使い、作成・修復・掃除はしない。S03のetc取込みは解禁しない。

有線readyで起動した場合も、保存設定をRAMへ読み、Wi-Fiへ接続する。
初回接続も既存のfirewall gateを通り、3試行・300秒の上限を維持する。
disconnect又はforget後はRAMの復元要求も破棄し、同じ起動中は再読込みしない。

`forget`は従来どおりRAMだけを消す。
`forget --saved`は確認前にRAMを消し、同意後だけ保存fileをunlinkしてdirectoryをfsyncし、
syncfsを待つ。取消や永続削除失敗でもRAMの秘密を残さない。
BtrfsのCoW、snapshotとSDのFTLのため、物理消去は保証しない。
残存blockはLUKS2に頼る論理削除であり、漏洩が疑われるpasswordはAP側で変更する。
この限界は削除画面でも英日で表示する。

host・QEMUの結果と未確認項目は[段階3の追加受入れ](../experiments/2026-12-15-p1-wifi-persist-acceptance.md)で管理する。
操作後40秒のwrite増分は0だった。QEMUの合否と、実機・SD・FTL・画面の未確認を分ける。

## 有線優先とWi-Fiの待機

この見出しは旧リンクのために残す。#379で採用した待機方式は、
2026-12-15の利用者決定により次の併用方式へ変更した。
以前の結果は[有線優先の実験](../experiments/2026-12-14-p1-wired-priority.md)に残す。

## 有線とWi-Fiの併用

root monitorはnft通知とは別のNETLINK_ROUTE socketでlinkとIPv4/IPv6 addressを監視する。
起動時と通知後にlink・addressのdumpを取り、通知欠落でもdumpし直す。
中断されたdumpは最大3回やり直し、復元できなければ全体を停止する。
ifindexだけのaddress cacheは持たず、削除通知で旧interfaceの情報を破棄する。
対象はeth*・en*・usb*。carrierがあり、link-local・DAD中・deprecatedを除いたaddressが
一つでもあるとreadyとする。default routeや外部到達性は条件にしない。
抜去・carrier downには猶予を足さず、carrierがあるままのaddress喪失もdumpで確認する。
観測したcarrier down以前のaddress更新時刻は、新たなreadyの根拠にしない。

monitorは有線readyでもWi-Fiと共通dhcpcdを起動し、link変化でWi-Fiを停止・再起動しない。
有線readyに伴うwlan*のaddress・routeのflushも行わない。
予期しないdaemon終了やmonitor・firewallの異常は従来どおり全停止する。
有線のmetricは100、Wi-Fiは600を設定する。同じ宛先prefixでは有線を優先するが、
metricは送信禁止ではない。新規通信は残っている経路を使い、既存TCP接続の切断は許容する。
gatewayだけが通じない状態には対応せず、定期的な到達性検査を加えない。
Wi-Fiの省電力とroamingは変更せず、Bluetoothを残す。画面の省電力も変更しない。

有線状態の照会はstatusの表示に限る。既存のroot:202 socketでifindexを返し、
有線policyの世代や待機・復帰の通知は持たない。表示用照会は接続の許否に使わない。
statusは有線readyの有無と、通常のWi-Fi状態・復元中・失敗理由を英日で表示する。
照会失敗は状態を取得できない旨を示し、有線not readyと混同しない。
有線readyでもconnect・retry・保存復元を拒否・保留せず、有線変化でWi-Fi状態を消さない。
disconnect/forgetでは有線状態や照会の成否にかかわらずnetworkを削除し、RAM profileをzeroizeする。
disconnectもprofileとsecretを消去するのは利用者の判断（#379）である。
disconnect後のretryでは接続できず、connectで資格情報を入れ直す。
同じ起動中の再読込み抑止、操作と通知のgeneration照合、3試行、2秒・5秒の待機、
300秒の全体期限、firewall gateは維持する。通常操作では永続保存しない。
製品buildの[受入れ記録](../experiments/2026-12-15-dual-network-product.md)と、
[事前検証](../experiments/2026-12-15-dual-network-qemu.md)を区別する。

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

状態: このbranchで実装済み。[受入れ](../experiments/2026-12-13-dns-stage3-timefix.md)でfresh A/B各3回と同一diskの再起動採用を確認した。
初回QEMU失敗1件（548秒）は原因不明。main反映・長期rollover・実機の確認とは区別する。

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
