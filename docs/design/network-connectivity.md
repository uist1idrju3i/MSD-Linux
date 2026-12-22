# Wi-Fi接続と有線・無線の切替

[元の文書](network.md)へ戻る。

Wi-Fiの接続・保存と、有線を優先するときの切替条件を記載します。DNS、firewall、書込みの契約は元の文書を参照してください。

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
併用の導入時はWi-Fiの省電力、roaming、画面の省電力を変更しなかった。Bluetoothは後に[初期リリースから除外](../experiments/2026-12-22-t79-no-bluetooth.md)した。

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
