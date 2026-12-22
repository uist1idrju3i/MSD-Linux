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

[この節の本文](network-startup.md#network開始のgate契約)へ移しました。

- <a name="p1-stage-1の起動経路"></a>[P1 stage 1の起動経路](network-startup.md#p1-stage-1の起動経路)
- <a name="rfc-5011のcheckpoint"></a>[RFC 5011のcheckpoint](network-startup.md#rfc-5011のcheckpoint)

## 今後の通信試験

[この節の本文](network-startup.md#今後の通信試験)へ移しました。

## 起動と復旧の順序

[この節の本文](network-startup.md#起動と復旧の順序)へ移しました。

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
