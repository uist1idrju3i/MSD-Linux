# 利用者が決めた製品の方針

利用者がチャットで決めた方針の記録。実装済みかどうかを「状態」に書く。設計の詳細は各リンク先。

## DNS段2のprovider切替（2026-12-09）

状態: [PR #366](https://github.com/uist1idrju3i/MSD-Linux/pull/366)で実装・QEMU A/B確認済み。根拠は[controller](../../package/msd-dns/launch.c)と下記実験。段3のRFC 5011追跡は未実装・作業中断中で、checkpoint保存も現行機能に含めない。

Quad9 853、同じ4 IPの8853、Cloudflare security 853の排他的な3 profileを使う。
全addressの約10秒の到達不能、証明書・hostnameの検証失敗、既知名の連続2回のREFUSEDで次へ移る。
個別のNXDOMAIN・SERVFAIL・DNSSEC bogusでは移らない。
上位への復帰は30秒以上の間隔で連続3回の正常応答を条件とする。
切替はroot管理のRAM fileをatomic置換し、Unboundを再起動してcacheを捨てる。
probeはUID/GID 205・capabilityなし。同じCA・TLS 1.3最低版・group条件を使う。
全停止時のunavailableとCloudflare選択時のprovider表示は英日併記し、永続writeは足さない。
設計は[DNS契約](network.md)、受入結果と未確認は[段2の実験](../experiments/2026-12-09-dns-stage2.md)へ分ける。

## kernelの診断入口とtmpfs（2026-12-09）

状態: [PR #365](https://github.com/uist1idrju3i/MSD-Linux/pull/365)で実装済み。[fragment](../../board/cardputerzero/linux.fragment)の最終config・QEMU fresh A/B・GPIO6を確認。実機は未確認。

利用者はDEVMEM=n、DEBUG_FS_DISALLOW_MOUNT=y、BPF_SYSCALL=n、
MAGIC_SYSRQ_SERIAL=n、MAGIC_SYSRQ_DEFAULT_ENABLE=0x20を承認した。
MAGIC_SYSRQ=yを保持し、powerfailのkernel内handle_sysrq('u')が使うremount bitを残す。
/tmpと/dev/shmはnosuid,nodev,noexecにする。
AppArmor・Landlockの状態と/data・/runのexecは変えない。
[製品契約](kernel-security.md)、[採用表](../research/component-options/kernel-hardening-decisions.csv)、
[実験記録](../experiments/2026-12-09-kernel-hardening.md)で入力と確認範囲を分ける。

## P1 networkの段階実装と追加決定（2026-12-08）

状態: [#360](https://github.com/uist1idrju3i/MSD-Linux/pull/360)のUID 202/203・RAM設定、[#361](https://github.com/uist1idrju3i/MSD-Linux/pull/361)のNTS UID 204、[#362](https://github.com/uist1idrju3i/MSD-Linux/pull/362)のHTTPS同期gateは実装済み。下記のstage 1は当時の範囲。現在のDNSは段1/2実装済みで、Wi-Fi接続・address管理の段階2と資格情報UIの段階3は未完。根拠は[network launcher](../../package/msd-network/launch.c)、[NTS launcher](../../package/msd-time/launch.c)、[更新入口](rauc-update-entry.md)と下記実験。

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

状態: [PR #359](https://github.com/uist1idrju3i/MSD-Linux/pull/359)で専用UID 201を実装・QEMU確認済み。[user定義](../../board/cardputerzero/users.txt)と下記実験が根拠。完全path隔離は未実装。

利用者はR04の第一段階として方針Bを選んだ。HTTPS/NBD childは共有nobodyでなく、固定UID/GID 201の`msd-fetch`を使う。
password locked、login shellなし、home作成なし、追加groupなしとする。RAUC標準のgroup/UID dropとNoNewPrivsを使い、別downloaderやstagingは追加しない。

受入れは、標準data treeへの書込み、private data・鍵・RAUC stateの読取り、block deviceのopen、RAUC keyring/configの書込みを拒否すること。
`/data`の一覧とworld-readable fileの読取りは残る。完全なpath隔離はR08へ分ける。
Landlockはkernelで有効だがpolicy適用は未実装であり、小さいRAUC child patch又はmount namespaceを候補にする。
`/data` rootの権限は変更しない。boot時の永続writeを追加せず、TLS検証と既存transport上限も維持する。
状態は[権限境界](../research/security/privileges.md)と[実験記録](../experiments/2026-12-08-r04-fetch-user.md)で追跡する。

## 通信前firewallの決定（2026-12-08）

状態: [PR #358](https://github.com/uist1idrju3i/MSD-Linux/pull/358)で実装・QEMU確認済み。根拠は[S35](../../board/cardputerzero/rootfs-overlay/etc/init.d/S35nftables)と下表の実験。実機・将来のreloadは別確認。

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

認証の状態: [#355](https://github.com/uist1idrju3i/MSD-Linux/pull/355)で製品へ接続済み。[helper](../../package/msd-data-unlock/auth-main.c)と[passwd・recoveryのQEMU記録](../experiments/2026-12-08-auth-password-recovery.md)が根拠。実機は未確認。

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

## これまでの決定と状態

下表には履歴も含む。上記の置換対象以外の決定は各行の状態で判断する。

| 決めた日 | 方針 | 状態 | 関連 |
|---|---|---|---|
| 2026-11-23 | OpenSSL設定はC1（TLS最低版1.2・SECLEVEL=2）を採用し、C2のAEAD限定は採用しない。既存CA/CSR節、DEFAULT groups、ML-KEMを保持する。 | post-build処理とhostの外部接続確認を実装。製品build・A/B起動はCI、実機とCA配布・初期時刻は別途確認 | [採用設定](../research/component-options/openssl-minimal-runtime.md)、[接続記録](../experiments/2026-11-23-openssl-c1.md) |
| 2026-11-23 | RAUC 1.15.2、GitHub Releasesのfull verity bundleとstreaming/adaptive、tryboot custom backendへの導入計画を承認。slot・health確定・橋渡し・後続PR②〜⑦の受入条件を固定する。署名時刻での証明書評価、署名済み内部版と永続下限、offline CAの手動発行とrelease鍵のSecret運用も採用する。 | 実装済み（実機は未確認）。PKI・期限通知・唯一writer・HTTPS入口を導入。Releases探索、全量/adaptive比較、鍵失効運用等の残件はR09/R10/R11/R37で管理 | [導入契約](rauc-update-contract.md)、[全option](../research/component-options/rauc.md) |
| 2026-11-13 | seedrngのseedを永続保存せず、起動・停止時を含め`/data/seedrng`へ書き込みません。内蔵hwrng（`CONFIG_HW_RANDOM_BCM2835=y`）とjitterに依存する方針です。seed保存のための定期的なSD書き込みと、暗号化されていない`/data`へのseed残存を避けます。一方、hwrngが弱い場合に保存seedのbackupがありません。 | seed保存経路の削除を実装、crng時刻はQEMUで採取。実機の時刻・品質、jitterの供給経路と起動時の保証は未確認。既存SDの古いseedは自動消去しない | [書き込みの台帳](write-policy.md)、[実装とQEMU記録](../experiments/2026-11-13-seedrng-zram.md) |
| 2026-11-13 | 初回起動からzram swapを使い、login prompt表示後にbackgroundで有効化します。容量はRAMの約50%、圧縮はzstdまたはlzo-rleを候補とします。built-in（`CONFIG_ZRAM=y`）を方針とし、現行の`=m`との差を測ります。圧縮のCPU負荷、小さいmetadata用RAM、早いOOMの代わりにthrashする可能性を受け入れます。 | built-in・zstd優先・遅延有効化を実装。QEMUでboot・swap負荷を確認。`=y`対`=m`の単独比較、実機の速度・thrashは未実施 | [書き込みの台帳](write-policy.md)、[今回のQEMU記録](../experiments/2026-11-13-seedrng-zram.md)、[過去のQEMU実験](../experiments/2026-10-21-qemu-zram.md) |
| 2026-11-13 | `/data`のrw・journal・commit方針は、S03 ext4書き込み・電断、S4 fs-compare、rootfs-stay-ro、GPIO6 powerfailの既存実験から判断します。実機の耐電断性を優先する従来方針は維持し、追加実験を計画します。 | 具体的な設定値は未決定。既存結果の適用範囲の整理と追加実験待ち。現行mountは変更しない | [既存証拠と追加計画](write-policy.md#dataのmount方針を決めるための資料と追加計画) |
| 2026-11-13 | Wi-Fiではlegacy EAP（MSCHAPv2等）とTLS-PSKの互換性を維持しません。対応するOpenSSL機能を削減候補にします。WPAのPSKとTLS-PSKは区別します。 | 方針決定済み、削減・接続確認は未実施 | [OpenSSL最小化](../research/component-options/openssl-minimal.md)、[ネットワーク比較](../research/alternatives/network.md) |
| 2026-11-13 | RAUCのような標準更新frameworkへ移り、公開の`msd-update`を廃止します。ただしRAUCとSWUpdateの比較完了後に移行先を決めます。それまではOpenSSLのCMSを残し、CLIも`msd-update`が存在する間は維持します。移行後に`no-apps`を再検討します。 | 実装済み（実機は未確認）。比較後にRAUCへ移行し旧writerを撤去。CLIの恒久利用は未決定で、現行consumerを調べてno-appsを再検討する | [導入契約](rauc-update-contract.md)、[OpenSSL最小化](../research/component-options/openssl-minimal.md) |
| 2026-11-13 | 機器の速度を容量より優先し、速度のためにrootfsが大きくなることを許容します。OpenSSLのasmを維持します。boot時間への影響は小さい見込みですが、測定で確かめます。 | 方針決定済み。asmは現行でも使用。容量・実機速度・boot時間への影響は未測定 | [OpenSSLの測定方針](../research/component-options/openssl-minimal.md#実験と残る判断) |
| 2026-11-13 | OpenSSLのDEFAULT groupsとML-KEMを維持します。ML-DSA／SLH-DSAを削除するかは署名移行の計画時に決めます。 | 決定（利用者、19:52 JST）。既存設定を維持。後日のML-DSA-87移行計画はR10/R41へ接続。実機速度と将来consumerの互換性は未確認 | [移行計画](rauc-update-contract.md#将来計画-ml-dsa-87への移行)、[PQC判断資料](../research/component-options/openssl-pqc-groups.md)、[実験](../experiments/2026-11-13-pqc-groups.md) |
| 2026-11-13 | Cloudflare Web Analyticsを有効のまま維持します。公式資料で同一origin送信が可能と分かったため、CSPのconnect-srcへselfを追加します。 | 決定。production取得時はbeacon注入・実送信を観測せず。新CSPのproduction配信は未確認 | [サイト調査](../research/presentation/site-html-css.md)、[production取得記録](../experiments/2026-11-13-cloudflare-analytics.md) |
| 2026-11-13 | legal-infoは選択肢Aの補足資料collectorを採用します。固定Buildroot sourceと外部treeの対応、Bootlinのlicense原文とsource・patchへの参照を補足し、原警告を保持します。警告ゼロや完全な対応sourceの収集・配布許諾確認を主張しません。全source収集の選択肢Bは今回の範囲にしません。 | collectorを実装し実legal-infoで照合。Buildroot source未保存・Bootlin license file未定義の警告は保持。外部tree全体とBootlin source・patch等は未収集 | [SBOMとlegal-infoの確認範囲](../research/operations/sbom-coverage.md)、[実験](../experiments/2026-11-13-legal-info-supplement.md) |
| 2026-11-12 | Buildroot 2026.08.xを維持し、host/targetのOpenSSLを外部treeで3.5.9 LTS（保守期限2030-04-08）に固定します。2026.11.x、その後2027.02 LTSへの更新は後日行います。12月1日予定の3.5.10は別作業とし、11月10日のadvisory修正は自前backportしません。 | 外部overrideと週次監視を実装。検証範囲は実験記録に記載。基盤更新と3.5.10は未実施 | [保守判断](../research/dependencies/openssl-maintenance.md)、[実験記録](../experiments/2026-11-12-openssl-3.5-lts.md) |
| 2026-11-03 | RAUCまたはSWUpdateへ移行した後は、公開の`msd-update` commandを残さず、bundleの検証とslotへの書き込みをframeworkに任せます。 | 実装済み（実機は未確認）。RAUCへ移行し、旧commandを撤去 | [導入契約](rauc-update-contract.md) |
| 2026-11-03 | framework移行後の更新処理と暗号実装にはOpenSSLを使います。 | 実装済み（実機は未確認）。RAUCのCMS/TLSにOpenSSLを使用 | [更新frameworkと暗号libraryのbuild option](../research/alternatives/update-build-options.md) |
| 2026-11-03 | 配信先はGitHub Releasesを候補とし、IPFSは今回のPoCに含めません。 | 調査済み | [更新経路と差分配信](../research/alternatives/update-delivery.md) |
| 2026-11-03 | 更新経路は4つです。P1は端末から差分を取得し、P2は端末から全体を取得します。P3は別端末が更新fileを`/data`の決まったdirectoryに置き、端末が読みます。P4は別端末からimage全体を書き直します。 | local file/HTTPS URL入口を実装。Releases探索client、全量/adaptive比較、実機の各経路は未確認 | [更新入口](rauc-update-entry.md)、[残件R09/R37](../research/pending-work.csv) |
| 2026-11-03 | 起動時の表示とos-releaseに、版、commit時刻（JST）、commit IDを表示します。例：`MSD/Linux v0.1.0-rc.1 (2026-11-03 21:34:56 JST, commit 1234567)`。tagのないbuildは`unreleased`、dirtyなbuildは`-dirty`を付けます。 | 実装済み（PR #209）。fs-compare runのQEMU serial logでlogin前の表示を確認済み。観測したのはdirtyな開発buildで、tag付きrelease build（`vX.Y.Z` / `-rc.N`）の表示は未確認 | [版情報の生成](../../board/cardputerzero/tools/write-version-info.sh)、下記の保存済み証拠 |
| 2026-11-03 | `/data`のfilesystem候補としてext4、F2FS、Btrfs（dataのDUPとchecksumの種類を含む）、LUKS2、dm-integrityを電源断・破損試験で比べ、最終判断は利用者が行います。Btrfsのdata checksumによる破損検出を重視します。 | 後日のLUKS2+Btrfs採用は実装済み（実機は未確認）。全option・電断の比較完了とはしない | [filesystem optionの比較](../research/storage/filesystem-options.md) |
| 2026-11-04 | `/data`は頻繁に書き換えないため、速さより電源断への強さを優先します。同期書き込みなど遅い設定も候補から外さず、書き込み量を測って判断します。 | 比較の基準に反映済み | [filesystem optionの比較](../research/storage/filesystem-options.md) |
| 2026-11-03 | 操作していない時やprogressを表示していない時は永続storageに書き込みません。2秒以上かかり得る処理ではprogressと中断可否を表示します。画面の文言は英語・日本語を併記します。 | 規則は制定済み（AGENTS.md §10）。現行の未対応箇所は台帳に記録 | [書き込みの台帳](write-policy.md) |
| 2026-11-03 | 文書とユーザーズマニュアルは日本語だけにし、英語版は作りません。 | 規則は制定済み（AGENTS.md §2） | [AGENTS.md](../../AGENTS.md) |
| 2026-11-03 | `/data`は初回起動から暗号化する方向で設計します。鍵は端末ごとに作り、build時に共通鍵を作りません。既定passwordの間も起動を止めません。passwordまたはPINを設定する時は、既定でvolume keyを替え、替えないoptionも用意します。解錠方式はpasswordなし・PIN・passwordから利用者が選びます。 | 履歴。2026-11-26の上記決定で置換。旧方針は未実装のまま廃止 | [現行設計](data-unlock.md) |
| 2026-11-03 | 一般userの初期名は`muromi`、UID/GIDは1000、homeは`/data/home/muromi`にします。 | 製品は未実装。承認済みの詳細をR02の設計に記録しPR2で実装する | [R02の設計](r02-login.md) |
| 2026-11-03 | Wi-Fi、`/data`暗号化、boot image検証などを行う対話型toolをRubyまたはmrubyで作ります。画面は英語・日本語を併記します。かなだけの日本語表示案とfbcon、fbterm、kmsconなどを比べます。 | 計画のみ。R45でruntime・font/console選定と段階実装を管理。かなだけの案は未確定 | [残件R45](../research/pending-work.csv)、[フォントとコンソールの調査](../research/presentation/fonts.md) |
| 2026-11-03 | timezoneの既定値はAsia/Tokyoにする方向です。`timedatectl`は導入しません。 | 2026-11-12にtzdataのasiaと既定localtimeを実装。QEMUのdateはJST +0900。RTC・NTP・実機は未確認 | [CardputerZeroのdefconfig](../../configs/msd_cardputerzero_defconfig)、[採用範囲](../research/component-options/timezone.md)、[実験](../experiments/2026-11-12-write-inventory.md) |
| 2026-11-03 | 部品を採用する前に代替品、build option、実行時の設定項目を調べます。更新時には新機能、新しいoption、既定値の変更を検討します。 | 規則は制定済み（PR #212） | [component-optionsスキル](../../.agents/skills/component-options/SKILL.md) |
| 2026-11-12 | Wi-Fiにはwpa_supplicant（OpenSSL）+ dhcpcdを使い、udhcpcとの比較は残します。iwdは不採用とします。主な利点だったOpenSSLの回避はOpenSSL採用後の利点にならず、SAE/EAPの処理に使うELL TLSは第2の暗号・TLS実装になります。実行時D-Busとkernel暗号APIの設定（DES/MD5/SHA1等）も必要で、内蔵DHCPを使ってもDNS処理は別途必要です。 | 方針決定済み、実装・実機確認は未実施 | [ネットワークの比較と計画](../research/alternatives/network.md)、[iwdの暗号と実行時依存](../research/alternatives/update-build-options.md#iwdの暗号と実行時依存) |
| 2026-11-15 | rootはSquashFS + zstd + dm-verity(crc32c) + FECにします。破損検出時はA/Bブートの仕組みを使って切り戻せるようにします。crc32cは誤り検出のみで改ざん耐性を持たない点、veritysetupがuserspaceでcrc32cを拒否し自前のhash tree・FEC生成が必要な点を確認済み | 方針決定済み、設計調査・測定計画は作成済み。実装・実機確認は未実施 | [rootfs完全性設計](../research/storage/rootfs-squashfs-verity-fec-design.md) |
| 2026-11-15 | dataはLUKS + btrfs（metadataもdataもdup）にします。checksumはxxhash64、zstd透過圧縮も使います。dup dataの容量倍率、LUKS integrity無しの確定、keyfile保管場所、compress-forceの採否は利用者確認点として残します | 実装済み（実機は未確認）。後日の11/26決定でPIN/recoveryと鍵保管等を具体化。全optionの最適値決定とはしない | [現行設計](data-unlock.md)、[data LUKS+btrfs設計](../research/storage/data-luks-btrfs-design.md) |
| 2026-11-15 | SquashFS、zstd（zram/zswap含む）、dm-verity、LUKS、btrfsの全optionを測定します。 | B1〜B3の限定条件は既測定。全option・B4〜B7・実機測定は未完了。製品移行完了ではない | [全token分類](../research/storage/storage-option-coverage.md)、[B1](../../docs/experiments/2026-11-15-mksquashfs-matrix.md)、[B2](../../docs/experiments/2026-11-15-squashfs-boot-read-bench.md)、[B3](../../docs/experiments/2026-11-15-dm-verity-fec-corruption.md) |

版表示の証拠は、orphan branch `data/fs-compare-experiments` のcommit `586d7e49a17fa3df8ce769c6c60404c5c5ffc1c2` にある [fs-compare/phase2-j8-check.tar.zst](https://github.com/uist1idrju3i/MSD-Linux/blob/586d7e49a17fa3df8ce769c6c60404c5c5ffc1c2/fs-compare/phase2-j8-check.tar.zst) に保存されています。archive内の `phase2-j8-check-T4-sync-P010-r1-1794370142/qemu.log` に次の表示があり、`msd login:` より前に出ています。

```text
MSD/Linux unreleased (2026-11-11 09:40:04 JST, commit a84b12a-dirty)
```
