# 更新・service・RAM状態の書込み監査台帳

[親文書へ戻る](write-policy.md)。条件・理由・失敗記録を含め、本文を節単位で移しました。

## RAUC導入で追加する計画

[導入契約](rauc-update-contract.md)に従い、配置済みの処理と後続の計画を分けて記録する。
②の[観測](../experiments/2026-11-28-rauc-buildroot.md)はidleとversion/infoだけで、install・status・indexや実SDを保証しない。
RAUC 1.15.2のstatusはservice=false・conf未指定でも必須設定modeとなり、処理前に欠損した`/data/rauc`を作り得る。手動statusを無書込みとは扱わない。
backendのgetは修復せず、p1・slot・/dataにmkdirしない。mount用directoryだけをRAMの`/run/msd-rauc/p1`へ置く。setの保存前には三者照合と条件検査を行う。
readbackは署名済みの長さ・SHA-256から両imageを全長照合する。印・JSON・計数用file・pipeとinfoのdata-directoryはRAMだけに置く。infoに固定confを渡すだけでは永続directoryが作られるため、data-directoryを明示的に上書きする。
⑤bではRAUCを唯一のwriterとし、旧command・旧公開鍵・旧version path・旧tar生成を撤去した。
入口は同意後にRAMへbundleをコピーし、署名・版下限の検査、install、両imageの全長readback、trying保存、tryboot要求を同じRAM lock内で行う。
各段に英日併記の開始・完了・経過秒と中断可否を表示する。画像別のbyte率は未対応。⑥aで中断をinstall/readback終了まで保留し、trying保存開始後は受付を止める処理を接続した。
通常起動のS99は必要性の読取りだけを行い、必要な回復時だけlock・progressの下で保存する。

[task 73の測定](../experiments/2026-12-16-t73-boot-write-272.md)では
旧seedの版下限回復中に272 sectors、その後のBtrfs commitで336〜400 sectorsを観測した。
回復済みdiskの通常再起動2回は0だった。
R50は[同期の追加と再測定](../experiments/2026-12-16-r50-floor-syncfs.md)で対応済み。
`save_floor`はdirectory fsync後に`msd-syncfs /data`を待ち、失敗をcallerへ返す。
初回init・mark-good後のraise・必要なreconcileは全て既存のprogress内で待つ。
回復不要の通常起動には同期を加えない。実SD・FTL・電断は未確認である。

単体helperの呼出しを製品の更新入口として案内しない。fake argv・実host RAUC・hostの保存失敗と無書込みを検査し、QEMUの受入は[⑤bの記録](../experiments/2026-11-29-rauc-writer-switch.md)に分ける。実SDの電断は未確認である。
RAUCの自動mark-goodは利用者が始めた更新をhealth成功後に完結するためのwriteとして登録する。

| 対象 | 書込み先・時機・量の目安 | progressと見え方 | 状態・受入条件 |
|---|---|---|---|
| RAUC install | 通信前と署名済み版を示した書込み前の2回同意し、署名・版下限・manifest hashを固定した後だけinactiveのboot・rootfsへwrite。status/indexも操作中に保存 | callbackの段階・割合と経過秒を英日表示。割合はnetwork受信率ではない。SIGINT/SIGTERMはinstall終了まで保留し、その後は非0・非activate | ⑥aでHTTPS入口を追加。全量fallbackなし。target install・full/adaptiveの量比較は利用者確認後の別PR⑥b |
| 利用者によるRAUC status | 既存の`/data/rauc`がなければdirectoryを作成。FS metadataを含む量は未測定 | 利用者が明示実行。progress管理は未対応 | sourceで作成経路を確認。通常起動からは呼ばず、S99はtrying確認後のmark-goodに限る |
| read-back | 入口がRAMへ保存した検証済みmetadataで両imageの全長・hashを照合。URLは再取得しない。単体の旧file入力はRAMのdata-directoryでinfoする | 英日progressを表示。SIGINT/SIGTERMはreadback終了まで保留し、その後は非0・非activate | metadata・lock・log・読取り済みmarkerはRAMだけ。readback失敗からtryingへ進まない |
| status・adaptive index | `/data/rauc`。更新操作中にstatusと4 KiB block hash indexを生成・再利用。概算32 byte/4 KiB、FS metadata量は別 | 更新のprogress区間に含める | adaptive指定は実装済み。cold/warm/corruptの量は未確認。background再生成なし |
| custom backendのtrying | 両imageの同期・全長read-back後、`/data/rauc/bootstate`へ候補を保存。fsync・rename・directory同期とFSの量は未測定 | 試し起動と中断不可を英日表示。LCDは未確認 | ⑤b/⑥aで表示・中断制御を接続。印はRAMのみ。`set-primary`ではp1の確定primaryを書かない。get-primary/get-state/get-pendingは永続write 0 |
| health後の自動mark-good | tryingと実slotが一致しhealth成功後だけp1とp7を確定 | ⑤bで段階・経過秒と中断・電源断不可を英語表示 | 更新を完結する自動write。[③の実測](../experiments/2026-11-29-rauc-backend.md)は349,184 bytes、bootstate 23→22 bytes、新規fileなし。install履歴なしの値でstatus/index量とは別。実SD電断は未実施 |
| 内部版の永続下限 | 初回/data初期化中に`min-version`を実行中の版で作り、mark-good後に引上げる。`format=1`と`version=<正整数>`の2行 | 初期化・確定のprogress内。boot中は英語、起動後は英日 | ⑤bでboot coordinatorのinitとS99のraiseを接続。同値は無書込み、欠損・破損はcheck拒否。initは破損を上書きせず、raiseは下げない。一時file・fsync・rename・directory同期。実SD電断は未確認 |
| 起動時reconcile | 実行中の版が下限を超え、三者照合・p1 primaryが一致し、trybootでないときだけ引上げ | 同じRAM lock内の回復progressと電源断不可を英語表示 | ⑤bで接続。`--check`は必要0・不要1・不正2、既存/mntへp1をRO mountし、directoryを作らない。不要なら下限・RAM logとも無書込み。実SD電断は未確認 |

RAUCのevent log・download buffer・lock・一時fileはRAMへ置く。
ローカルとHTTPSの中断境界は共通とする。書込み前は中断し、install・readback中は実行中の段の終了まで保留する。
取消要求がなければtrying保存開始からtryboot要求まで受付を止め、「確定処理中・中断不可」と英日表示して最後まで進める。
TLS CAはROの公開CA store、CMS keyringは別fileである。HTTPS失敗から検証の無効化や全量downloadへ切り替えない。
index生成をbackgroundへ移す変更はない。実SD電断・idle writeとLCDの見え方は⑥aでは未確認である。
④aの公開CAと由来はbuild時にRO rootへ配置する。dev秘密鍵とbundle生成の作業fileはhostのoutputだけに置く。通常起動の処理は追加しない。手動info検証はdata-directoryをRAMへ上書きする。
非常駐の構成を計画し、service起動時のboot ID保存を持ち込まない。
LCD、起動完了後の対話toolの日本語fontと実SDのFTL writeは未確認で、QEMUの0件をその保証にしない。
実装PRで各行のwrite量・起動条件・表示・失敗時の動作を照合して状態を更新する。

## RAMに置いているもの

### /dataより前の入出力準備

[早期I/O](early-io.md)はS02より前に必要なmoduleだけを読み、firmware・keymapを読取り、
deviceの登録とdevtmpfsのinput symlinkを確認します。状態はtmpfsの`/run/msd-early-io/state`、
診断はconsoleとkernel logだけです。永続writeやPIN保存は追加しません。
準備期限は既定20秒で、開始・段階・待ち時間・成功失敗・中断可否を案Cに従って英語だけで表示します。
失敗時はS02のformat・fsck・mountへ進みません。QEMUのdevice不在は明示された試験状態へ分けます。
LCDにまだ表示できない間はconsole出力だけです。実機画面のprogress・中断可否・英語の可読性の適合確認は未対応で、入力・SD writeも未確認です。
この変更は既存S02の永続writeやprogressの未対応を解消するものではありません。

S02の末尾同期の成功・失敗表示も案Cに従って英語だけにします。実機LCDでの見え方は未確認です。
boot中の日本語fontの選定は行いません。この言語の決定はprogressの未対応を解消するものではありません。

2026-11-15のslot表示追加は、[03914の最終判断](../research/verification/session-decisions-2026-11-15.md#03914の判断と最終slot表示)に従います。`S98msd-ready`が`MSD/Linux ready`直前の別行に`Boot from slot A`/`Boot from slot B`、試し起動は` (try)`付き、不明は`Boot from slot ?`を表示します。この行の英語のみは当時、利用者が承認した限定例外でした。現在は上記の案Cとしてboot中の画面全体へ適用し、起動完了後の対話toolの画面は英日併記を維持します。既存のserial出力経路と利用可能な`/dev/tty1`へ表示し、tty1がなければ作成せずskipします。⑤bから読取り専用`msd-boot-info`でcmdline・DT・実rootを照合し、失敗時のfallbackはしません。追加の保存先はなく、既存の`/run/msd-ready`はRAMのまま、`/etc/issue`と永続storageは変更しません。LCD/firmware trybootは実機待ちです。

| 対象 | 置き場所 | 根拠 |
|---|---|---|
| `/var/log`、`/var/cache` | `/tmp`（tmpfs）へのsymlink | Buildrootのskeleton |
| `/var/tmp`、`/var/spool`、`/var/lib/misc` | `/tmp`へのsymlink | 生成rootfs。`/var/lib`全体がtmpfsという意味ではありません |
| `/var/run`、`/var/lock` | `/run`、`/run/lock`へのsymlink | 生成rootfs。daemonのpid、ifupdownのifstateもここです |
| `/tmp`、`/run`、`/dev/shm` | tmpfs | `/run` は systemd、他は [fstab](../../board/cardputerzero/rootfs-overlay/etc/fstab) |
| `/etc` の変更 | overlayのupperが `/run/etc-overlay`（tmpfs） | [S03msd-etc-overlay](../../board/cardputerzero/rootfs-overlay/etc/init.d/S03msd-etc-overlay) |
| `/dev`、`/dev/log`、inputのsymlink | devtmpfs上のnode・RAM上のsocket | udev、journald、cardputer-keyboard。SD上のdevice fileではありません |
| hwinfo、ready、keyboard処理 | `/run/msd/hardware`、`/run/msd-ready`、`/dev/input` | msd-hwinfo.service、msd-ready.service、cardputer-keyboard |
| watchdog、sysctl、keymap、module load | device・kernelの状態。pidや診断logは `/run`・`/tmp` | systemd の watchdog、systemd-sysctl、msd-early-io.service、udev。SDへの保存処理ではありません |
| 更新の一時状態 | local bundleは`/run/msd-rauc/.update.*`。HTTPS/NBDはUID 201・RAM cache | [更新入口](rauc-update-entry.md)。永続writeは上のRAUC表 |

tmpfs自体は圧縮していません。2026-11-13にzram swapを実装し、memory pressure時にRAMのpageを圧縮して保持します。tmpfsの配置は変えません。[今回の記録](../experiments/2026-11-13-seedrng-zram.md)と[過去のQEMU実験](../experiments/2026-10-21-qemu-zram.md)を分けて参照します。

## daemon・任意実行toolの棚卸し

生成rootfsでは、systemd が unit の依存関係と順序に従って起動・停止します。起動するサービスと、binaryが存在するだけのtoolを分けます。任意のアプリが任意のpathへ書く動作まで網羅した保証ではありません。

| 経路 | 現行の到達条件と書き込み先 | 判定・残る範囲 |
|---|---|---|
| firewall | markerと監視の制御ソケットは/run | [msd-firewall.service](../../board/cardputerzero/rootfs-overlay/usr/lib/systemd/system/msd-firewall.service)。移行前の通常待機の書き込みは[Task 70の比較](../experiments/2026-12-22-t70-firewall-monitor-pidfd.md)を参照 |
| journald | `Storage=volatile`、`RuntimeMaxUse=16M`。ログは `/run/log/journal` | [journaldの製品設定](../../board/cardputerzero/rootfs-overlay/etc/systemd/journald.conf.d/90-msd.conf) |
| crond | 製品はcrondとcrontabを無効化し、S50crondを生成しません | cronによる書き込み経路はありません |
| utmp / wtmp / lastlog | `FEATURE_UTMP`・`FEATURE_WTMP`が有効。`/var/run/utmp` と `/var/log/wtmp` はRAM。BusyBoxのwtmp処理はfileを自動作成しません | lastlogを永続化するinitや専用daemonはありません。loginの実行とSDへの記録を同一視しません |
| DHCP / resolver | cache・log・profile・status・resolv.confとRFC 5011の追跡はRAM。更新の同意後のprogress窓だけroot helperが/data/msd-dns/root.key（最大64 KiB）をatomic保存 | 段3は実装済み。鍵集合・state・count・lastchange差だけ保存。不正checkpointを保持し、RAM不在・基準DS不一致も英日で通知して保存をskip。write・fsync・rename失敗は更新を中止。[DNS契約](network.md)と[受入れ](../experiments/2026-12-13-dns-stage3-timefix.md)。fresh A/B各3回・再起動採用を確認。初回QEMU失敗は原因不明。長期rolloverと実機は未確認 |
| Wi-Fi管理・保存 | 通常の資格情報と状態はRAM。root directory/socketは/run/msd-network/adminの0700/0600。socketはbind時から0600。supplicantの設定・socketも/runだけでSAVE_CONFIGは使わない。段階3のsaveだけが確認後に/data/etc/msd-network/profileを保存する。forget --savedだけが確認後に保存を削除する。directory 0700・file 0600のroot所有、限定schema、atomic置換とsyncfsを使う | 接続・retryは非保存。利用者の判断（#379）でdisconnectもRAM profileとsecretを破棄する。保存・削除のworkerを待つ間は段階・経過秒・中断保留を英日でTTYとconsoleへ表示。取消や削除失敗でもRAMは消す。読込みと一度限りのmarkerはRAMだけ。[追加受入れ](../experiments/2026-12-15-p1-wifi-persist-acceptance.md)で保存・削除後40秒、loader・自動接続・非保存操作のwrite増分0を確認。LCDと実SDは未確認 |
| NTS・RTC | 同期markerも/run、統計無効。RTC無効時は手動設定待ち | STA_UNSYNC解除後のI2C更新。SD writeなし。実機未確認。[初回の期限と11分mode](time-sync.md) |
| SSH / host key / known_hosts | Dropbear・OpenSSH・PuTTYは製品未選択。`/etc/dropbear`、host key生成init、SSHのknown_hosts更新は現行経路にありません。[client限定比較](../experiments/2026-11-23-ssh-client-compare.md)はRAM内の別rootで実行しました | 未対応。clientの秘密鍵・known_hostsとserverのhost keyを分け、保存先・利用者の登録操作・progressを設計します。PuTTYのrandomseed更新も対象です。実験で永続writeの例外を承認したものではなく、鍵を毎回RAMで作る案も採用していません |
| shell history | [以前の調査](../experiments/2026-12-17-t59-home-write-audit.md)ではHOMEの履歴へsubstitution・exitで336〜480 sectors。[RAM化](../experiments/2026-12-17-t59-ash-history-ram.md)はroot initで保護したUID別dirとlogin profileのexportを使う。dirはUID所有0700・非symlink、/runはtmpfs、unsafe時は空HISTFILEで無保存。同じboot中は保持し再起動で消す。継承するnon-login shにも適用 | **R53の通常loginは対応済み・実機未確認**。BusyBoxは変更せず、既存/data履歴は削除しない。rootのsudo shはHOMEがROの/root。**既知の制限**として、sudo -u muromi shやHOMEを/dataへ再指定して環境を消した対話shellは永続HOMEへfallbackし得る。env -i sh単独はHOMEも消えるため条件が違う。HISTFILEの明示変更も防がず、全shellの無書込みは保証しない |
| sudo・対話tool・XDGのHOME候補 | task 59でsudoのtimestamp等は/run、lectureとadmin flagは無効。BusyBox lessに.lesshst保存なし。viは明示save、nano・Python・SSH・wpa_cliは不在。GIOのTrash・mime設定・keyfile backend、GDBus COOKIE_SHA1のkeyringは静的候補 | 通常sessionのHOME残存fileはhistoryだけ。明示data保存と自動cache/logを区別。GLib等の未実行経路・全option・追加schemaは未確認で、無書込みを保証しません |
| 初回account保存後の遅延commit | [原因調査](../experiments/2026-12-17-t59-first-setup-commit.md)でmsd-authのHOME作成・hash保存後に各336 sectorsを観測。[R54の修正](../experiments/2026-12-17-r54-auth-syncfs.md)でHOME作成を試みた後は成功・途中失敗・一時fileのcleanup後もprogress内でsyncfsを待つ | **実装済み・実機未確認**。同期失敗は成功扱いにせずEINTRは再試行。初回設定・password変更・recovery resetの共通保存経路に適用し、読取り経路は同期なし。[変更・リセット後のQEMU測定](../experiments/2026-12-22-r54-post-progress-writes.md)は初回設定と別に記録。R53の履歴方針とは分けます |
| swap / zram / zswap | `CONFIG_ZRAM=y`、zstd backendとzsmallocもbuilt-in。S99msd-zramのbackground workerがPID 1のconsole getty／login／shell開始を待ち、1秒後にMemTotalの約50%をpriority 100でswaponします | 対応済み。QEMUでlogin prompt後の有効化と負荷時のswap使用を確認。圧縮はzstd優先、なければlzo-rle。writebackはkernelで無効にし、disk swapやbacking deviceを使いません。zswapも既定で無効です |
| core dump | `CONFIG_COREDUMP=y`、既定patternは `core`。QEMUのshellのsoft limitは0。kernelの初期RLIMIT_COREも0 | 任意のprocessがlimitと作業directoryを変えれば `/data` へcoreを書けます。全processのlimitsとcrash動作は未測定です |
| pstore / ramoops | kernel設定は有効。予約RAMを使い、SDへ回収するdaemonはありません | RAMの保持とSD永続化を区別します。panic・再起動後の回収は今回未測定です |
| atime / periodic metadata | `/data` は `noatime`、rootはSquashFS ro。tmpfsのrelatimeはRAMだけ。ext4 journal、resize、修復、`sync` は上表の経路です | atime・commit・flush・SD内部FTLを同じ量と扱いません。mount optionは変更していません |

## 有線優先の状態（2026-12-14）

policyの世代・復帰許可はmonitorとmsd-wifiのRAMに保持する。
切替時間のlogは/run/msd-network/monitor.logだけで、約64KiBを超えたら追記しない。
supplicantの停止・起動、address/routeの消去はkernelとRAMの操作で、永続設定を変えない。
失敗とblock writeの確認は[実験](../experiments/2026-12-14-p1-wired-priority.md)に残す。

## DHCPのprivacy状態（2026-12-14）

DHCPのprivacy addressに使うRFC 7217のsecretも`/run/msd-network/dhcpcd/db`内だけに保存する。
S45のuse_tempaddr設定はprocfsへのwriteであり、永続storageには書かない。

R51の初回firewall検査と最初のroot起動確認は各5秒を最大2回待つ。
検査前からS45の0%と電源断可の表示を出し、成功後だけ100%を出す。
追加の永続fileはなく、既存の監視状態は`/run`のままである。
期限と負荷試験は[R51の記録](../experiments/2026-12-17-r51-monitor-initial-check.md)を参照。
測定の条件と未確認は[DHCPの実験](../experiments/2026-12-14-p1-dhcp-limits.md)へ分ける。

## 任意のrootfs検査（設計のみ、2026-11-16）

[任意検査command設計](rootfs-integrity-check.md)は未実装です。利用者が開始した時だけ全mapped dataを読み、SDの全partitionへの書込みを禁止します。log・lock・中間値はRAMのみで、FECは読取り結果を訂正するだけです。slot修復・切替・再起動・boot flag変更を検査から自動実行せず、書込みの例外は追加しません。2秒以上かかり得るためbytes/割合/経過と中断可否を英日表示します。panic/restart modeの危険とPhase C判断待ち、EIO・中断・観測欠損を成功にしない扱いもリンク先で定義します。commandの間接writeと既存writerの区別、QEMUでの時刻付き計測、実機SD/LCD・電断は未確認で、この行は§10適合確認済みを意味しません。
