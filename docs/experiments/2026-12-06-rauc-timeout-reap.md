# RAUC helperの停止・回収の修正後の反復

- 状態: 完了
- 日付: 2026-12-06
- 担当: Devin
- 関連: [修正前のCI失敗の調査](2026-12-06-pr335-ci-flake.md)

## 目的と採否の基準

watchdogとprogressの起動前・子PID保存前の停止要求を取りこぼさず、
入口の終了時に子孫を残さない。timeout後のcleanupは正常停止で中断しない。
旧版を拒否する負の対照、既存のHTTPS・猶予・cleanup・progress・lockの試験を通す。
command-driverの負の対照は、製品のcommand()を変えずに確実に失敗するfixtureへ移す。

修正後のRAUC URL試験とcommand-driverの5 scenarioを、追加負荷なしと
CPU 0・1上のbusy loop 2本の条件で各50回ずつ実行する。
すべて終了0と成功markerが必要で、失敗・欠損が1回でもあれば採用しない。
両条件は直列で実行し、既存の入力・回収・集計の対照を事前に行う。
初回や失敗の行を除外せず、失敗時は別の出力先で再試行する。

## 条件と手順

基準はorigin/mainの`edf8dae05d64957726a08e2659a77325441c32b6`。
修正前の077a1bbと66f2d53の測定値・SHA-256一覧は変更しない。
imageは`msd-dev:pr335-ci`、digestは
`sha256:092b1273687decb9cf0fe29a13b2c5c4dd4f5ab53a69655009da9777b89b63a6`。
Debian 13.7、GCC 14.2.0、Python 3.13.5、host kernelは`7.0.0-44-generic`。
QEMU・Buildroot・製品build・ccacheは使用しない。
2条件とも同じ引数でcommand-driverをcompileする。

[既存のrunner](../../board/cardputerzero/tools/bench/pr335-ci-flake.py)を変えずに使う。
`--root /work`、`--load idle`または`busy`、`--count 50`を指定する。
commit、入力・binaryのSHA-256、affinity、CPU時間、正確なargvは各metadata.jsonへ保存する。
出力は新規の`output-rauc-timeout-reap/`に分ける。

## 結果

実行commitは`e1184b8b5a0f54823cb7bdae0d0d2384b0c20672`。
[原票CSV](2026-12-06-rauc-timeout-reap.csv)は600行で、
各case・条件に1〜50の重複・欠損がないことを照合した。
すべて終了0、成功markerあり、試行後の強制回収0、`cleanup_ok=true`である。
入力hashは実行前後で一致し、集計時のsourceとも一致した。

| 追加負荷 | RAUC成功 | RAUC失敗 | command-driver成功 | command-driver失敗 |
|---|---:|---:|---:|---:|
| なし | 50 | 0 | 50 | 0 |
| 2 CPU・busy loop 2本 | 50 | 0 | 50 | 0 |

command-driverは5 scenarioを各50回実行した。
表の成功は5 scenarioすべて成功した組を数える。
`output`、`empty`、`open-fail`、`child-fail`、`legacy-negative`はいずれも各条件50/50成功した。

壁時間は監視とprocess起動も含む。秒を小数点以下3桁に丸めた値を次に示す。

| case | 負荷なしの中央値（最小〜最大） | 負荷ありの中央値（最小〜最大） |
|---|---|---|
| RAUC URL | 1.304（0.265〜1.367） | 1.506（0.501〜2.511） |
| output | 0.202（0.202〜0.202） | 0.232（0.208〜0.236） |
| empty | 0.202（0.201〜0.202） | 0.232（0.208〜0.234） |
| open-fail | 0.202（0.202〜0.202） | 0.217（0.204〜0.234） |
| child-fail | 0.202（0.202〜0.202） | 0.232（0.208〜0.234） |
| legacy-negative | 0.102（0.102〜0.102） | 0.116（0.108〜0.134） |

## 修正と負の対照

入口はgroupへの一度きりのTERMに頼らず、RAM上のstop fileを作り、
helperのPIDへTERMを送って終了を待つ。
helperは起動時・子PID保存直後・wait終了後に停止要求を調べる。
trapはcancel flagだけを立て、sleepのPIDを保存してから停止・waitする。
watchdogのstdioとlock FD 9は、helperのexecより前に閉じるか`/dev/null`へ向ける。
progressも同じ停止・回収方式にしたが、表示文言とcallbackは変更していない。
追加のstop fileは既存の`/run/msd-rauc`内であり、永続storageへの書込みは増やしていない。

期限到達後は従来どおりmarkerを作ってsignalを無視し、
resource snapshot、RAUC本体へのTERM、猶予、再snapshot、groupの停止へ進む。
正常停止の要求ではこのcleanupを打ち切らない。
HTTPS制限、10秒の本番猶予、cleanup・lockの契約は変更していない。
正常停止のSIGKILLは自分のtimerのsleepだけに送る。
cleanup失敗時に再起動まで残す意図的なlock-holderも従来どおりである。
子孫0の検査は正常終了・中断時にhelperやそのsleepを残さないことを調べた。

[回帰試験](../../tests/rauc-update/lifecycle.py)は実際のexec前の待ち合わせと、
helperの写しへのsignal挿入で順序を固定する。
製品に測定hookは入れない。subreaperが入口終了直後の子孫とFDを保存し、
外側のProcessScopeが失敗時も回収する。
故意にpipeを持つsleepを残す負の対照は、検出器が拒否した。

旧版は077a1bbのworktreeから製品sourceを読み、
同じ回帰試験3件だけを実行した。これは50回の正式CSVとは別である。

| 旧版の状態 | 結果 |
|---|---|
| watchdogの子PID保存前にTERM | 入口は終了0だがsleep 1800とpipeが残り、失敗 |
| group作成前に親から停止要求 | 8秒の試験期限を超え、失敗 |
| progressの子PID保存前にTERM | 入口は終了0だがsleep 1とpipeが残り、失敗 |

```text
Ran 3 tests in 11.433s
FAILED (failures=2, errors=1)
```

修正版の7件はすべて成功し、終了直後の子孫0を確認した。
command-driverの負の対照は、read端を開いたまま誰も読まないnonblocking pipeを満杯にする。
SIGPIPEではなくEAGAINとstdio errorを検査する。製品のcommand()は変更していない。

## 指定検査

指定image内で次を実行した。負の対照で意図的に出すerrorは、試験の失敗とは分けて扱った。

| command | 結果 |
|---|---|
| tests/rauc-update/run.sh | lifecycle 7件、入口45件（skip 1）、size 2件、meter 53件、matrix 16件、transport 8件（skip 7）。終了0 |
| tests/rauc-backend/run.sh | scope 11件、stress 7件、image 4件、backend 82件（skip 1）。終了0 |
| tests/msd-data-unlock/run.sh | real libcryptsetupを含み、終了0 |
| ShellCheck | 追跡script全体で終了0・出力なし |

privilegedなkernel mount試験と、別途network-enabled host RAUCを要するtransport試験はskipした。
実際のQEMUは起動していない。meterやbackendのQEMU表示はfake subprocessによるhost試験である。
最初に追加したlifecycle 5件の予備検査も成功した。その後progressの2件を加え、7件を正式suiteで実行した。

## 再実行と原票

負荷なしの条件全体は92.006秒、負荷ありは131.157秒だった。
負荷ありのbusy loop 2本の合計CPU時間は229.13秒で、実際に負荷が動いたことを確認した。
無負荷は意図したbusy loopなしの意味で、共有host全体の完全なidleではない。

```sh
for load in idle busy; do
  MSD_DEV_IMAGE=msd-dev:pr335-ci docker/msd-dev python3 \
    board/cardputerzero/tools/bench/pr335-ci-flake.py \
    --root /work --output "/work/output-rauc-timeout-reap-replay/$load" \
    --commit e1184b8b5a0f54823cb7bdae0d0d2384b0c20672 \
    --image sha256:092b1273687decb9cf0fe29a13b2c5c4dd4f5ab53a69655009da9777b89b63a6 \
    --load "$load" --count 50
done
```

指定commitをcheckoutし、同じdigestのimageを使う。
rawは`output-rauc-timeout-reap/`の`idle/`・`busy/`にある。
各directoryにmetadata.json、results.csv、case別のlog・snapshot・process回収報告を保存した。
`checks/`には指定suiteと旧版の負の対照のlog、`summary.json`には集計を保存した。
失敗・捨てた正式試行はない。各条件の既知の失敗対照と成功対照2回は正式CSVへ混ぜていない。
既存の出力先はrunnerが拒否する。
原票の[SHA-256一覧](2026-12-06-rauc-timeout-reap.sha256)も残す。
集約CSVはgitの空白検査に合わせて改行だけLFに統一した。
旧CSVの全1,201行、新CSVの全601行について、headerを含むfield値と行順が変わらないことを照合した。
旧CSVのCRLFの原本は`checks/pr335-aggregate-original-crlf.csv`にbyte単位で一致する写しを保存した。
各試行のraw log・results.csvと、旧SHA-256一覧は変更していない。

## 結論と未確認

今回の条件では両試験の失敗は0回だった。
旧版で失敗する起動・PID保存の境界と、子孫・FDの検出も確認した。
50回の成功はCIや別kernelで失敗しないことの証明ではない。
実RAUCのHTTPS streaming、実機、LCDでの表示、QEMUでの製品動作は未確認である。
過去の測定値・SHA-256一覧と当時の結論は書き換えていない。
