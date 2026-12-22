# 処理ごとの権限と可変設定の境界

[入口・基準revision](README.md) / [Linuxの仕組み](principles.md) / [通信](network.md) / [検証](verification.md)

## 現行コードから分かること

現行はBusyBox initが起動するshell scriptを中心に構成されています。実装済みの境界は下のR08、導入時の設定と未採用の案はその後の各節で区別します。rootで起動する処理でも、全ての操作がrootを必要とするとは限りません。

秘密入力のecho制御・BusyBoxの修正・sudoとcryptsetup CLIの未修正事項は[監査結果](terminal-input.md)を参照する。

## R08で追加した境界

| 対象 | 適用範囲と証拠 |
|---|---|
| RAUC HTTPS取得子 | capability・継承FDを削減し、NNPとLandlockを適用。[更新の権限](update-privileges.md)を参照。全更新経路や接続先の制限ではない。 |
| DNS | [監視親・Unbound・DoTプローブ](../../experiments/2026-12-21-r08-dns-privileges.md)のcapability・Landlock・FDを役割別に制限。[追加seccomp](../../experiments/2026-12-22-r08-dot-probe-seccomp.md)はDoTプローブ子に限る。Unbound全体には適用しない。 |
| NTPsec | [時刻サービス](../../experiments/2026-12-21-r08-time-privileges.md)の監視親・firewall検査子・ntpdの権限を分ける。時刻サービスの隔離失敗で管理コンソールや回復を止めない。 |
| Wi-Fi/DHCP | [停止を担う監視子](../../experiments/2026-12-21-r08-network-privileges.md)の権限・Landlockと、[firewall監視からのFD継承の削減](../../experiments/2026-12-22-r08-network-daemons.md)を、上流daemonの境界と分ける。子の終了検知には[pidfd](../../experiments/2026-12-22-t70-firewall-monitor-pidfd.md)を使う。 |

[syslogd](../../experiments/2026-12-22-r08-syslogd-seccomp.md)と[Wi-Fi監視子](../../experiments/2026-12-22-r08-wifi-guard-seccomp.md)のsyscall調査は、新たなseccomp規則の採用を示さない。QEMUの観測と拒否の対照を、実機や全経路の隔離とは区別する。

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

[この節の本文](update-privileges.md#r04の第一段階-rauc-streamingの専用uid)へ移しました。

## 現行と将来serviceの権限表

未実装daemonの名前は役割を表す仮称です。RAUC streaming、Wi-Fi/DHCP、NTS、DNSの固定UID/GIDとuserは導入済みです。一般利用者のmuromiとsudoはR02 PR2で導入しました。未導入のdevice ruleやprofileは設計案で、上流の特権分離を優先します。

| 役割 | user・必要な入力/FD | 書込み・通信 | 持たせない権限・IPCの認可 |
|---|---|---|---|
| 通常CLI・アプリ | 一般user、割り当てたconsoleと必要な周辺device | user自身のdata領域。通信は機能ごとに判断 | raw block、全GPIO/I2C、module load、mount、更新鍵変更。単なる同一groupを管理操作の無条件な許可にしない |
| Wi-Fi認証 | UID 202、NET_ADMIN/RAW、RAM設定と限定socket | 必要な無線認証・control socket。資格情報は[明示操作で1件だけ保存](../../design/network-connectivity.md#wi-fiの明示保存p1段階3) | root shell hook、AP/P2P/WPS等は無効。実機認証は未確認 |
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

[この節の本文](update-privileges.md#更新を分離しても認可を失わない)へ移しました。
