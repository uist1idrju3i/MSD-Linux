# 通信開始前のfirewallとservice制限

[入口](README.md) / [権限表](privileges.md) / [接続管理の代替](../alternatives/network.md) / [検証](verification.md)

## 何を防ぐ設計か

wpa_supplicantの2.12から2.12.2への更新は[全変更と採否](../dependencies/wpa-supplicant-2.12.2.md)、[修正別のbuildと到達性](../dependencies/wpa-supplicant-2.12.2-security.md)、[試験](../../experiments/2026-12-15-wpa-supplicant-2.12.2.md)に記録する。SAE/RRM/共通parserと、未buildのEAP/TLS/meshを分け、IP firewallで無線管理frameまで防げるとはしない。CVEの例外は追加しない。

Wi-Fiのdriver・firmwareが存在しても、認証・IP・DNS・時刻・HTTPSとpolicyが稼働した証拠にはなりません。R07でnftables userland・RO ruleset・通信前gateを実装しました。P1の起動基盤とNTSは下記に記録し、接続profile、実機時刻同期、AppArmor profileは残件です。[採否](../component-options/nftables.md)と[検証記録](../../experiments/2026-12-08-r07-firewall.md)で確認範囲を分けます。

| 入力・故障 | 影響 | 必要な境界 |
|---|---|---|
| 近隣無線、Ethernet、USB NIC、偽DHCP/DNS応答 | driver/parserへの非信頼入力、route・DNS設定の変更 | driver更新、不要protocolの無効化、特権分離、interfaceと入力の検査。IP firewallだけでは無線管理frameや全L2処理を守れない |
| 意図しないlistener・AP・Bluetooth discoverable | 受信攻撃面の増加 | 未使用serviceと自動公開を既定で無効化。IPv4/IPv6両方の入力・転送policy |
| 侵害されたdownloader | data流出、boot領域の破壊 | 専用UID、限定した書込み先と通信、署名された更新認可と特権writerの分離 |
| policy読込み失敗、daemon crash/restart、hotplug | 無制限で通信を始める時間帯 | 必須policyの読込み成功をservice開始の前提にする。失敗時は対象通信を開始せず、他の安全なオフライン操作と復旧経路を保つ |
| 古い時刻・切断・敵対的配信元 | TLS・metadata期限の判定失敗、古い更新・停止攻撃 | CA/hostname/期限、信頼する時刻、metadataの署名・期限・hash/length。失敗時に検証を無効にしない |

Wi-Fi認証の安全な算法はIC・firmware・driver・supplicant・接続先の全てに依存します。WPA3対応の上流説明だけで本機のWPA3接続を保証せず、必要な認証方式と無効にする旧方式・AP/P2P/WPS等を最終設定と実機交渉で確認します。

## firewallの初期要件

利用者の決定は**受信と転送を既定拒否、送信は無制限、IPv6は維持**です。nftablesの`inet msd_firewall`でinput/forwardをdrop、outputをacceptにします。送信制限を黙って追加せず、侵害後の流出制限はR04/R08で別に扱います。

正本はRO rootfsの`/etc/nftables.conf`です。S03がRO bindして、RAMのetc upperや`/data/etc`からの差替えを防ぎます。S35はflushと再定義を同じ`nft -f` transactionで反映します。inet、conntrack/ct、reject、IPv4/IPv6をbuilt-inにしてmodule autoloadに依存しません。

| 許可 | 範囲・理由 |
|---|---|
| loopback、確立済み・関連通信 | loopback以外のICMPは下の明示集合だけを先に判定する。残りのICMPを捨ててからinvalidをdropし、他protocolのestablished/relatedを許可 |
| ICMPv4 | destination-unreachable（frag-neededを含む）、time-exceeded、parameter-problem。PMTUや到達不能通知を妨げない |
| ICMPv6 error | destination-unreachable、packet-too-big、time-exceeded、parameter-problem。経路上の通知なのでhoplimit 255は要求しない |
| IPv6 ND | NS/NA/RS/RAはhoplimit 255。RAはlink-local、RSはlink-local又は未指定source。DAD用NSの未指定sourceを妨げない |
| echo・redirect・MLD等 | 許可集合外なので拒否。外向きpingのreplyも開けない。MLD snooping環境への影響は未確認 |
| DHCP client | IPv4 UDP 67→68、IPv6はlink-localのUDP 547→546。DHCP serverや他の受信serviceは開けない |

ARPや無線管理frameをinet firewallで防げるとはしません。DHCPのclientport許可はserver認証の代替ではありません。sshd・Dropbearのserver packageは選択せず、生成物の確認を検証記録へ残します。

エラーをrelatedに限定しない理由とRFCごとの採否は[ICMPの方針](icmp.md)に記す。
QEMUでは追跡中と非relatedのFrag Needed、PTBでPMTUが低下し、
届いたechoとredirectがraw socketに渡らないことを[実測](../../experiments/2026-12-14-p1-icmp.md)した。

## network開始のgate契約

rootの`msd-firewall-monitor`はnetwork起動時とnftablesの各変更通知で実規則を再検査する。
通知の購読に失敗した場合もdaemonを起動しない。
規則不成立、checkerの失敗・期限超過、通知欠損ではsupplicantとdhcpcdを止める。
監視自身がSIGKILLで終了しても、launcherの親終了signalとsocketpair切断で両process groupを止める。
daemon内部を変更せず、既存のprivsep・capability・seccompを維持する。
IPCには固定enum・ifindex・generation以外を載せず、filesystem権限とSO_PEERCREDでrootとUID 202に限る。
これは侵害されたrootからの保護ではなく、規則異常と監視終了時の停止契約である。
検査中の短い時間を含め、規則削除後にpacketが絶対に通らない保証ではない。
状態はtmpfsの`/run`だけに置き、永続logは追加しない。
[停止の契約](../../design/network.md#firewallの常時監視)と
[故障注入の記録](../../experiments/2026-12-14-p1-firewall-monitor.md)を参照する。

### P1 stage 1の起動経路

`S45msd-network`はS40の後で同じhelperを検査し、失敗時はdaemonを開始しない。
既定のS41dhcpcdとsupplicantのifup hookはtargetから除く。
root launcherもfork/UID dropの前に再検査する。
再起動・reloadは停止後に同じ開始経路へ戻る。
ruleset変更はroot監視processで検査する。
daemon内部の再接続・lease renewを個別に一時停止する仕組みは追加せず、検査失敗ではprocessを停止する。

supplicantはnl80211 station、OpenSSL、SAEとPMFを有効にする。
global control socketとinterface matchで無線の出現を待つ。
設定はROの`/etc/msd-network`からRAMへコピーし、`update_config=0`・`pmf=2`とする。
起動用設定にnetwork blockはなく、利用者がmsd-wifi connectで登録するまではAPへ接続しない。
P1段階2の管理commandはroot専用のRAM processとcontrol socketで資格情報を渡す。
SSID/passwordを引数や環境に入れず、鍵とstatusを永続化しない。
接続と明示retryでは固定IPCでroot監視processへ検査を要求し、実際のfirewall checker成功を待つ。
TTY・権限・失敗分類・address条件は[network契約](../../design/network.md#wi-fi接続管理p1段階2)と
[実験記録](../../experiments/2026-12-14-p1-msd-wifi.md)を参照する。
dhcpcdはv4/v6とRAを担当し、DB・lease・DUID・pidは`/run/msd-network`へ置く。
stage 1のSLAAC hwaddrをprivate temporaryへ変更する。DUID-LLは維持する。
privacyのsecretもDBDIRの/run/msd-network/dhcpcd/dbだけに置き、永続保存しない。
DHCPの不要optionは設定で除外する。[採否と検査の限界](../component-options/dhcp-limits.md)を参照する。
MTUの範囲検査は利用者判断で廃止し、複数linkの優先度はR06の残件とする。

QEMUのA/B各fresh/restartでDHCPv4とRA/SLAAC、RAM lease、測定区間の永続write増分0を確認した。
旧fixtureのIPv4未取得はQEMUの`ipv6=on`だけを明示したためで、計測器で両protocolを有効にして解消した。
製品のDHCP accept ruleは変更していない。[実験記録](../../experiments/2026-12-08-p1-network-privsep.md)にPCAPとcounterの対照を示す。

DNSは[Unbound DoT resolver](../../design/network.md)へ置き換える。
RAMのresolv.confは127.0.0.1と::1だけとし、DHCP/RA hookからDNSを書かない。
lease/address取得は維持する。段1はQuad9 853への認証済みDoTとlocal DNSSECだけを使う。
UID/GID 205へexec前に降格し、NET_BIND_SERVICEだけを残す。cacheとlogはRAMだけ。
固定profileを公開するcontrollerはroot、DoT probeはUID/GID 205・capabilityなしの子processへ分離する。
段2のprovider切替は[DNS契約](../../design/network.md)と[段2の実験](../../experiments/2026-12-09-dns-stage2.md)へ記録する。
RFC 5011のRAM追跡と操作中のcheckpointは[DNS契約](../../design/network.md)に従う。

### RFC 5011のcheckpoint

段階3はこのbranchで実装済み。[受入れ](../../experiments/2026-12-13-dns-stage3-timefix.md)でfresh A/B各3回と実再起動による採用を確認した。
初回QEMU失敗1件（548秒）は原因不明であり、今回の時刻取消通知の修正と同一原因とは断定しない。
main反映、実機、長期の鍵交代とhold-downは別に確認する。

`/data/msd-dns/root.key`はroot helperだけが保存する。Unboundの書込み先は/runだけとする。
採用には同梱DSと暗号学的に一致するKSKを少なくとも1つ含む必要がある。
REVOKED bitを外したDNSKEYのroot名・RDATAからSHA-256 DSを求め、key tag・algorithmも照合する。
REVOKED状態でもこの一致を認める。全基準鍵を失った後継状態は採用せず、同梱DSへ戻す。
Unboundの状態fileは後継鍵を認証した署名の証跡を保存しないため、`state=VALID`だけでは後継を独立検証できない。
基準鍵の更新は署名済みRAUCに委ねる。この制約により、基準鍵の完全交代後は適切な製品更新が必要になる。

probe管理のlast_queried・last_success・次回照会などの差は永続保存を起こさない。
鍵ごとのstate・count・lastchangeは比較し、timer resetも保存する。
所有者・mode・size・root zone・DNSKEY/DS・基準鍵照合に失敗したcheckpointは保持し、英日で通知する。
これはrootによる意図的な改変や、過去の有効checkpointへのrollbackを検出する仕組みではない。
基準DSの照合だけでcheckpoint内の全鍵を独立に認証することもできない。
追跡中のUID 205のUnboundとroot helperを信頼する設計であり、これらの侵害後の改変を防ぐ保証ではない。
RAM状態不在・不正checkpoint・同梱DS不一致では英日で保存省略を表示し、既存fileを保って更新を続行する。
保存開始後のwrite・fsync・rename失敗は更新を中止する。DNSの不調で署名済み更新による回復を妨げない。

資格情報は将来、利用者が明示的に「保存」を選んだ時だけ`/data/etc/msd-network/`へ保存する。
root所有の0700 directory・0600 file、schema制限とatomic writeを使う決定である。
実装はstage 3であり、現在のS03は引き続き未知の/data/etc fileを取り込まない。
stage 1は/dataへのdirectory作成・chmod・保存を追加しない。

NTSはNTPsec 1.2.6でCloudflare・Netnod・PTB・TimeNLの4運用者を使い、`tos minsane 3`を要求する。
全peerに`nts`を指定する。TLS下限は1.3、指定のhybrid優先group、製品trust storeを使う。
NTS-KEはTCP 4460、時刻応答のUDP endpoint・portはNTS-KEで認証される。
Netnodがhost試験で指定したUDP 4123も、固定の123だけに読み替えない。
RTC不正・不在ではS47が英語で`sudo date -s`による概略時刻設定を求め、ntpdを起動せず待つ。
平文NTPへのfallbackと証明書時刻検証の迂回はしない。
認証済みquorumによる同期後のRTC writeはkernelの11分modeを使う。
drift・cookie・PID・log・統計directoryは/runに限定し、統計を無効にする。
[時刻設計](../../design/time-sync.md)と[NTS実験](../../experiments/2026-12-08-nts-time-sync.md)を参照する。

[権限とnetfilter制限](privileges.md)、[全build option](../component-options/network-stage1.md)、
[試験条件と未確認](../../experiments/2026-12-08-p1-network-privsep.md)を参照する。

S35のhelperはroot専用RAM directory `/run/msd-firewall`のreadyを消し、blockedを作ります。
boot中のprogressと失敗表示は案Cに従い英語とし、永続log・cacheを追加しません。stopでrulesetをflushしません。
load後はlibnftablesで毎回`list ruleset`を取得し、STATELESS出力からtableが1個、
input/forward/outputのfilter hook・priority 0とdrop/drop/acceptが一致することを
旧AWKと同じC述語で確認します。priorityのfilter表記も従来どおり受け付けます。
rule本文の完全比較は行いません。cacheやmarkerだけの検査には置き換えません。
成功時だけreadyを発行してblockedを消します。list失敗、空ruleset、別table、policy不一致も拒否します。
markerだけで実効rule全体の同一性を証明する契約ではありません。正本のRO保護とatomic loadを前提にします。

- S40のoverlay版は`/usr/libexec/msd/msd-firewall check`の成功前にifupを呼びません。ready欠損又はblockedがあれば拒否し、marker作成さえ失敗した場合も許可側へ倒しません。
- **現行のsupplicant・DHCP・DNS・NTSのroot起動wrapperは、同じcheckを実行してからdaemonのfork・UID drop・link操作を始めます。** 再起動・hotplug・再接続でも省略しません。blockedの有無だけを見る実装は不可です。
- checkはRAM markerに加えて実効table/policyも再確認します。markerが残っていてもrulesetを失えば開始を拒否します。通常userはmarkerを変更できません。
- loadはboot用です。停止時にrulesetをflushせず、network未準備時にも制限を残します。将来reloadを追加する場合は、既存daemonの停止・再開まで含めた別の契約が必要です。常時監視の追加は前述のP1の契約に従います。
- 失敗は英語で表示し、networkだけを開始せず、local boot・login・readyは継続します。C入口の各library操作は内部watchdogで10秒に制限します。snapshot一時fileは廃止し、markerはRAMだけに置きます。monitor側の稼働中2秒と起動時5秒を最大2回の期限は独立に維持します。
- S99のtrial確定は同じcheckを必須にします。firewall故障はRO imageの完全性の問題としてmark-goodを拒否します。この失敗だけは自動rebootせずloginまでbootを続け、trialを未確定のまま残します。次回起動時のfallbackは既存A/B契約に従います。DNS・外部server・Internet到達性は条件にせず、正常なoffline imageは確定できます。

## 今後の通信試験

- loopbackと確立済み通信だけで足りるとはしません。DHCPv4/v6、ARP、IPv6のRA/ND、ICMP/ICMPv6の到達不能・Packet Too Big等について、使う機能に必要な方向・interface・範囲を試験します。IPv6を無効化して未確認を隠しません。
- output acceptは利用者の固定方針です。侵害済みprocessの外向き通信を制限しないため、専用serviceのUID・LSM・socket制限等と区別します。
- nftablesのIP/port許可だけでGitHubのdomainやReleaseの真正性を認証できません。CDNの可変IP、redirect、DNS、TLSの名前検証とsigned metadataを別々に扱います。TLS検証を省略してIP固定を安全性の代替にしません。
- hotplug後のinterface名にも適用されるpolicy、同時に動くwired/wireless、USB gadget、bridge・転送の有無を試験します。未確認のinterfaceを無制限な例外へ落としません。
- 反映は[nft -fによる一つのtransaction](https://wiki.nftables.org/wiki-nftables/index.php/Atomic_rule_replacement)を基本にし、flushしてから別commandで再設定する空白時間を作りません。syntax check、module・hookの準備、load、実効ruleset確認、負のpacket試験を区別します。syntaxが正しいだけでは稼働の証明になりません。

## 起動と復旧の順序

1. dataを必要な所有者・modeで準備し、正本のpolicyと秘密の設定を識別します。通常userがroot用policyを上書き・隠蔽できる場所から読みません。
2. firewallに必要なkernel機能・moduleとAppArmor等のpolicyを準備します。kernel autoconfigurationや既存initが、先にIP通信を始める経路も調べます。
3. firewallをatomicに読み込み、必須のLSM/profileを確認します。失敗なら対象serviceを起動しません。後からreloadする場合も、失敗時は直前の有効な制限を保ちます。
4. 各daemonの上流の起動契約に合わせ、必要なFD・初期権限を取得し、専用user・capability・syscall・file制限へ移行します。policyを読んだroot起動scriptと、実際に隔離されたdaemonを区別します。
5. link、無線認証、IP、DNS、時刻、HTTPSの状態を別々に記録します。supplicantがL2認証を開始する時点とIP通信開始を区別し、firewallで全無線入力を遮断したとは書きません。
6. crash、restart、suspend、link変更、hotplug、A/B再起動後も同じ条件を満たします。policyを外して通信を続けるfallbackは作りません。

AppArmorを使う案は、固定CI kernelにある機能を再利用できる候補です。ただしprofile attachment、exec遷移、interpreter、可変etc、device ioctl、子process、policy更新を含む費用を見積もります。SELinuxを恒久的に劣る候補と扱うのではなく、固定構成との差と既存policy・保守体制で比較します。AppArmorとLandlock等を重ねる場合も、各層の拒否試験が必要です。

## DNS・時刻・更新の認可

HTTPS更新のgroup順はRAUC streamingの各curl handleへ限定して指定する。
SecP384r1MLKEM1024、X25519MLKEM768、P-384、X25519、P-256の順で、
system全体のGroups、SECLEVEL=2、CA・名前・時刻の検証は変更しない。
[方式比較](../component-options/rauc-tls-groups.md)と
[接続試験](../../experiments/2026-12-08-rauc-tls-groups.md)を参照する。
DNSはUnboundの専用UIDとbind capability、NTSは別UIDとseccompで分けるが、filesystem sandboxの完了を意味しない。

DNSの暗号化と悪性domainのfilter、DNSSEC、TLSでのserver認証、署名metadataは別の保証です。単一の公開resolverを使うだけで安全性が完成したとはしません。DoTの平文fallbackを禁止する設定を上流文書で確認し、packetで検証します。特定の`do-udp`設定だけを、全ての平文上流通信を止める根拠にしません。

TLSとmetadata期限には時刻の問題があり、NTSにも初期TLS接続時の扱いがあります。RTC、前回の信頼時刻、初回設定、極端な過去・未来、切断時の挙動を設計し、証明書検証無効化を常用の回避策にしません。raw Ed25519署名の数学的検証自体に壁時計が必要なわけではなく、TLS・期限・運用判断と分けます。

GitHub Releasesは更新候補を見つける入口であり、API応答・asset名・tag・download URLだけでは更新を許可しません。現行はtag指定の公開HTTPS assetだけを受け付け、RAUCのCMS署名・compatible・署名済みimage size/checksum・版下限を検査します。TLS CA、HTTPS限定redirect、retryと時間上限、2回の同意、中断制御も実装済みです。[更新入口の契約と試験範囲](../../design/rauc-update-entry.md)を参照してください。[TUF/Uptane等](../alternatives/update-metadata.md)のmetadata期限・鍵更新/失効を含む運用全体が実装済みという意味ではありません。

## 認証情報とオフライン利用

接続profile、PSK、API資格情報、時刻・更新状態を全serviceで共有しません。root専用や専用userのmodeを定め、process引数・環境・log・diagnostic出力へ秘密を出さない手順を設けます。公開Releaseを読むだけなら、端末へGitHubのwrite tokenや署名秘密鍵を配りません。

製品の必須security policyが稼働することと、インターネットに到達できることは別です。A/Bのhealthへ外部server到達を無条件に必須化すると、正しいimageもオフラインで確定できなくなります。ローカルで確認できるpolicy・serviceの状態と、外部接続の劣化表示・再試行を分けて設計します。
