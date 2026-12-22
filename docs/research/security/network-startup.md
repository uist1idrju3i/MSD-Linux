# 通信開始の検査と起動・復旧の順序

[元の文書](network.md)へ戻る。

通信を許可する条件と、条件を満たせないときの挙動を扱います。適用範囲と基本方針は元の文書を参照してください。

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
監視親は[Task 70](../../experiments/2026-12-22-t70-firewall-monitor-pidfd.md)で子の終了待ちを50 msごとの確認からpidfdとppollに変更した。監視全体の定期処理をなくしたわけではなく、実機の消費電力は未確認。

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
[Task 68のWPA2再試験](../../experiments/2026-12-22-t68-wpa2-control.md)では並行6試行のうち2試行でfirewall検査後にAPを発見できなかった。原因は未特定で、製品の期限は変更しなかった。
TTY・権限・失敗分類・address条件は[network契約](../../design/network.md#wi-fi接続管理p1段階2)と
[実験記録](../../experiments/2026-12-14-p1-msd-wifi.md)を参照する。
dhcpcdはv4/v6とRAを担当し、DB・lease・DUID・pidは`/run/msd-network`へ置く。
stage 1のSLAAC hwaddrをprivate temporaryへ変更する。DUID-LLは維持する。
privacyのsecretもDBDIRの/run/msd-network/dhcpcd/dbだけに置き、永続保存しない。
DHCPの不要optionは設定で除外する。[採否と検査の限界](../component-options/dhcp-limits.md)を参照する。
MTUの範囲検査は利用者判断で廃止した。後続の変更で[有線とWi-Fiの併用](../../design/network-connectivity.md#有線とwi-fiの併用)を実装した。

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
