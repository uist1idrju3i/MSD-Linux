# 利用者が決めた製品の方針

利用者がチャットで決めた方針の記録。実装済みかどうかを「状態」に書く。設計の詳細は各リンク先。

## 有線とWi-Fiを併用する方針（2026-12-15）

利用者は、有線とWi-Fiの両方を接続し、metricで使い分ける方式への変更を決めた。
状態: このbranchで製品実装を変更し、[受入れ記録](../experiments/2026-12-15-dual-network-product.md)で検証する。
有線100・Wi-Fi 600のmetricを使い、有線readyでもWi-Fiを止めない。
#379で採用した有線待機からの変更であり、connect・retry・保存設定の復元も待機させない。
gatewayだけの不通には対応せず、定期的な到達性検査を加えない。
切替時に既存TCP接続が切れることは許容する。
Wi-Fiの省電力とroaming、Bluetoothの利用、画面の省電力設定は維持する。
disconnect/forgetによる同一起動中の抑止、generation照合、3試行・300秒、
firewallとmonitorのfail-closed、通常動作のwrite 0は変更しない。

## Wi-Fi保存の5つの判断（2026-12-15）

利用者は段階3の設計調査の推奨案をすべて承認した。

1. SSIDと元のpasswordを1件保存し、SAEを維持する。PSKはRAMで導出する。
2. 保存fileはroot:rootの0600、directoryは0700。UID 202へ読取り権限を広げない。
3. `msd-wifi save`を既定Nの確認付きにし、保存を解錠後の自動接続への同意とする。当時の有線優先は上の併用方針へ変更し、firewall gateは維持する。
4. 同じ起動中のdisconnect/forget後は再読込みしない。`forget --saved`だけを確認付きの永続削除にする。
5. 削除はLUKS2を前提にした論理削除とし、物理消去を保証しない。保存・削除のBtrfs同期はprogress窓内に収め、操作後のwrite 0を測る。

実装とhost・QEMUの条件を確認済み。実機・SD・表示は未確認。
[設計](network.md#wi-fiの明示保存p1段階3)と
[追加受入れ](../experiments/2026-12-15-p1-wifi-persist-acceptance.md)を参照する。

## 有線優先とWi-Fi待機（2026-12-14）

以下は#379当時の決定と検証である。待機方式は上の2026-12-15の併用方針で置き換えた。

利用者は、有線のcarrierと使用可能なaddressでreadyを判定する方式を承認した。
抜去・carrier downの追加猶予は0秒。有線にdefault routeがなくてもWi-Fiを停止する。
有線ready中のconnect/retryは非0で拒否し、RAM profileを変えない。
自動復帰は有線優先で中断した接続だけに限り、手動disconnect/forgetを尊重する。
利用者の判断（#379）によりdisconnectもRAMのprofileとsecretを消去する。
状態は実装済み。disconnect後のretryにはprofileがないため、connectで資格情報を入れ直す。
切替中の送信はsupplicant停止まで許容し、その時間差をQEMUで記録する。
statusと復帰失敗時の案内は英日併記とする。
この段階の状態・切替logはRAMだけで、資格情報の永続保存は段階3へ分ける。
状態は実装済み。QEMUではUSBのauthorizedによる5回の切断・復帰、
手動停止の尊重、故障停止と操作全体のwrite増分0を確認した。
carrierだけの喪失と実USB adapterの抜線は実機での確認項目に残す。
実装・検証の範囲は[network設計](network.md#有線優先とwi-fiの待機)と
[実験記録](../experiments/2026-12-14-p1-wired-priority.md)を参照する。

## DHCPのMTU検査の廃止（2026-12-14）

利用者の判断で、1280〜1500 bytesに制限するMTU検査を廃止した。
悪意のあるDHCPはgatewayを偽るだけでも通信を止められるため、MTUだけを検査しても安全性はほとんど上がらない。
DHCPのMTUはdhcpcd 10.5.2の既定処理を使い、68未満は68へ丸める。
IPv6の1280未満のMTUは上流とkernelの処理に委ねる。
address・route・gateway・prefixも設定で制限できる範囲だけとし、patchや検査processを追加しない。
DNS・domain・search・hostname・NTP等を使わないこと、privacy address、RAMだけの状態管理は維持する。
状態と検証範囲は[option表](../research/component-options/dhcp-limits.md)と
[実験記録](../experiments/2026-12-14-p1-dhcp-limits.md)へ分ける。

## DNS段3のRFC 5011（2026-12-09）

Unboundは/runだけで自動追跡し、更新の同意後のprogress窓でroot helperが/dataへcheckpointする。
不正checkpointは保持し、同梱DSへ戻す。同梱DSに暗号学的に一致するKSKを含む状態だけを採用する。
REVOKED状態も認めるが、全基準鍵を失った後継状態は受け入れず、署名済みRAUCによる基準鍵更新に委ねる。
probe管理時刻だけの差は無視し、鍵集合・state・count・lastchangeの差では状態全体を原子的に保存する。
このbranchでは段階3を実装済み。[最終受入れ](../experiments/2026-12-13-dns-stage3-timefix.md)はfresh A/B各3回と再起動採用が成功した。
初回QEMU失敗1件は原因不明として[当時の実験](../experiments/2026-12-09-dns-stage3.md)に残す。
設計は[DNS契約](network.md)、main反映・実機・長期追跡などの残件は[実装状態](product-implementation-status.md#dns段3のrfc-50112026-12-09)で管理する。

[実装状態](product-implementation-status.md)と[過去の決定・状態](product-decision-history.md)を別頁へ分けました。承認記録と一体の表は、列を分断せず保持します。

## DNS段2のprovider切替（2026-12-09）

[実装状態](product-implementation-status.md#dns段2のprovider切替2026-12-09)。

Quad9 853、同じ4 IPの8853、Cloudflare security 853の排他的な3 profileを使う。
全addressの約10秒の到達不能、証明書・hostnameの検証失敗、既知名の連続2回のREFUSEDで次へ移る。
個別のNXDOMAIN・SERVFAIL・DNSSEC bogusでは移らない。
上位への復帰は30秒以上の間隔で連続3回の正常応答を条件とする。
切替はroot管理のRAM fileをatomic置換し、Unboundを再起動してcacheを捨てる。
probeはUID/GID 205・capabilityなし。同じCA・TLS 1.3最低版・group条件を使う。
全停止時のunavailableとCloudflare選択時のprovider表示は英日併記し、永続writeは足さない。
設計は[DNS契約](network.md)、受入結果と未確認は[段2の実験](../experiments/2026-12-09-dns-stage2.md)へ分ける。

## kernelの診断入口とtmpfs（2026-12-09）

[実装状態](product-implementation-status.md#kernelの診断入口とtmpfs2026-12-09)。

利用者はDEVMEM=n、DEBUG_FS_DISALLOW_MOUNT=y、BPF_SYSCALL=n、
MAGIC_SYSRQ_SERIAL=n、MAGIC_SYSRQ_DEFAULT_ENABLE=0x20を承認した。
MAGIC_SYSRQ=yを保持し、powerfailのkernel内handle_sysrq('u')が使うremount bitを残す。
/tmpと/dev/shmはnosuid,nodev,noexecにする。
AppArmor・Landlockの状態と/data・/runのexecは変えない。
[製品契約](kernel-security.md)、[採用表](../research/component-options/kernel-hardening-decisions.csv)、
[実験記録](../experiments/2026-12-09-kernel-hardening.md)で入力と確認範囲を分ける。

## P1 networkの段階実装と追加決定（2026-12-08）

[実装状態](product-implementation-status.md#p1-networkの段階実装と追加決定2026-12-08)。

DNSの追加決定は[resolver契約](network.md)を優先する。
Unbound 1.26.2、自前DNSSEC、DoTのみ、Quad9からCloudflare securityへの順序、
cacheを捨てる再起動、全address約10秒到達不能又は証明書失敗での切替、
30秒ごとの連続成功によるQuad9復帰を採る。段1はQuad9 853だけで、切替は段2。
署名skewは既定、serve-expiredはno、DSA/GOSTなし、chrootなし、UID 205へ事前降格しbind capabilityだけ。
自動anchor追跡はRAM、checkpointは操作中だけとし、段3まで静的DSを使う。

| 主題 | 決定・今回の範囲 |
|---|---|
| Wi-Fi・IP | 既決定のwpa_supplicant（OpenSSL）とdhcpcdをstage 1で組み込む。空のRAM設定で待機し、資格情報を保存せずAPへ接続しない。専用UID、capability制限、firewall gateとseccompを使う |
| DNS | glibcはloopbackのUnboundだけを使う。DHCP/RA DNS・domain/searchは解決に使わない。段1はQuad9 853だけへのDoTとlocal DNSSEC |
| 資格情報 | 利用者が明示的に「保存」を選んだ時だけ`/data/etc/msd-network/`へ保存する。root所有、directory 0700・file 0600、schemaで項目を限定しatomic writeを行う。実装はstage 3であり、今回のstage 1は/dataを書かない |
| NTS quorum | NTPsec 1.2.6を使い、Cloudflare・Netnod・PTB・TimeNLの4運用者のうち3者を要求する。全peerでNTSを使い、平文fallbackをしない |
| RTC不正時 | 利用者が概略時刻を設定する。平文NTP fallbackと証明書時刻検証の迂回は採らない |
| RTC更新 | NTS同期後にkernel RTC_SYSTOHCの11分modeで書く。I2C registerの更新であり、SDへの定期writeは加えない。実機の保持とVLFは未確認 |

NTS-KEはTLS 1.3以上、指定のhybrid優先groupと製品CAを使う。
不正・不在のRTCでは英語で`sudo date -s`による概略時刻設定を求めて待ち、証明書時刻検証を迂回しない。
RAUC HTTPS installは毎bootのNTS sys同期が成立するまで拒否する。local .raucbは従来どおり扱う。
leap 0/1/2・stratum 1〜15・選択NTS peerを要求し、kernelのSTA_UNSYNC解除はRTCだけの条件とする。
rootが用意したRAM状態を鮮度・所有者・ntpdの生存とともに確認し、通信前に英日表示と終了75で拒否する。
[時刻設計](time-sync.md)、[option採否](../research/component-options/nts-time.md)、
[NTS実験](../experiments/2026-12-08-nts-time-sync.md)で実装と確認範囲を分ける。

[networkの境界](../research/security/network.md)、
[build optionの採否](../research/component-options/network-stage1.md)、
[実験記録](../experiments/2026-12-08-p1-network-privsep.md)で実装と検証範囲を分ける。

## RAUC streamingの専用UID（2026-12-08）

[実装状態](product-implementation-status.md#rauc-streamingの専用uid2026-12-08)。

利用者はR04の第一段階として方針Bを選んだ。HTTPS/NBD childは共有nobodyでなく、固定UID/GID 201の`msd-fetch`を使う。
password locked、login shellなし、home作成なし、追加groupなしとする。RAUC標準のgroup/UID dropとNoNewPrivsを使い、別downloaderやstagingは追加しない。

受入れは、標準data treeへの書込み、private data・鍵・RAUC stateの読取り、block deviceのopen、RAUC keyring/configの書込みを拒否すること。
`/data`の一覧とworld-readable fileの読取りは残る。完全なpath隔離はR08へ分ける。
Landlockはkernelで有効だがpolicy適用は未実装であり、小さいRAUC child patch又はmount namespaceを候補にする。
`/data` rootの権限は変更しない。boot時の永続writeを追加せず、TLS検証と既存transport上限も維持する。
状態は[権限境界](../research/security/privileges.md)と[実験記録](../experiments/2026-12-08-r04-fetch-user.md)で追跡する。

## 通信前firewallの決定（2026-12-08）

[実装状態](product-implementation-status.md#通信前firewallの決定2026-12-08)。

| 判断 | 決定 | 状態 |
|---|---|---|
| 入力・転送・出力 | 受信と転送を既定拒否、送信は無制限。IPv6は維持する | nftablesのinet table、drop/drop/acceptで実装。[採否](../research/component-options/nftables.md) |
| 読込み失敗 | networkだけを開始せず、残りのboot・local login・readyは継続する。将来のnetwork daemonも同じgateを守る | RO ruleset、S35、overlayのS40、RAM markerと実効policyのcheck。[起動契約](../research/security/network.md) |
| A/B確定 | 外部到達性は必須にしない。firewall-load失敗はimageの完全性の問題としてmark-goodを拒否するが、自動rebootせずbootを続ける | S99のtrial healthにcheckを追加し、trial未確定を保つ。他のhealth故障のrebootは変更しない。[試験と未確認](../experiments/2026-12-08-r07-firewall.md) |

## 暗号移行の決定（2026-12-07）

| 判断 | 決定 | 状態 |
|---|---|---|
| Q1: RAUC署名とroot CA | host成立確認後の追加決定: br2-externalにRAUCの署名digest指定patchを置き、root CAとrelease証明書をML-DSA-87で作り直す。CMS content digestはSHA-512とし、P-384は経由しない | [成立確認](../experiments/2026-12-07-mldsa87-host.md)の標準bundle署名失敗は当時の記録として保持。現行は製品patchとhelperのML-DSA-87/CMS SHA-512制限を実装し、本番の公開CA・release証明書を登録済み。[PKI手順](../RAUC-PKI.md)のSecret照合・実機受入れは別確認。旧端末はSD imageを焼き直し、橋渡し経路は作らない |
| Q2: TLS | groupsの優先順をSecP384r1MLKEM1024、X25519MLKEM768とし、古典方式も許す。証明書要件はSECLEVEL=2のまま | [RAUC streamingのcurl handleへ限定して実装](../research/component-options/rauc-tls-groups.md)。古典部分はP-384、X25519、P-256の順。system Groupsやcipherは変えず、全通信でP-384以上を強制する方針にはしない。[確認範囲](../experiments/2026-12-08-rauc-tls-groups.md) |
| Q3: data | LUKSのKDFとBtrfs checksumは変更しない | Argon2idの現行parameterとxxhash64を維持。recovery bit数やpassword hashの追加判断とは分ける |

## 認証の決定と暗号強化の要望（記録: 2026-12-07）

R02の認証方針は承認済み。暗号強化は後日の[Q1〜Q3](../research/security/crypto-strength.md)で具体化した。未判断の追加項目と現行設定の変更を分ける。

[実装状態](product-implementation-status.md#認証の決定と暗号強化の要望記録-2026-12-07)。

| 区分 | 方針・要望 | 状態 | 関連 |
|---|---|---|---|
| 承認済み | 製品のrootを`*`でロックし、通常操作は`muromi`（UID/GID 1000、home `/data/home/muromi`）で行う。初回起動でpasswordを2回入力し、永続化・同期する。管理には固定Buildrootのsudo 1.9.17p2を使う。muromiのpasswordで再認証後は`sudo -i`を含むすべての管理操作を許可し、`NOPASSWD`は使わない。明示的な開発構成と物理操作を伴う復旧は、製品の通常loginから分離する。 | PR2/R03を製品buildへ接続。隔離hostの実setuid、target yescrypt、製品QEMUのuser A/B・restart・sudo再認証・RO mount・初回設定中断を確認。起動後passwd変更とrecovery強制resetも実QEMUで次bootの旧password拒否・新password loginを確認。実機は未確認 | [R02の設計](r02-login.md)、[残件R02/R03](../research/pending-work.csv) |
| 暗号強化の要望と後日の決定 | 署名と暗号をP-384以上にし、可能ならPQCにする。速度とのtrade-offは利用者が判断する。 | Q1は追加決定でbr2-externalのRAUC digest指定patchを採用し、root CAを含めML-DSA-87/CMS SHA-512へ移行済み。P-384を経由せず旧端末はSD焼き直し。Q2は強いhybrid優先と古典fallback・SECLEVEL2維持、Q3はKDF/Btrfs checksum維持。追加の未判断と実装を分ける | [Q1〜Q3・固定版の制限・未判断](../research/security/crypto-strength.md)、[R10/R41](../research/pending-work.csv) |

## 現行のdata暗号化の決定（2026-11-26）

次の決定は下表の2026-11-03のdata暗号化の行を置き換える。旧行は当時の決定として残す。「passwordなし・PIN・passwordから選ぶ」「既定passwordのまま起動を続ける」「PIN設定時に既定でvolume keyを交換する」は現行仕様ではない。

| 決めた日 | 方針 | 状態 | 関連 |
|---|---|---|---|
| 2026-11-29 | RAUC⑤bでローカルfileだけの`msd-rauc-update install`を有効にし、旧msd-update・旧公開鍵・tar生成を同時に撤去する。S98の三者照合、初回の下限init、S99のmark-good後のraiseと必要時のreconcileを接続する。 | 実装済み（実機は未確認）。⑥aでHTTPS入口を追加。dev署名のQEMU受入範囲は別記し、全量/adaptive比較と実機tryboot・電断は未確認。旧版はSD焼き直し | [契約](rauc-update-contract.md)、[受入記録](../experiments/2026-11-29-rauc-writer-switch.md) |
| 2026-11-26 | `/data`はLUKS2+Btrfs、data・metadataともDUP、xxhash64、zstd圧縮。cryptsetup 2.8.9、p7初期512 MiB以上。正式release前なのでext4移行はしない。初回起動でPINを2回入力し、共通の初期PINとpasswordなしを廃止する。 | 実装済み（実機は未確認）。PR Cで起動へ接続 | [現行設計](data-unlock.md)、[起動接続の確認](../experiments/2026-11-28-data-boot-review.md) |
| 2026-11-26 | PINは空白を含む印字可能ASCIIの4〜64文字、1文字ごとに`*`。6文字未満かblocklist一致はoffline総当たりへの弱さを警告するが拒否しない。連続誤入力は1起動10回、counterはRAMだけで再投入時0。10回でslot 0（PIN）だけを消し、slot 1（recovery）を残す案Aを採用する。SD抜取り時にはcounterが効かないリスクを許容する。 | 実装済み（実機は未確認）。NIST全体への適合を主張しない | [入力と復旧・NISTの位置付け](data-unlock.md) |
| 2026-11-26 | 端末が160 bitのrecovery key（base32英数字32文字、4文字×8組）を生成し、SD外への保管を求める。1回入力して照合し、skip時は写し間違いで復旧できない旨の警告後に再確認する。空Enterでrecovery利用の確認、10回誤入力後は自動でrecoveryへ移る。復旧後の新PIN2回入力を必須とする。PIN変更はkeyslotだけを入れ替え、volume key再暗号化は後回しにする。 | 実装済み（実機は未確認）。2026-11-03のvolume key交換方針を置換 | [初期化とPIN再設定](data-unlock.md) |
| 2026-11-26 | early-io gate成功後だけPIN入力・format・解錠へ進む。C helper＋libcryptsetup、pending/ready、初期化限定growを採用する。失敗時はS02で待ち、PIN待ちには期限を設けない。起動中のPIN・recovery画面も承認済みの英語だけの表示例外に含める。 | 実装済み（実機は未確認）。起動後の対話toolの英日併記は変更しない | [現行設計とPR分割](data-unlock.md)、[書込み台帳](write-policy.md) |

## TCPのICMP black hole対策（2026-12-14）

DHCP設定の比較時は`tcp_mtu_probing=0`だった。
その後、利用者の承認でnetwork起動時に1を設定する。永続storageへは保存しない。
ICMP遮断時のTCPの回復を狙う一方、Wi-Fiのpacket損失でもMSSを下げる誤検出を許容する。
小さいsizeが最長10分ほど続く目安は、既定の再探索間隔600秒による。厳密な上限ではない。
他のsysctlは変えず、MTUの検査や上流patchも加えない。
[値の意味と背反](../research/component-options/dhcp-limits.md)、
[0と1の比較条件と結果](../experiments/2026-12-14-p1-tcp-mtu-probing.md)を参照する。

## これまでの決定と状態

[移動先](product-decision-history.md#これまでの決定と状態)。
