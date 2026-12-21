# 処理ごとの権限と可変設定の境界

[入口・基準revision](README.md) / [Linuxの仕組み](principles.md) / [通信](network.md) / [検証](verification.md)

## 現行コードから分かること

現行はBusyBox initが起動するshell scriptを中心に構成されています。RAUC streaming、P1 stage 1のnetwork、NTSを下記の境界へ分離します。他のdaemonの役割分離は設計案です。rootで起動する処理でも、全ての操作がrootを必要とするとは限りません。

秘密入力のecho制御・BusyBoxの修正・sudoとcryptsetup CLIの未修正事項は[監査結果](terminal-input.md)を参照する。

## P1 stage 1: Wi-FiとDHCPの境界

UID/GID 202を`msd-wifi`、203を`dhcpcd`へ予約する。
既存users tableと生成accountとの衝突を検査する。
両者はlocked・`/bin/false`・home作成なし・追加groupなし。
passwdのhome欄は`/`となり、dhcpcdのchroot先も`/`である。
専用の空chrootによるpath隔離は提供しない。dhcpcdの非特権processは上流のRLIMITとseccompも使う。
UID 0のproxyを残すため、root所有data/deviceの完全な拒否とは扱わない。path/device/FDの制限はR08に残る。

| process | 資格情報・権限 |
|---|---|
| supplicant | UID/GID 202、supplementary groups空、ambient/effective/boundingはNET_ADMIN・NET_RAWだけ。NNP=1、seccomp filterあり |
| dhcpcd manager/proxy | rootから起動。bounding/effectiveをNET_ADMIN・NET_RAW・NET_BIND_SERVICE・SETUID・SETGID・SYS_CHROOTへ限定し、NNP=1。privsepのUID 203 processは上流のsetgroups/setgid/setuidでdropする |
| resolver hook | dhcpcdの特権経路から固定binaryを呼ぶ。受信文字列をshellとして実行せず、address・interface名と長さを検査する。全出力は/run内 |

root launcherは固定daemonだけをexecし、引数で別programを選ばせない。
起動環境を消して全継承FDを閉じ、stdinは/dev/null、stdout/stderrはroot所有の固定RAM logへ差し替える。
logは各64 KiBのfile-size limitを持ち、core dumpも禁止する。
SIGXFSZは無視し、上限後のwriteはEFBIGで失敗させてdaemonの終了を防ぐ。
満杯のlogは再起動後も増えず、新しいlog出力を保存できない。回転や永続logは追加しない。
file capabilityは付けず、一般userが実行して追加権限を得る経路を作らない。
管理操作のsudo再認証は維持し、NOPASSWDは追加しない。

製品QEMUのA/B各fresh/restartで上記のUID/GID/groups・capability・NNP・seccompを実測した。
DHCPv4とRA/SLAACの取得、RAM leaseの生成、測定区間のrootfs/data block write増分0も確認した。
条件と旧計測器の失敗は[P1実験記録](../../experiments/2026-12-08-p1-network-privsep.md)に分けて残す。

**NET_ADMINだけならnftablesを変更できる。**
今回の小さいfilterはsocket/socketpairのAF_NETLINK＋NETLINK_NETFILTERをEPERMにする。
io_uring_setupも拒否し、別ABIは拒否する。exec/fork後もfilterは継承される。
NETLINK_ROUTEとNETLINK_GENERICは残し、dhcpcdとnl80211の必要経路を維持する。
Landlockのfilesystem/TCP制御ではnetlinkのprotocolを選別できず、この代替にはならない。

これは完全なnetwork/path sandboxではない。NET_ADMINのroute/link・interface名の変更、NET_RAWのL2アクセス、
許可済みsocket、特権processから後で渡されるFDを全て仲介する仕組みではない。
filesystemのLandlock/mount namespace、より狭いsyscall面、daemon内部の再接続gateはR08/R06に残す。
このfilterだけでfirewallを迂回できないとは扱わない。
brokerは追加しない。[試験](../../experiments/2026-12-08-p1-network-privsep.md)でcapability・NNPと拒否を区別する。

## R04の第一段階: RAUC streamingの専用UID

[users table](../../../board/cardputerzero/users.txt)で`msd-fetch`のUID/GID 201をsystem用に予約します。
passwordはlocked、shellは`/bin/false`です。homeは作成せず、passwdのhome欄は`/`になります。`/data`にhomeやstagingを増やしません。
[外部recipe](../../../package/rauc/rauc.mk)からMesonの`streaming_user=msd-fetch`を渡します。
ROのsystem.confでは`[streaming] sandbox-user`を上書きせず、このbuild既定を使います。
Buildroot標準のhost RAUCはstreaming無効であり、その既定nobodyとは区別します。
passwd/groupは引き続きS03のRO bind対象です。vendorの編集、別downloader、別stagingはありません。

RAUC 1.15.2の[`nbd.c`](https://github.com/rauc/rauc/blob/v1.15.2/src/nbd.c)はroot起動時に
対象userのgroup一覧を取得し、setgroups、setgid、setuidの順に適用します。
専用userに追加groupを与えないので、親のroot/disk groupは継承せず、primary group 201だけになります。
childは既存のPR_SET_NO_NEW_PRIVSを設定します。transportのTLS検証、group優先順、時間・容量上限は変更しません。
非rootの`rauc info`では上流が呼出し元の資格情報を維持するため、必ずUID 201へ再分離する機能ではありません。
製品のsudo経由の更新はroot親からこの分離を使います。

R04で利用者が選んだ方針Bは、標準の製品data treeで次を拒否するものでした。

- `/data`配下への書込み、`/data/home/muromi`・`/data/etc/msd-auth`・RAUC stateの読取り。
- root専用の鍵・LUKS material、root process memoryへのアクセス。
- `/dev/mmcblk*`・NBD等のblock deviceのopen、RAUC keyring/configの書込み。

専用UIDとDACだけの対照では、`/data`の一覧取得と公開ファイルの読取りが可能です。
この対照ではrootが公開の書込み先を作れば、DACだけでは書込みを拒否できません。
`/data` rootのmode・ownerは変更せず、boot時の永続chmodも追加しません。
R04はwriter・認可IPC等を含むためpartially-implementedのままです。

R08の製品パッチは、root起動時にHTTPS取得子のcapability bounding setをUID降格前に空にします。
非rootの呼出しではbounding setを維持します。子はどちらの場合も `NoNewPrivs=1` を設定し、permitted・effective・ambient capabilityがないことを条件とします。
不要なFDを閉じてからLandlockを適用します。
親子ソケットと標準入出力は残し、CA・NSS・resolverの指定ファイルは読取りだけを許可します。`/data`の一覧・読取り・書込みは許可しません。
必須の制限を適用できなければHTTPS取得を開始せず、ローカルの`.raucb`を案内します。共有DAC、ローカル更新、回復の実装は変更しません。
この規則はパスの存在を隠すものではなく、seccompや接続先の制限も追加しません。実測と未確認範囲は[隔離の実験記録](../../experiments/2026-12-21-r08-fetch-boundary.md)を参照してください。
測定条件・拒否操作・未確認範囲は[専用実験記録](../../experiments/2026-12-08-r04-fetch-user.md)へ分けます。

| 処理とソース | 現行の責務・入力 | 提案する最小境界と注意 |
|---|---|---|
| PID 1、[S02msd-data](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S02msd-data)、[S03msd-etc-overlay](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S03msd-etc-overlay) | data deviceの識別、coordinatorによる初期設定・解錠・mount、etc overlay | 初期化専用の信頼処理。device・partitionを固定して検査し、通常userやnetwork parserから任意mount・formatを要求できないようにする。CAP_SYS_ADMINを通常serviceへ広げない |
| [msd-data-partition-grow](../../../board/cardputerzero/rootfs-overlay/usr/sbin/msd-data-partition-grow) | partition tableと容量を読み、最後のdata領域を拡張 | boot領域とdata領域の境界を認可側が検査する。全diskへの書き込み能力を持つため、一般アプリへ実行権限だけを無条件に委譲しない |
| [S10mdev](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S10mdev)、[post-build](../../../board/cardputerzero/post-build.sh) | mdevの起動、sysfs modaliasからmodule load、eventに応じたhook | device作成・module load・hookの信頼処理を分けて監査する。hotplug入力をshellコマンドとして評価しない。module署名はhookとdevice権限の認可を代替しない |
| [keyboard helper](../../../board/cardputerzero/rootfs-overlay/usr/libexec/msd/cardputer-keyboard) | tca8418cの名前を確認し、内蔵keyboardのsymlinkを管理 | input eventは現行root:root 0640のrule。一般アプリへ全input deviceの読み書きをまとめて与えない。読取りでも他の入力の観測、書込みやioctlでは操作の注入等を考慮し、必要nodeと操作を限定する |
| [S01msd-watchdog](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S01msd-watchdog)、[powerfail helper](../../../board/cardputerzero/rootfs-overlay/usr/libexec/msd/powerfail-notify) | watchdog deviceへの定期通知、powerfail時のlogとsync | watchdogはopenしたdevice FDと必要な操作へ限定する案。rootでしかできないかはdeviceのmode・driverごとに確認する。restartとFD closeがrebootを起こす条件も試験する |
| [msd-hwinfo](../../../board/cardputerzero/rootfs-overlay/usr/sbin/msd-hwinfo)、[S97](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S97msd-hwinfo) | sysfs等を読んで状態を出力 | 表示だけなら書き込み権限・network・block deviceを不要にする。取得失敗で他userへ権限を増やさない。read-only診断と設定変更を分ける |
| [msd-update](https://github.com/uist1idrju3i/MSD-Linux/commit/0e8dc74b499d767528fc31199fbab3c2aa2b1cd8#diff-ddd66b0799c17f11ba9622ee5f9fb28ac6af75b4e128d985b3547ff3d48196ec) | archive一覧・展開、署名・hash・version検査、inactive slot書き込み、read-back、try/commit | 解析・認証・書き込みの分離候補。現行は一つの処理であり、署名前のtar解析も同じ権限で行う。特権writerへ任意path・コマンド・環境設定を渡さない |
| [S98ready](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S98msd-ready)、[S99health](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S99msd-health) | ready marker、試験用module load、SquashFS/data mountとmarkerの確認後にcommit | readyの存在だけをsandbox・networkの健全性にしない。試験用起動引数も信頼入力。製品で必須のpolicyをhealth条件に追加する時は、失敗時のrollbackも試験する |

## 将来serviceの権限表

未実装daemonの名前は役割を表す仮称です。RAUC streaming、Wi-Fi/DHCP、NTSの固定UID/GIDとuserは導入済みですが、他のdevice ruleとprofileは設計段階です。一般利用者のmuromiとsudoはR02 PR2で導入しました。各daemonの上流が既に提供するuser・特権分離を優先して使います。

| 役割 | user・必要な入力/FD | 書込み・通信 | 持たせない権限・IPCの認可 |
|---|---|---|---|
| 通常CLI・アプリ | 一般user、割り当てたconsoleと必要な周辺device | user自身のdata領域。通信は機能ごとに判断 | raw block、全GPIO/I2C、module load、mount、更新鍵変更。単なる同一groupを管理操作の無条件な許可にしない |
| Wi-Fi認証 | stage 1はUID 202、NET_ADMIN/RAW、空RAM設定と限定socket | 必要な無線認証・control socketのみ | root shell hook、AP/P2P/WPS等は無効。資格情報保存と実機認証は後続stage |
| IP設定・DHCP | 上流のprivsep userと限定helper | lease/DUID、必要なinterfaceとroute操作 | DHCP入力から任意file・shell操作をさせない。helperへの要求はinterface・操作・長さを制限する |
| DNS | glibcはloopbackのUnboundへ問い合わせる。daemonとDoT probeはUID/GID 205 | 認証済DoT、local DNSSEC、排他的3 profileの切替。daemonはbind capabilityだけ、probeはcapabilityなし。状態・logは/runだけ | root監視親の定常時capabilityを6個に絞り、監視親と各子にLandlockを適用。profile切替でUnboundを再起動する。[DNS設計](../../design/network.md)、[R08の制限と測定](../../experiments/2026-12-21-r08-dns-privileges.md) |
| 時刻 | NTPsecはlocked・homeなしの固定UID/GID 204のntp | 定常ntpdはSYS_TIME・NET_BIND_SERVICEだけ、NNPと上流seccomp。drift・cookie・logは/runだけ | quorumとRTCは[時刻設計](../../design/time-sync.md)、実測は[NTS実験](../../experiments/2026-12-08-nts-time-sync.md)。DNSとは権限を分ける |
| 更新候補発見・download | 非特権user、CA・最小設定 | modeを限定したstaging領域、HTTPS | block device、boot file、管理socketの任意操作。ReleasesのAPI応答を更新認可にしない |
| 更新検証・展開 | networkなしの隔離process、上限付き入力 | boundedな作業領域と必要な出力FD | active slot、全data、mount、再起動、外向きsocket。展開内容・sizeを検査前に信用しない |
| 更新認可・writer | 短命の特権helper、信頼する公開鍵、認可済みtuple | 検査したinactive slot、限定した状態file | parserが選んだ任意device・offset・鍵・command。署名済みのhash/lengthと実際の入力bytesを独立に照合する |
| try/commit | boot状態を確認する限定操作 | P1の起動選択と既定の状態file | 一般の起動設定editorとして公開しない。healthと当該slotの対応、lock・fsync・回復を検査する |

## 書けるetcは読み取り専用rootfsの外側にある

2026-12監査の現行注記: 以下の旧updaterがetcの鍵を読む説明は当時の記録。現在のRAUC keyringは`/usr/lib/rauc`、版は`/usr/lib/msd`のRO側にある。R02 PR2とR03でS03の`/data/etc:/etc` lowerdirを撤去し、RO由来の/etcとRAM upperだけへ変更した。認可・init・TLS等はRO bindで保護し、適用する永続状態は`/data/etc/msd-auth/muromi.hash`だけである。

可変fileをallowlist化し、早期読込みとS03後の参照先、shadow/homeの限定永続化・owner/mode/同期、古いdataの不正shadow・symlink・欠損の拒否、更新/rollback/復旧を確認する。不変のsudo policy、init、TLS設定、trust anchorをdataで隠せないようにする。通常userのsudo許可とdaemonへ渡す権限は別であり、全serviceへ万能sudo APIを公開する計画ではない。

sourceとhostでは、未知のfile・旧root hash・symlink・不正hashを適用しないことを確認した。
root行はRO shadowから保ち、初回・recovery・passwdは同じatomic writerへ接続した。
setuid passwdはreal UID 1000・引数なしに限定し、環境消去・C locale・FD処理・
openat/O_NOFOLLOWを実装した。隔離hostで実setuidとloaderの負の対照も確認した。
詳細は[R02 PR2](../../design/r02-login.md)と[認証実験](../../experiments/2026-12-07-r02-r03-auth.md)を参照する。
製品QEMUでpolicyのRO mount、A/B fresh・restart、初回設定中断からの再設定を確認した。
追加の[実QEMU試験](../../experiments/2026-12-08-auth-password-recovery.md)でpasswd変更とrecovery強制resetを確認し、
それぞれの次bootで旧password拒否・新passwordのloginとsudoを確認した。
S03は未知のfileがある場合だけ無視する旨を警告する。検査はread-onlyで永続書込みを増やさない。
早期・後期の全参照点、rollback、実機は未確認であり、R03を解決済みとはしない。

[S03](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S03msd-etc-overlay)のlowerdirは`/data/etc:/etc`で、upper/workは`/run`です。このためrootfs内に配置したfileでも、可変層の同名fileで隠せることがあります。更新公開鍵は[post-build](../../../board/cardputerzero/post-build.sh)でetc配下へ配置され、[updater](https://github.com/uist1idrju3i/MSD-Linux/commit/0e8dc74b499d767528fc31199fbab3c2aa2b1cd8#diff-ddd66b0799c17f11ba9622ee5f9fb28ac6af75b4e128d985b3547ff3d48196ec)は実行時の設定・環境からpathを受け取ります。

これはrootfs全体のRO化が無効という意味でも、未確認の非特権攻撃が成立したという意味でもありません。**誰が可変層を書けるか、鍵・policyの正本をどこから読むか**を別途保証する必要があるという設計上の境界です。

- 更新trust anchor、必須policy、特権helperの実行file・設定は、一般userやdownloaderが隠せない場所を正本にする案です。read-only image側の正本を参照する経路と、正規の鍵更新手順を先に設計します。
- user設定、接続の秘密、更新状態、乱数seed、logは所有者と保存先を分けます。全serviceで書ける`/data`や`/data/etc`を共有しません。
- `/data`の`nodev,nosuid`や将来の`noexec`は、rootが読む設定の改変や、interpreterがdata上のscriptを読むことを一般には止めません。noexecを「データが実行されない保証」と呼びません。

現Btrfs mountはnodev/nosuid/noatimeとcompress=zstd:3で、noexec未指定。homeからの実行と復旧toolの用途を先に整理し、全data又は領域別のnoexecを候補として比較する。interpreter読込みやetc overlayの制限とは別の対策とする。`/dev/shm`のmode1777だけで十分か、nosuid/nodev/noexecの必要性もconsumer単位で調べる。seed非保存の決定は維持し、保存先設計の例をseedの新規保存指示にしない。
- test用の`MSD_*`環境変数は現行host試験で使われています。将来管理helperを公開する時は、呼出し側のPATH、TMPDIR、鍵、version、device・state path等をそのまま引き継がない契約にします。現行CLIに非特権昇格機構があると主張しているわけではありません。

## 更新を分離しても認可を失わない

現行updaterはmemberを4つの通常fileへ制限し、署名とhashを確認してからinactive slotへ書き、read-backします。一方、展開後にimageのsizeを確認するため、取得量・展開量・CPU・作業領域には事前上限とquotaの設計が必要です。署名は、それ以前に実行するarchive parserを保護しません。

新たな分離案では、次を契約にします。自作を始める前に[更新framework](../alternatives/updates.md)の既存の検証・writerと比較します。

1. downloaderのAPI応答や「検証成功」という申告だけでは書きません。認可側は信頼鍵、署名対象bytes、機種、hash、length、更新番号、許可する操作を確認します。
2. path文字列を受け取り、あとでrootとして開き直す方式を避けます。[openat2](https://man7.org/linux/man-pages/man2/openat2.2.html)の解決制限や[FD受渡し](https://man7.org/linux/man-pages/man7/unix.7.html)は候補ですが、同じFDでも内容が不変とは限りません。検証中・書込み中の変更を防ぐ所有権・snapshot等と、実bytesのhash/length照合が必要です。
3. [sealed memfd](https://man7.org/linux/man-pages/man2/memfd_create.2.html)は小さいmetadata等の候補で、全imageを複製すれば512 MiB機器のRAMを圧迫します。上限付きdisk staging、認可側の所有する写し等とも比較し、必要RAM・SD書込み・競合を測ります。
4. UNIX socketなら接続時のpeer credentials等を確認し、渡せるFD、message種別、長さ、状態遷移を限定します。同じUIDや有効な署名だけで全管理操作を許可しません。
5. deviceの判定、inactive slot、連続した処理のlock、write/read-back/fsync、try/commitの正しさを認可側が保持します。parserへ書込み可能なboot device FDを渡せば、分離した意味を失います。

UID、AppArmor、seccomp等を何層重ねても、認可のないIPCが全ての特権操作を代行するなら、そのIPCが境界の抜け道になります。process数を増やすことではなく、侵害されたprocessに何ができないかで評価します。
