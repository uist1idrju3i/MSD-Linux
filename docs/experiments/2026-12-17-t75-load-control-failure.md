# task 75: 負荷下のWi-Fi制御失敗

## 計画

基準はR51の58c4bf7。製品は変更せず、run 19～24と逐次dualの生logを比較する。
task 68の`dual-product-wpa2-01`も比較する。
接続操作、firewall再検査、supplicant制御、fixtureのSTATUS確認を分ける。
診断は試験時のRAMに限定し、時刻・戻り値・errno・操作種別だけを記録する。
SSID、password、PSK、command本文、reply本文は追加logへ出さない。

既存logで不足する場合は6並行を1組、同じ診断で逐次を1回実行する。
性能分布の推定ではなく失敗経路の特定なので、逐次1回は到達経路の対照として使う。
製品側の失敗と、その後のfixtureの失敗を時刻付きで区別できることを判定基準とする。
原因候補を否定するため、fixtureの310秒待機と製品・helperの終了順も照合する。
過去runに内部traceがなければ、新しい再現だけで過去の内部原因を確定しない。

## 既存logとsource

R51の19～24は全て`guest.log:83`でS45が100%になり、
`:101`で製品の`Control unavailable`、`:104`でhelperの追加確認が失敗する。
製品の表示上は全てattempt 0/3、elapsed 2秒であり、認証3試行の完了ではない。
絶対uptimeのmarkerは旧接続操作にはなく、遡って補完しない。

| run | QEMU全体の秒数 | helperの追加確認 |
|---|---:|---|
| r51-parallel-19 | 396 | control connect: Connection refused |
| r51-parallel-20 | 397 | control connect: Connection refused |
| r51-parallel-21 | 402 | control timeout: Connection timed out |
| r51-parallel-22 | 397 | control connect: Connection refused |
| r51-parallel-23 | 394 | control connect: Connection refused |
| r51-parallel-24 | 395 | control send: Connection refused |

`tests/msd-network/hwsim-manage.h:99-121`はclientの終了を待った後、
成功・失敗にかかわらず正のcaseでsupplicantへSTATUSを送る。
`tests/msd-network/hwsim-fixture.c:110,126-134`のdieが上表の文言を出す。
最後のtimeoutだけを見て、製品clientの期限と取り違えない。
helperの310秒待機が最初に切れたという仮説には、製品がelapsed 2秒で
既にCONTROL_FAILEDを表示していることが反証となる。
sudo/loginの拒否ではなく認証済みadmin command内のmanageまで到達している。

製品の`begin()`は`package/msd-network/wifi.c:695-696`で
interface選択、firewall確認、LOG_LEVEL要求を短絡評価する。
CONTROL_FAILEDの表示だけではこの3つを区別できない。
firewall clientのreply待ちは同`:405-419`の3秒、
supplicantのcommand待ちは同`:328-337`の2秒である。
monitorの稼働中検査は`package/msd-network/monitor.c:71-74`の2秒。
`:155-165`ではCHECK_CONNECTを通常検査へ送り、失敗を呼出し側へ返す。
mainはその失敗で停止処理に入り、launcherのsocketを閉じて子を終了する。

逐次R51の`output/r51-dual-02/guest.log:178`では
同じhelperのWPA2 caseが14秒でPASSした。
task 68の`output/dual-product-wpa2-01/guest.log:2314,2319`も
製品のCONTROL_FAILED後にhelperのSTATUS timeoutという同じ表示順である。
ただし旧task 68に内部の検査traceはなく、同じ内部原因という判定は保留する。

## 診断条件

同じseedとR51の`output/r51-build-03`を使用する。rootfsのSHA-256は
`74f657b0e6d297460bb905c92bd7a6cd7265849cf92a8c8ae4e6e251450aad31`、
kernelは`be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19`。
OS・QEMU・compilerの条件は[R51の記録](2026-12-17-r51-monitor-initial-check.md)と同じ。
build treeはwarmで再configureせず、各runで同じrootfsをseedの新しい写しへ配置する。
製品全体の再buildではない。旧seedの版下限回復を通常操作の書込みとは扱わない。

`--holdover-control-diagnostics`はstartup-onlyで省略されていたmanageを戻す。
monitorとwifiのsourceの写しへ戻り値・時刻の診断を差し込み、RAM上でbind mountする。
製品の2秒・3秒・300秒等の期限と再試行は変えない。
helperにはSTATUS確認前のchild終了状態だけ追加する。
raw wait statusはexit codeとは別の表現で、例えば256は終了1を表す。
成功したsyscallのerrnoは以前の値が残るため、成功時のerrnoを失敗とは読まない。

```sh
python3 tests/msd-network/dual_nts_qemu.py \
  --build output/r51-build-03 --fixture output/wpa-2.12.2-hwsim \
  --seed output/wpa-2.12.2-hwsim/disk.img \
  --ntpd output/nts-work/host-tools/sbin/ntpd --auth wpa2 \
  --subnet 172.30.172.0/24 --out output/t75-sequential-02 \
  --holdover-config baseline --holdover-startup-only \
  --holdover-monitor-diagnostics --holdover-control-diagnostics
```

並行01～06ではsubnetを173～178、出力先を`output/t75-parallel-01`～`06`へ変える。
network・socket・disk・RAM logはrunごとに分離する。
NTSの4 serverは旧fixtureと同じ負荷条件を維持するため起動するが、
setupで終了するのでNTS同期や公開networkの受入れには使わない。

最初の`sequential-01`はguest起動前に、診断log一覧の置換を2回適用して
source drift例外になった。置換を1回へまとめ、別の出力先で再実行した。
この構築失敗を製品の失敗や可用性の標本へ含めない。

## 再現結果と因果関係

新しい6並行はS45成功6/6、接続成功2/6、接続前のfirewall検査期限切れ4/6だった。
逐次sequential-02は191秒で終了0、接続操作も成功した。
guestのuptimeを秒で示す。gate列はwifi側のfirewall clientの待機時間であり、
monitor側の子の期限とは開始点・終了点が少し違う。

| run | manage開始uptime | gateのms | monitorの検査開始→kill | child | helperを含む終了uptime |
|---|---:|---:|---|---|---:|
| sequential-02 | 153.76 | 828 | killなし | 成功、16秒 | 169.78 |
| parallel-01 | 375.98 | 2196 | 377.142→379.153秒 | 終了1、3秒 | 380.14 |
| parallel-02 | 392.34 | 1674 | killなし | 成功、16秒 | 408.53 |
| parallel-03 | 403.81 | 576 | killなし | 成功、15秒 | 418.31 |
| parallel-04 | 387.51 | 2182 | 388.816→390.854秒 | 終了1、3秒 | 391.36 |
| parallel-05 | 379.08 | 2117 | 380.335→382.377秒 | 終了1、3秒 | 393.00 |
| parallel-06 | 383.23 | 2082 | 384.581→386.591秒 | 終了1、3秒 | 387.30 |

新しいparallel-01の`output/t75-parallel-01/qemu/guest.log`で次を確認した。

| 行 | 証拠 |
|---|---|
| 83 | S45の100%表示 |
| 85 | manage開始、uptime 375.98秒 |
| 404 | CHECK_CONNECTであるoperation 2をmonitorが処理、377142ms |
| 405 | 379153msでfirewall子のprocess groupへSIGKILL成功。差は2011ms |
| 406 | waitpidのraw status 9。子のSIGKILL終了 |
| 407～410 | launcherへ停止signal、子の回収 |
| 411 | wifiのsupplicant control-openは成功 |
| 412 | firewall-checkが2196msで失敗。LOG_LEVEL要求の記録なし |
| 106 | clientはstage 2、raw status 256で既に終了1。fixture待機は3秒 |
| 107～108 | その後のhelper STATUS connectが拒否され、manage終了1 |

この経路はsourceのgate選択・2秒期限・停止dispatchと診断の両方で到達を確認した。
同じ2秒killは新しい04・05・06にもある。
一方で新しい02・03と逐次対照は同じsource・期限でgateを通り、
LOG_LEVELも17～21msで成功した。計測器が常に失敗を起こすという説明への反証になる。
負荷の有無で成功率が変わるが、診断を追加したrunを旧6失敗と同一の標本にはしない。

新しいparallel-05はtask 68に似たtimeout表示も再現した。
`output/t75-parallel-05/qemu/guest.log:407-415`でgateの2秒killと失敗を確認し、
`:106`ではuptime 382秒でclientが終了1、`:107`でhelperがtimeout、
`:108`では393.00秒まで進んでいる。
つまり約10秒のSTATUS待ちは、製品clientが失敗した後の別の待機である。
単にhelperの待機を延ばしても、このclientの失敗は直らない。

## 分類と次の判断

新しい失敗4件の主因は製品monitorの稼働中firewall検査の2秒期限である。
supplicantの2秒command期限やWi-Fi clientの3秒gate待ち、DHCP取得期限、
sudo/login、fixtureの310秒待機が最初に切れた経路ではない。
LOG_LEVELへ進む前なので、WPA2認証やdhcpcdのaddress取得を開始した失敗でもない。
nft/awkの内部のどこが遅かったか、実機の通常負荷でも起こるかは未確認である。

これはfixtureだけのtimeoutではなく過負荷時に製品の可用性が低下する問題である。
一方で、検査を完了できなければnetworkを止める安全側の動作自体は仕様どおりである。
旧R51の6件も同じ候補が強いが、旧runには内部traceがない。
task 68も同じhelperのSTATUS timeout経路と2秒時点のCONTROL_FAILEDまでは確認できるが、
旧runの内部原因まで同じとする根拠は不足する。

修正候補は次の2つに分ける。

1. 製品は検査の実行回数・fork/exec・snapshot処理を調査し、2秒以内に収める案を優先する。
   検査の省略・markerだけの許可・fail-openにはしない。
   それでも稼働中の期限を延ばす場合は、異常時の停止が遅れる。
   R51で利用者が維持を指定した2秒を変えるため、利用者判断が必要である。
   今回のlogだけで新しい秒数や上限は提案できない。
2. fixtureはclient失敗時にSTATUSを続けず、失敗と一次診断を先に返すと誤認を減らせる。
   機能の受入れは逐次、6並行は過負荷での安全側停止の別試験として扱う案もある。
   ただし逐次化を製品修正や旧失敗の解消とは扱わない。

このbranchで製品、fixtureの期限、失敗後の既存STATUS動作は変えていない。
後者を変える場合も本来の失敗を成功として扱わないことが条件である。
R52で可用性の改善と実機の負荷条件を継続追跡する。

## 検査と保存

```text
Ran 4 tests in 1.272s
OK
Ran 14 tests in 0.309s
OK
R48_STARTUP_DATA rows=1 failures=0
Ran 28 tests in 0.134s
OK
T75_VERIFY=PASS runs=16 new_parallel=6 startup_success=6 connect_success=2 connect_gate_timeout=4 sequential_success=1 payload_logging=none
```

順に`tests/msd-network/t75_test.py`、`r48_nts_test.py`、`dual_test.py`を
`docker/msd-dev python3`で実行した。
sourceの写しのcompile、期限の保持、空・不正sourceの拒否、shell構文、
payloadを含まないlog書式とerrno保持を検査した。
製品無変更のため93件の製品host試験とfull dualは今回は再実行していない。

同名の[CSV](2026-12-17-t75-load-control-failure.csv)に246行の終了状態・診断・行番号、
[JSON](2026-12-17-t75-load-control-failure.json)に16 runの入力hashとlog hashを保存した。
lineはraw LFで数え、PTYのCRを別の改行と数えない。
CSVは各guest.logからT75・R48_MONITOR・HWSIM_CASEのmarkerと上記の固定エラー文を抽出した。
成功markerよりrun全体の終了状態を優先する。

証拠は`output/t75-load-control-evidence-01.tar.gz`の140 file。
SHA-256は`31e1f1142c5716e1ae5de7f7a27c9e3e3b77bc331f687a974548c29d06382136`。
CA/serverのprivate keyやdiskはarchiveへ入れていない。
診断はRAMのみであり、追加の永続fileや通常製品へのhookはない。
今回の失敗区間には開始counterがなく、最終counterだけから増分0とは主張しない。
実機・SD/FTL・電断・LCDの視覚確認は未実施である。
