# task 59: 初回設定後の遅延commit

この記録は原因調査時点の結果と未実装案を残す。[R54の製品修正と受入れ](2026-12-17-r54-auth-syncfs.md)を後続の記録として参照する。

[実験記録の入口へ戻る](README.md)

- 状態: 原因切分け。同期案は未実装、製品は変更しない
- 関連: [HOME監査](2026-12-17-t59-home-write-audit.md)、[R50](2026-12-16-r50-floor-syncfs.md)

## 目的と事前の判定

HOME監査のfresh初回login後に出た336 sectorsを、login自身のwriteと初期設定の遅延commitに分ける。
各秒のp7・dm-0、Btrfsのgenerationとcommit回数をRAMへ記録する。
各段階の時刻はguest uptimeで比較し、hostの待機秒と混同しない。

判定はwrite増分が0より大きいこととcommit回数の増加を用いる。
login前にも増分が出れば、loginとsudoはその増分の必要条件ではない。
初期format・版下限の同期後、account設定前の待機を対照にして、残ったformat由来という説明も確かめる。
account処理後にinitを45秒止める条件では、後続serviceやS99が実行される前のwriteを分離する。
原因調査であり、速度・一定のsector量・他の機材の上限は判定しない。
通常条件のA/Aとlogin遅延条件を含むfresh imageの5試行を予定する。
因果関係を切り分けるpause条件は各1回とし、性能分布へ転用しない。

## 条件とfixture

基準は`201f1d1bff716081b54081f43ed72601be4fe5a5`。
製品image・kernel・開発用OCIはHOME監査と同じ既存出力を使う。
製品出力のreconfigure・rebuildは行わず、毎回元のfresh diskをコピーする。
SquashFSの写しにS01の毎秒観測、S02・S03・S04・S99の境界観測を加える。
`msd-auth`はsourceの写しに時刻と固定labelだけの診断を加えてcross compileする。
password・hashの内容や入力は記録しない。保存・同期の製品処理は変更しない。
元のproduct binaryと同一という意味ではなく、診断付きのfixtureである。

## 手順

```sh
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- python3 tests/home-write-audit/first_qemu.py --build output-kernel-hardening-product --out output/t59-first-01 --auth-pause 45 --login-delay 70
```

各IDの追加引数は次のとおり。共通のbuild・out引数は上記と同じで、out末尾のIDだけを変える。

| ID | pre-auth pause | post-auth pause | login遅延 | status | host経過秒 |
|---|---:|---:|---:|---:|---:|
| 01 | 0 | 45 | 70 | 0 | 610 |
| 02 | 45 | 45 | 70 | 1 | 1242 |
| 03 | 0 | 0 | 0 | 0 | 521 |
| 04 | 0 | 0 | 70 | 0 | 580 |
| 05 | 0 | 0 | 70 | 1 | 935 |
| 06 | 45 | 45 | 70 | 0 | 688 |
| 07 | 0 | 0 | 0 | 0 | 519 |

引数名は順に`--pre-auth-pause`、`--auth-pause`、`--login-delay`で、値は秒。
02と05の失敗を含む計7回のfresh試行を残し、成功は5件。
03/07は同じ通常条件のA/A、04はlogin遅延、01はpost-auth停止、06はpre/post-auth停止の対照である。
一定負荷の性能測定ではなく、因果関係の切分けに用いる。

観測の最後に診断用syncfsを実行し、その後35秒のcounterも採る。
これは製品修正ではなく、既に自然commitした後の追加writeを調べる対照である。
失敗・中止とrawは成功試行から分けて保存する。

## 再現したwriteと原因

再現した336 sectorsは、初回password設定の`msd-auth`が残したBtrfs transactionの遅延commitに帰属する。
初回loginやsudoが起こしたwriteではない。論理writerは`home()`と`msd_auth_store()`のaccount保存処理である。
336 sectorsの各extentをHOME directoryとhash fileに分配したわけではない。

guest uptime、単位は秒。login欄はmuromi loginと最初のsudoを終えた後の観測であり、password送信そのものの時刻ではない。
最終集計は[CSV](2026-12-17-t59-first-setup-commit.csv)と[入力・終了値](2026-12-17-t59-first-setup-commit.json)へ保存した。

| run | account progress終了 | 直前の不変tick | 増分の初観測 | commit回数増加の観測 | init終了 | login/sudo後 |
|---|---:|---:|---:|---:|---:|---:|
| 01 | 381.133 | 410.38 | 411.57 | 412.95 | 446.20 | 520.40 |
| 03 | 410.145 | 439.94 | 441.15 | 441.15 | 428.69 | 431.78 |
| 04 | 402.486 | 431.43 | 432.56 | 433.73 | 417.21 | 490.84 |
| 06 | 458.798 | 488.30 | 489.52 | 490.71 | 524.90 | 598.98 |
| 07 | 406.479 | 436.05 | 437.45 | 437.45 | 426.87 | 430.33 |

01はaccount直後にinitを45秒止め、loginも70秒遅らせた。
03はpauseもlogin遅延もない。04はloginだけを70秒遅らせた。
03ではlogin後、04ではlogin前に同じ336 sectorsが増えた。
01ではS04終了後の待機中、後続serviceやS99がまだ動いていない時に増えた。
したがってlogin・sudo・後続serviceは必要条件ではない。

成功5件とも、account処理から復帰した後の増分はp7・dm-0各336 sectors、generationは10のまま、commitsは1→2だった。
通常条件03/07ではinit終了から増分初観測まで12.46秒と10.58秒で、login後のidle中に発生した。
全5件で自然commit後の診断syncfsと35秒idleによる追加増分は0だった。

01の詳細は`output/t59-first-01/guest.log:553-613`で照合できる。

| 境界 | uptime | p7 | dm-0 | generation | commits |
|---|---:|---:|---:|---:|---:|
| format・版下限同期後 | 375.50 | 77688 | 11024 | 9 | 1 |
| account直前 | 378.86 | 77688 | 11024 | 9 | 1 |
| account処理から復帰 | 384.55 | 78776 | 12112 | 10 | 1 |
| 遅延writeの途中 | 411.57 | 78840 | 12176 | 10 | 1 |
| commit回数増加 | 412.95 | 79112 | 12448 | 10 | 2 |
| S04後の45秒待機終了 | 429.87 | 79112 | 12448 | 10 | 2 |
| login/sudo後 | 520.40 | 79112 | 12448 | 10 | 2 |
| 45秒idle後 | 565.75 | 79112 | 12448 | 10 | 2 |
| 診断syncfs後 | 566.68 | 79112 | 12448 | 10 | 2 |
| さらに35秒idle後 | 602.01 | 79112 | 12448 | 10 | 2 |

`password-derived`は380.017、`home-done`は380.402、`store-done`は381.093、いずれもresult=0だった。
progressを止める直前は381.125、停止後は381.133で、その後に`Password saved.`を表示した。
不変tickと最初の増分tickから、遅延writeの開始はprogress終了の29.247秒後より後、30.437秒後までの間と分かる。
commit回数の増加を観測したのは31.817秒後である。
account復帰までの増分1088と、その後の336は分けて扱う。
前者の全量がprogress内だったとは、この刻みのblock観測から断定しない。

観測はsleep 1秒のループで、処理時間を含む実際の間隔は1秒より長い。
block・generation・commit回数は別々に読むため同時点のatomic snapshotではない。
途中のp7とdm-0が一時的にずれるsampleも残し、安定した境界間の差分を比較する。
診断tickのserial出力は製品の保存progressとは区別する。

## 反証の対照と失敗

02ではformat・版下限同期後、account開始前に45秒待った。
412.23秒のdata-flow終了、414.05秒のaccount直前、459.33秒の待機終了で、
p7=77688、dm-0=11024、generation=9、commits=1のままだった。
format・版下限の残りが待機中に336 sectorsを出す、という説明はこの区間で支持されない。
その後にaccountを書いた時だけgeneration=10となり、491.94〜493.12秒に336 sectorsとcommit回数増加を観測した。

ただし02は成功試行には数えない。
`store-done`と`progress-ended`はresult=0だが、続いて`msd-auth: operation failed.`、
`Boot stopped. Password setup incomplete. Safe to power off.`を表示し、loginへ進まなかった。
1242秒でsupervisorへSIGTERMを送り、rawと終了値を保存した。status=1、interrupted=15、QEMUは回収済みである。
この試行の正常に採れたpre-auth対照と、起動成功の判定は分ける。
同条件の06は688秒、status=0で完了した。02の失敗errnoは未採取で、TTY競合や製品固有bugとは断定しない。
raw・失敗行をCSVに残し、成功分布へ混ぜない。

06でも407.73秒のformat・版下限同期後から、411.14秒のaccount直前、
456.48秒のpre-auth待機終了まで、counter・generation・commit回数は02と同じ値で不変だった。
password導出457.655、HOME作成458.057、hash保存458.758の後、
458.798秒にprogressを停止した。account復帰462.40秒では78776/12112、generation=10、commits=1だった。
後続initを止めたまま507.73秒には79112/12448、commits=2となった。
login/sudo後598.98秒から、診断syncfs後と最後の680.55秒まで追加writeはなかった。
この成功したpre-auth対照でも、既に同期したformat・版下限を遅延336 sectorsの説明から外せる。

05は空領域の読取り検査中、約427 MBを読んだ後に`Boot stopped. Safe to power off.`で停止した。
その時もp7=0、dm-0・Btrfsはabsentで、account処理に到達していない。
935秒でsupervisorへSIGTERMを送り、status=1とrawを保存した。
停止errnoと負荷との因果は未確認である。通常条件の07はstatus=0、519秒で完了した。
一部の試行は最大3 guestが重なり、07は単独実行とした。固定負荷での速度比較ではない。

HOME監査の原runでは初回login後に78776→79112、12112→12448の336 sectorsを観測した。
今回の再現は同じcounter水準を通り、loginを動かしてもaccount終了後に同じ増分が出た。
原run自身にはtransid/commit診断がないため、過去の個々のblock requestの同一性を証明したという意味ではない。

## 到達した製品コード

1. [S04msd-auth](../../board/cardputerzero/rootfs-overlay/etc/init.d/S04msd-auth)が初回の`msd-auth initialize`を実行する。
2. [auth-main.c](../../package/msd-data-unlock/auth-main.c)の初期化処理がpasswordを導出し、`home(data)`、`msd_auth_store(data, hash)`を順に実行する。
   診断はその呼出しの前後だけに加え、両処理の成功と同一PIDを採取した。
3. `home()`は`/data/home/muromi`の作成・mode・owner設定とdirectory fsyncを行う。
   [auth-state.c](../../package/msd-data-unlock/auth-state.c)の`msd_auth_store()`は
   `/data/etc/msd-auth/muromi.hash`を一時file、file fsync、rename、directory fsyncで保存する。
4. `publish()`の出力はRAMの`/run`である。
   account保存後には/data全体のsyncfsがなく、`ui.progress(..., false)`で表示を終えて復帰する。
5. その後、generation=10のままcommit回数が1→2となる時に336 sectorsが増える。
   01の待機で後続serviceの実行前に切り分け、02のpre-auth待機でformat由来という対案を確かめた。

初期formatと版下限は[boot-main.c](../../package/msd-data-unlock/boot-main.c)の`filesystem()`内で
`rauc-version init`の後に`msd-syncfs /data`を既に待つ。
その同期より後のaccount保存が今回の対象であり、R50の修正漏れと同じcallerではない。
sudoのtimestamp等は/runで、今回もsudo前に同じ増分が出ている。
最終statではhashとhomeのctime/mtimeはaccount作成時刻のまま、HOME内にhistoryはなかった。

kernel sourceのBtrfs `transaction_kthread()`はcommit intervalを過ぎたrunning transactionをcommitする。
このimageの`/data`はnoatimeで、commit間隔の変更はなく既定30秒である。
観測した約30秒後のcommitと整合するが、kernel threadのPIDやblockごとの発行元をtraceしたわけではない。
generationはsysfsのfilesystem generationで、disk superblockのlast committed transidを毎秒読んだ値ではない。
`commit_stats`から採ったのはcommits回数で、commit所要時間の全fieldではない。

## 規則の扱いと修正案（未実装）

03は製品のinit progress終了後のidleでもwriteが出る。
利用者の操作や保存progressが終わった後に永続writeを残すため、AGENTS.md §10の**未対応**としてR54へ記録する。
file/directory fsyncがあることと、後続のfilesystem transaction commitまでprogress内に収まることは同義ではない。
この観測からpasswordのfsync耐久性が失われているとは判断しない。

提案は、`msd-auth`が/dataを変更した経路で、**progressを止める前にfilesystemの同期完了を待つ**ことである。
既存のdata fdへの`syncfs(data)`、または`msd-syncfs /data`と同等の処理を候補とする。
S99やlogin後への一律sync追加ではaccount保存の表示範囲を直せない。
通常の認証読取りだけの経路には追加しない。

実装時は成功時だけでなく、HOME作成やhash保存の途中失敗・中断・一時fileの削除後にも、
既に変更したdataの同期を表示中に待つ必要がある。
同期失敗を成功表示へ変換せず、boot停止・中断保留・error伝搬の既存契約を保つ。
password変更とrecovery resetも同じ保存経路なので回帰対象とする。
受入れはhostの順序・同期error・部分失敗試験に加え、fresh・再起動・変更・resetで
progress終了後45秒以上のp7/dm-0増分0と、回復不要の通常bootを確認する案である。
今回は修正を試作しておらず、診断syncfs後の0を修正案の効果と扱わない。
R53のshell history方針とは独立であり、その利用者判断は変更しない。

## 保全と限界

元のSD imageのSHA-256は`f6346a5d13df57f87056b4c7b3313707b17c0a83a9e9b7822512d5bb28a4e25b`。
元p5のSquashFS全長と`images/rootfs.squashfs`をbyte比較し、auth source 13件もHOME監査のhashと照合した。
imageの由来commitは`c0d58dae1aa8c6231fc57fa70f9149d8c23bbb12`で、基準commitからの製品rebuildではない。
QEMUは11.1.3、kernelはHOME監査と同じ6.18.64-v8である。
OCIのimage IDは`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
各試行のinputsには診断source・実行file・SquashFS・kernelのhashを残し、raw logのhashは集計JSONへ保存する。
01はpre-auth境界を追加する前のfixtureで、runnerの原本の写しは保存できていない。
生成したauth sourceとinputsのhashは保持し、02以降は実行時のrunnerとobserverも各outputのfixtureへコピーした。
01のrunner全体の完全再照合は未確認とし、03・04・06の保存済みfixtureでも原因を照合する。

集計の再実行は未作成のout名で次のように行う。既存outは上書きしない。

```sh
python3 tests/home-write-audit/first_report.py --out output/t59-first-replay.csv --minimum-success 5 output/t59-first-01 output/t59-first-02 output/t59-first-03 output/t59-first-04 output/t59-first-05 output/t59-first-06 output/t59-first-07
```

raw・入力・終了値・診断source・実行fileの219 memberを
`output/t59-first-setup-evidence-02.tar.gz`へ保存し、全memberを読み戻してhashを照合した。
disk imageと秘密のhash file内容はarchiveに含めない。
archive 01は検証script自身の絶対pathとtarのmember名の違いで読戻し照合に失敗した。
01を保持したままscriptのpathを相対化して02へ再梱包し、rawは書き換えていない。

```text
SHA-256: 0faa690675f4a7313b620b547a733a1f1220f67150d190460cfe4500de71b984
T59F_DATA runs=7 failures=2 rows=3079
T59F_VERIFY=PASS runs=7 success=5 failed=2 raw_hashes=matched auth_source=matched delayed_p7_dm0=equal post_sync_delta=0 archive_members=219
```

host試験は`python3 tests/home-write-audit/run.py`で13件成功した。
sourceの不一致、空・不完全な成功、非有限・負・非単調な観測、失敗の保持、重複ID、上書きと成功件数不足を検査する。
初回集計のCSVは既定CRLFのためdiff検査で指摘を受けた。
writerへLFを指定して同じrawから再集計し、全セルとmetadataの一致を確認した。元の集計もoutputへ保持した。

実SD・FTL・電断・実LCD/keyboard・長期idle、kernel request単位の内訳は未確認。
QEMUのcounter 0は物理SD内部の無書込みを保証しない。
02の終了時errorは原因未確定であり、正常な保存の修正案で解消すると約束しない。
