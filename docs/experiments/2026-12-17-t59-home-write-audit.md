# task 59: HOMEの永続書込み監査

[実験記録の入口へ戻る](README.md)

## 目的と事前計画

通常userの対話、sudo、less、logout、idleでHOMEやXDGへの自動書込みを調べる。
製品の設定・実行fileは変更しない。履歴を操作中の保存として認めるかは利用者判断に残す。

製品imageの隔離copyを初期化し、UID 1000でloginする。
rootfsのfile一覧とBusyBox・sudo・各packageのsource/configを照合する。
defaultの対話sessionは同一起動中5回反復し、RAMのHISTFILEを1回の負の対照とする。
独立した5 bootや速度比較ではない。

fixture専用observerはRAMに置く。p7とdm-0の第7欄を512-byte sectorとして読み、
各段階の自然な観測値と、その後のsyncfsで収束させた値を分ける。
login後30秒、logout後40秒待ち、`find /data -newer`とhistoryのsizeを併記する。
既知の4 KiB file作成・同期・削除で両counterが増えることを正の対照にする。
idleの増分が1 sector以上ならwriter候補として追跡し、0を実SDの保証にしない。
初回format・account設定とobserver転送は通常操作の集計から除外する。

### 測定harnessの修正履歴

run 02は終了0だったが、対話harnessの`stty -echo`がBusyBox lineeditの
`(ECHO|ICANON)==ICANON`の分岐へ入り、`remember_in_history()`を通らなかった。
HOMEの履歴は11 bytesのままで、通常の対話を代表しないため主集計から外す。
echo-off条件の対照として保存する。
通常login helperはUID/GIDの検査にcommand substitutionも使う。
run 03はechoを変えず、`id -u`・`id -g`を直接実行するfixture専用loginに変える。
plain commandとcommand substitutionの保存時機を分けるため、後者を独立段階に追加する。
反復数とcounterの判定基準は変えない。
run 03は実行中のcode reviewで、echoされたsudo command内のprompt文字列にも
harnessが反応する問題に気付き、measurementへ進む前にSIGTERMで止めた。
run 04はpromptを隣接した2個のquoteへ分け、echoと実promptを区別する。
shellがsudoへ渡すargvが同じであることをhost試験で照合する。

## imageと照合範囲

branchは`devin/1797484073-home-write-audit`、基点は`ad72d39bad73346a87deab316e87fbb5b50ef982`。
既存の`output-kernel-hardening-product`を使う。R52製品化時の生成物で、
後にsourceを記録したcommitは`c0d58dae1aa8c6231fc57fa70f9149d8c23bbb12`である。
今回のmainからの再buildではない。imageの起動表示は`e1829f1-dirty`である。
照合器でSDのp5内とrootfs.tarのBusyBox、sudo、msd-auth、passwd、
sudoers、profileの6 fileをbyte比較した。認証helperの13 source fileは現行treeとbuild先が一致する。

測定はQEMU 11.1.3、`raspi3ap`、512 MiB、TCG、icountなし、slot Aで行う。
compilerはBootlin 2026.08-1のGCC 15.3.0。
kernelは実際のImage内のversion文字列で`6.18.64-v8`、
Buildrootは生成済みconfigで2026.11。hostはLinux 7.0.0-48-generic・x86_64・glibc 2.43。
OCI image IDは`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
生成物はwarmな既存出力を再利用し、reconfigure・rebuildはしない。
build時間やccacheの性能は比較していない。
製品のkernel・rootfsをそのまま使い、コピーしたdiskだけを初期化する。
user-mode harnessが自動実行する追加sudo試験はfixtureのsubclassで止め、
通常userの各sessionで測定用sudo identityを1回だけ実行する。
これとは別にobserverの起動用sudoがbootstrapに1回ある。
boot中の初回password設定は通常sessionと分ける。
credentialはharness内だけで扱い、保存logの漏洩検査を通す。

実行logのbinary識別行は次のとおり。`/work`は再現commandのcontainer内の作業directoryである。

```text
run-qemu: version=QEMU emulator version 11.1.3
run-qemu: machine=raspi3ap memory=512M icount=off
run-qemu: sha256 d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36  /usr/local/bin/qemu-system-aarch64
run-qemu: sha256 be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19  /work/output-kernel-hardening-product/images/Image
```

再現commandは次のとおり。出力先は未作成の別名を指定する。

```sh
python3 tests/home-write-audit/inventory.py \
  output-kernel-hardening-product/images/rootfs.tar output/t59-inventory-02.json
docker/msd-dev python3 tests/home-write-audit/verify.py \
  --build output-kernel-hardening-product --out output/t59-image-verify-01.json
docker/msd-dev python3 tests/home-write-audit/qemu.py \
  --build output-kernel-hardening-product --out output/t59-home-04
python3 tests/home-write-audit/report.py output/t59-home-04 output/t59-home-04.csv
python3 tests/home-write-audit/run.py
```

`inventory.py`はrootfs.tarのbin/sbin/libexecを調べ、linkを含む521項目と、
ELFのHOME/XDG/history関連文字列を候補として保存する。
文字列の存在だけでwriterとは判定しない。依存libraryもsourceで追い、
disabledな機能、configの読取り、明示保存を分ける。
全commandが任意の出力名としてHOMEを受け取れることまで、自動writerに数えない。
任意の追加plugin・利用者のprofile・全optionの組合せを動的に網羅した試験ではない。
生成済みautoconf.hもSAVEHISTORY・SAVE_ON_EXITとも1である。
strip前後のBusyBoxの`.text`・`.rodata`を照合し、buildとtargetでそれぞれ一致した。
link mapにもglobalの`save_history`がある。
rootfs.tarとp5のBusyBoxも照合済みで、単に別のbinaryのconfigを読んだという説明を検査した。

## 静的なwriter棚卸し

[ユーザー定義](../../board/cardputerzero/users.txt)のHOMEは`/data/home/muromi`。
`/home/muromi`をHOMEにする設定ではない。
[認証helper](../../package/msd-data-unlock/auth-main.c)の`home()`が
`/data/home`の直下を0700・UID/GID 1000で作り、directoryを同期する。
初期設定とpassword変更の経路であり、通常loginのたびには呼ばない。
有効な認証stateがあるinitializeは`home()`より前でreturnする。
QEMUの`/proc/mounts`では`/data`がBtrfsの`subvolid=5,subvol=/`で、
HOME用のbind mountはない。`/home`自体がなく、HOMEは専用subvolumeではなく、
`home()`のmkdiratで作る通常directoryである。
echo-offだったrun 02でも、このmount情報と/run・/tmpのtmpfsを確認した。

| program・機能 | rootfs/config/sourceの根拠と保存先 | 時機・暫定分類 |
|---|---|---|
| BusyBox ash 1.38.0 | `FEATURE_EDITING_HISTORY=999`、`SAVEHISTORY=y`、`SAVE_ON_EXIT=y`。`shell/ash.c`の初期化が`$HOME/.ash_history`をHISTFILEへ設定し、exit経路が`save_history()`を呼ぶ | 行入力ごとに保存する設定ではない。ただしcommand substitutionの子もexit経路を通る。親のlogoutだけとは限らない。永続履歴は未対応・判断待ち |
| ashの保存方法 | `libbb/lineedit.c:save_history`はappend後にhistoryを読み直し、同じdirectoryの`.PID.new`へ整理してrename。`HISTFILE=""`またはexit時のunsetは保存しない | `HISTFILESIZE=0`はfileを0行にtruncateし得る。無書込み化の指定にはしない |
| sudo 1.9.17p2 | generated `config.h`の`NO_LECTURE=1`。`pathnames.h`の`/run/sudo/ts`、`lectured`、`io`、`relay`。`_PATH_SUDO_ADMIN_FLAG`はundef。syslogと`/var/log`もRAM | timestampはHOMEへ書かない。lectureとUbuntu式admin flagは無効。認証timestampを無効にする必要はない |
| BusyBox login/getty/init | `FEATURE_UTMP=y`、`FEATURE_WTMP=y`。`libbb/utmp.c`がutmp更新と`updwtmpx()`を呼ぶ。wtmpを自動作成しない | `/var/run/utmp`は/run、`/var/log/wtmp`は/tmp。lastlog・btmpをHOMEに保存する経路なし。専用永続daemonもない |
| BusyBox less | `/usr/bin/less`はBusyBox link。`miscutils/less.c`に`.lesshst`等の履歴保存なし | 表示・検索だけならHOMEへの自動保存なし。GNU lessの仕様を当てはめない |
| BusyBox vi | `editors/vi.c`は`EXINIT`がなければ`$HOME/.exrc`を読む。viminfo/swapの自動生成なし | `:w`等の明示保存は利用者のdata。既存fileの編集・保存の全optionは未測定 |
| nano・Python・SSH・wpa_cli | package未選択かつcommand一覧にも不在。NTPsecのPython製ntpqも不在 | `.python_history`、`known_hosts`、`.wpa_cli_history`を現行imageのwriterには数えない。後日導入時は再監査 |
| bc/dc・fdisk等の対話 | BusyBox lineeditの保存先設定はash/hushだけ。hushは無効。native fdisk等はHOMEのterminal-colors設定を読む | configを読むことと保存は別。各commandの明示的なdevice/file変更は本測定の対象外 |
| LVM 2.03.31 | binaryに`.lvm_history`の説明は残るが、generated `include/configure.h`でREADLINE_SUPPORT・EDITLINE_SUPPORTともundef。`tools/lvm.c`の履歴関数はこの条件内 | 文字列検索の偽陽性。現行buildでは履歴保存の経路に到達しない |
| BusyBox nohup | `coreutils/nohup.c`。stdoutがTTYならcwdの`nohup.out`、開けなければ`$HOME/nohup.out`へredirect | userの実行時だけ。自動logはRAM対象で、cwd/HOMEが/dataなら既定利用は未対応候補 |
| script | rootfsの`script` command。既定の記録fileはcwdの`typescript` | 記録開始は明示操作だがlogはRAM先の明示が必要。通常sessionでは未実行 |
| sfdisk・mksquashfs | util-linux 2.41.5の`mk_backup_filename_tpl()`はbackup指定時にHOMEへ`sfdisk-*`。Squashfs 4.7.5の`write_recovery_data()`は既存imageへのappend時にHOMEへ`squashfs_recovery_*` | 明示した管理操作に伴うbackup/recovery data。自動cacheとは分ける。通常sessionでは未実行 |
| OpenSSL 3.5.10 | `apps/lib/app_rand.c`はconfigのRANDFILEか`-writerand`指定時だけ保存。製品openssl.cnfに有効なRANDFILE指定なし | `.rnd`が常時作られるとはしない。明示指定時のwriterは残る |
| e2fsck/mke2fs・色設定 | e2fsprogsの`lib/support/profile.c`はconfigの`~`をHOMEへ展開。dmesg/lsblk/fdisk/sfdisk/hexdumpは`~/.config/terminal-colors.d`を読む | HOMEという文字列だけでは自動書込みの根拠にならない |
| GLib/GIO 2.90.1 | gioのtrashは`~/.local/share/Trash`、mime設定は`~/.config/mimeapps.list`。gsettingsのkeyfile backendは`~/.config/glib-2.0/settings/keyfile` | keyfile backendは構築時にも親directoryをmkdirする。ただし製品のschemas directoryは空で、通常gsettingsは`No schemas installed`でbackend構築前に終了する。追加schemaがある場合やlibraryの直接利用は別条件。今回は動的測定なし |
| GDBus認証 | `gdbusauthmechanismsha1.c`はCOOKIE_SHA1時に`~/.dbus-keyrings`を作り得る。gdbus/gapplication/gioとGIO libraryを使用するtoolを含む | 通常sessionはD-Bus接続を実行しない。相手がCOOKIE_SHA1を選ぶ場合の到達・保存量は未測定。EXTERNAL認証の結果へ読み替えない |
| msd-* tool | 全`package/msd-*`のC/header/shellにHOME、XDG_*、GLibのuser cache/config/data APIの直接使用なし。保存先は各台帳の固定/run・/data path | HOMEへの独自cacheは見つからない。任意の間接library動作まで不存在を保証しない。Wi-Fi等の明示保存を本試験で再測定はしていない |

GLibの既定XDG候補は`.cache`・`.local/share`・`.config`である。
cache APIがあるだけでdirectoryが作られるわけではない。
今回の通常sessionでこれらを作るwriterがあるかは、変更fileとcounterで確かめる。
HOME全体やXDG_DATA_HOMEをRAMへ移す案は、利用者のdataやTrashの消失を伴うため推奨しない。

## 対話測定の結果

主測定はrun 04。終了0、1119秒で、漏洩検査も通った。
[CSV](2026-12-17-t59-home-write-audit.csv)は終了状態1行・point 94行・sample 603行。
[JSON](2026-12-17-t59-home-write-audit.json)に521項目のrootfs一覧、config/hash、
全4 runの採否、変更fileの出力を保存した。
以下のsectorは/data全体の512-byte単位で、history payloadだけの量ではない。
各段のp7とdm-0の増分は同じだった。

| 段階 | 回数 | 増分の最小 / 中央 / 最大 sectors | 前段同期後からの秒の最小 / 中央 / 最大 |
|---|---:|---:|---:|
| 通常login・UID/GID確認 | 5 | 0 / 0 / 0 | 1.95 / 1.98 / 2.04 |
| login後idle | 5 | 0 / 0 / 0 | 40.18 / 40.28 / 40.36 |
| pwd・id・printf・ls | 5 | 0 / 0 / 0 | 2.01 / 2.03 / 2.04 |
| sudo -kで認証しidを実行 | 5 | 0 / 0 / 0 | 1.96 / 2.02 / 2.06 |
| less /etc/servicesを開きqで終了 | 5 | 0 / 0 / 0 | 1.97 / 1.99 / 2.08 |
| `printf ... "$(printf probe)"` | 5 | 336 / 416 / 480 | 2.31 / 2.41 / 2.45 |
| exit後に待機 | 5 | 336 / 480 / 480 | 53.00 / 53.26 / 53.37 |
| RAMのHISTFILEで同じ全段階 | 1 | 全て0 | 同一手順の負の対照 |

秒数は診断・待機・同期を含み、program単体の性能値ではない。
idleのsleep 30回は実際のuptimeで約40秒、exitのsleep 40回は約53秒になった。
正の対照は4 KiB作成・同期で両counterが400 sectors増え、削除・同期で336増えた。
通常反復の前にcleanupとsyncfsを終え、その後の増分とは分けた。

| session | substitutionの増分 | exitの増分 | substitution後 / exit後のhistory bytes | exit待機中にcounterが増えたuptime秒 |
|---|---:|---:|---:|---:|
| default-0 | 336 | 336 | 822 / 1819 | 568.44 |
| default-1 | 336 | 336 | 2641 / 3638 | 672.17 |
| default-2 | 416 | 480 | 4460 / 5457 | 775.64 |
| default-3 | 480 | 480 | 6279 / 7276 | 879.89 |
| default-4 | 480 | 480 | 8098 / 9095 | 983.89 |
| ram-5 | 0 | 0 | HOMEは9095のまま | 増分なし |

### 保存時機と因果の照合

行入力ごとのappendではなく、SAVE_ON_EXITの経路が動く。
ただしashの`evalbackcmd()`はforkした子で`evaltreenr(..., EV_EXIT)`を実行し、
exit処理の`save_history()`へ達する。子は親の履歴stateを引き継ぐ。
実際にplain command・sudo・lessではsizeが変わらず、
command substitutionで初めてHOMEのhistoryが現れ、exitでも増えた。
したがって「logoutの時だけ保存する」という説明は正確ではない。
別binary/configの取り違えを照合し、RAMのHISTFILEでも同じ操作を行って、
その場合はHOMEのsizeと両counterが変わらないことを反証用に確かめた。

substitution直後のraw増分は0〜16 sectorsで、同期後に336〜480へ収束した。
exitでは明示syncfsより前に全量の336〜480が出ている。
最初のexit sampleから29.23〜29.42秒後で、利用者はlogin promptで待機中だった。
例えばdefault-0はuptime 539.15秒でhistory 1819 bytes、568.44秒でcounter増加、
590.16秒のrawで336 sectors、590.54秒の同期後も336だった。
**logout後の自然な遅延writeであり、強制syncfsだけが作った結果ではない。**

変更fileの`find -newer`出力にはHOME directoryと`.ash_history`があり、
最終statもHOME内は`.ash_history` 9095 bytesだけだった。
`.cache`・`.local`・`.config`の作成は見つからない。
ただしsizeが増えてもfindに出ない段階があったため、find単独で不変とは判定しない。
mtime比較で列挙が欠けた原因は未追跡で、sizeの連続観測と最終statを併用した。
一時的な`.PID.new`はsourceで確認し、file出現の全eventを採取したとはしない。

### 初回設定と通常対話の分離

freshの最初のlogin後30秒はp7が78,776→79,112、
dm-0が12,112→12,448で336 sectors増えた。最初のsudo後は増えなかった。
この時点のHOME historyは後のbaselineでもabsentで、通常5 sessionのlogin・idleは0。
初回format・account設定後の未帰属writeとして別枠に残し、
通常loginのwriteやhistoryの量へ加算しない。どの初期設定requestに由来するかは未確定である。
`home()`の作成・fsyncだけを根拠に、この336の原因を断定しない。

追記: [fresh設定の追加実験](2026-12-17-t59-first-setup-commit.md)では、
loginを遅らせてもaccount保存後に同じ336 sectorsとBtrfs commit回数増加を再現した。
初回`msd-auth`のHOME作成・hash保存後の遅延commitとしてR54へ分離した。
上記は当時の未帰属状態を残した記録である。製品修正とR53の履歴方針は未実施のまま。

### 生ログと再照合

生ログ・入力・実行したfixtureの写し・CSVは`output/t59-home-write-evidence-01.tar.gz`に保存した。
46 fileを読み戻してSHA-256を照合し、4 runのqemu.py・observer.shの8 hashもinputsと一致した。
disk imageとcredentialはarchiveに入れていない。大きな生ログはGitへ追加しない。

```text
eafff103140e54820f056cf00f2667be3cd29be5b7a1e180633cca4c948922ac
```

## 失敗・除外した試行

`t59-home-01`はmeasurementでTimeoutError、462秒で終了した。
observerのstdoutをTTYへredirectしたままBusyBox nohupを使ったため、
nohup自身が`nohup.out`へredirectした。logの
`nohup: appending output to nohup.out`が根拠である。
これはfixtureが実行したwriterで、製品の自動起動serviceではない。
このdiskとlogを正常反復に混ぜない。
修正後はsetsidで起動し、observer本体のlogを/runへ、
測定pointだけを毎回開き直したserial TTYへ出す。

同じ失敗runのobserver前ではp7が78,776から79,048へ272 sectors増え、
最初のsudo後は79,048のままだった。fresh初期設定の直後であり、
logout前だが、harnessは既にcommand substitutionを実行している。
履歴保存を除外する根拠にはならず、先行する初期設定の遅延commitとの分離は未完了。
量が同じという理由でR50の版下限回復と同じ原因とは判定しない。

image照合の最初のcommandはDockerへ標準入力が渡らず、Pythonが処理なしで終了した。
出力も成果物もなかったため無効とし、保存したverify.pyを引数で実行し直した。
実行中のqemu.py・observer.shは編集せず、失敗終了後に写しを保全してから修正した。
run 02は終了0・1111秒だがecho-offのため除外し、run 03は170秒で中断した。
run 03の最後の出力は空領域の読取り検査中で、認証・対話測定へは進んでいない。

## §10の扱いと利用者に残す判断

本監査ではcommandの入力・実行と明示的なexitを「利用者が操作中」と分類する。
入力後のidleに起きる遅延commitは含めない。
履歴は自動生成logでもあるため、操作中という理由だけで永続化を許可しない。
RAM配置の規則と、永続dataとして認める例外の承認を別に判定する。
履歴は利用者のcommandに由来し、exitも明示操作である。
一方で、command入力時に保存を求めているわけではなく、保存先は自動選択される。
exit後のfilesystem commitまでを操作中とみなすかと、
履歴をRAMに置くlogではなく永続dataとして認めるかは、それぞれ判断が必要である。
例外の承認なしに「userが対話したから適合」とは判定しない。
現行の永続履歴は台帳の**未対応・利用者判断待ち**にする。今回、製品の設定は変えない。

| 選択肢 | 得るもの・失うもの | 必要な判断 |
|---|---|---|
| 現行の永続履歴を維持 | 再起動後も履歴が残る。subshell・logoutと遅延commitのSD書込みも残る | user操作に付随するdataとして認める理由と、一時file・操作終了後のwriteを覆う例外の承認が必要 |
| HISTFILEをRAMへ移す | 同一起動中の共有は設計できるが、再起動後は履歴が消える | 推奨案。UID別0700 directoryとsession間の扱いを設計する。負の対照だけでUX全体を受入済みにはしない |
| exit時の保存を無効にする | 対話中のmemory履歴は残せる。永続履歴は更新しない | `HISTFILE=""`またはunsetを候補にする。`HISTFILESIZE=0`によるtruncateとは区別する |
| 明示的な履歴saveだけ許す | 必要な時だけ保存できる。操作を増やす | 同意・表示・filesystem同期までを保存窓に含める新しい入口が必要。logout自動保存は止める |

sudoのtimestampを消す、認証の再要求を緩める、といった変更は不要である。
nohup/scriptはRAMの出力先を明示する。GDBusのcookie認証と追加GSettings schemaは、
必要性と発火条件を確かめてから保存先・許可する認証方式を判断する。
XDG_CACHE_HOMEだけをRAMへ移しても、ash、nohup、Trash、D-Bus keyringは解決しない。
backup/recovery fileや利用者が明示保存するdataを、cacheとして一括破棄しない。

## 限界

反復は同一bootの順序固定5 sessionであり、5回の独立bootではない。
RAMのHISTFILEはwriterを止めるための1回の対照で、性能比較ではない。
historyには計測用request commandも入るため、履歴byte数を通常利用の平均としない。
lessはfileを開いてqで戻る操作で、全対話toolの全optionは動かしていない。
強制syncfsは未書込みを見落とさないための診断であり、
rawと同期後の差を全て通常の自然発生量とは扱わない。
SDの物理FTL、実機の電断、LCD、実keyboard、長期idle、shutdown/SIGHUPは未確認である。
今回の0はQEMUの対象区間の値だけで、実SDの無書込みを保証しない。
