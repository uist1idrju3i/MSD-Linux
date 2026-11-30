# RAUC⑥b全matrixの測定器Review対応

## 対象と保存した記録

PR #327の基準は`85de843d73e6b555e9a551edbe462910f3feae42`。
[全matrixの記録](../2026-11-30-rauc-streaming-matrix.md)にある測定値、判定、CSV、JSON、抜粋、全文logのhashは変更しない。
以下は今後の実行を扱う測定器の修正である。製品codeの変更、手元での追加build、追加のQEMU測定は行わない。

## 修正とhost試験

| 指摘 | 変更 | hostでの確認 |
| --- | --- | --- |
| 割込みを失敗として扱い、次のVMを起動する | supervisorが保存した割込みを呼出し側へ伝える。試行のstatusを`interrupted`、matrixの停止理由を`interrupted`として保存する | 直接のKeyboardInterruptと、supervisorが非0へ変換した割込みの両方で、実行は1試行だけとなる |
| 準備とcopyが全体の期限から外れる | fixture・index・diskの準備、copy、hash、DTBの生成を、残り時間で監視する別processで実行する。期限か割込みで、そのprocess groupをTERM・KILLし、workerを回収する。seed・runの起点をcopyの前へ移す | fixtureとindexへ同じ期限を渡す。copy中のseedとrun、停止しない外部commandを期限で止め、VMを呼ばない。外部commandが実行状態で残らないことも確認する |
| 429より前の中止で記録を書き出せない | 欠損した試行は`unstarted / 未実施`としてCSVとmetadataに記録する。429のHTTP logがなければtiming CSVはheaderだけとする。全fileを同じfilesystemの一時directoryへ書き、完成後にrenameする | 試行が0本でも31本分の未実施を出力する。途中の書込みエラーでは公開先を残さず、同じ出力先へ再実行できる。完成済みの出力先は引き続き拒否する |
| host試験が実際の空き容量に依存する | matrixのhost試験ではdisk usageをstubに置き換える | 通常は20 GiB、容量guardの負の対照では0 bytesとして、VMを呼ばないことを確認する |
| guardで止めても終了0となる | 予定数に届かない場合、停止理由がある場合、中断した場合は終了非0とする。全試行の記録が完了した場合は、個々の判定が失敗でも従来どおり終了0とする | 予算guardで全試行を止めたmainの終了値、容量guard、割込み、完了・未完了の終了値を確認する |

再現するhost試験は次の2本。実際のQEMUを起動する試験ではない。

```sh
docker/msd-dev python3 tests/rauc-update/streaming-qemu.py
docker/msd-dev python3 tests/rauc-update/streaming-matrix.py
```

出力は次のとおり。完全な既存データを書き出した10 fileは、修正前の公開済みfileとbyte単位で一致した。公開済みのfileは再生成した写しで置き換えない。

```text
Ran 42 tests in 7.827s
OK

Ran 12 tests in 0.049s
OK

Exported: 31 matrix trials; 1 retry; 297 log hashes
Complete recorded dataset: all 10 regenerated public files remain byte-identical
```

期限による中断にはworkerを停止・回収するための短い後片付けが付く。準備中の中断・期限切れは`termination.json`に保存し、終了値を非0とする。
このhost試験を、修正後のQEMU測定、実機の電源断、tryboot、LCDの確認とは扱わない。

## 追加のReview対応

この節は`3d7c918`までの対応である。signalの保留方法とTimeoutErrorの分類は、末尾の再指摘対応で改めた。

| 指摘 | 変更 | hostでの確認 |
| --- | --- | --- |
| 準備中のSIGTERMでworkerが残る | SIGTERMとSIGINTを中断として扱い、workerのprocess groupをTERM・KILLして回収する。回収中はsignalをblockし、回収後に受け取る。元のhandlerとmaskは復元する | 実際のhost processへSIGTERM・SIGINTを送る。TERMを無視する子processも停止し、workerが回収され、元のhandlerが復元されることを確認する。回収中に届いたTERMも、中断として伝わる |
| seedの起動待ち期限切れが通常の失敗となる | supervisorのstatus 124とTimeoutErrorを専用のMeasurementTimeoutへ変換する | 通常の失敗と区別する。seedの期限切れでmainが124となり、理由と停止時刻を保存することを確認する |
| 公開用の記録に停止理由がない | 準備中のtermination.jsonをmetadataへ取り込む。matrixの停止時刻もcompletion.jsonへ保存する。stopped_epochはUnix秒である | 中断・期限切れ・容量不足について、理由と時刻が公開用のmetadataへ残ることを確認する |
| 試験した版とimageが不明 | 次節に試験したHEAD、imageのtagとIDを記録する | 試験の前にHEADとimageを照会し、同じHEADのままhost試験を実行する |

## 試験した測定器とimage

前節の42件・12件は、実行時HEADが`85de843`の作業treeに修正を加えた状態での試験であり、そのsourceは`650bc539202cc9eea55889eaed3a1481141a3c26`に収録した。冒頭の`85de843`は比較の基準で、未修正のHEADを試験したという意味ではない。

追加対応後はcodeとhost試験を先にcommitし、追跡fileの差分がない状態で次を確認した。

- 試験したHEAD：`ba99eb3ff3ce92da075bb40f079b796c146e0b6c`。
- `docker/msd-dev`のimage tag：`msd-dev:local`。
- image ID：`sha256:d36ae25cd56a7fd4e1354a22fa5c38b3eaacc15f317a97e2065936d265c62e74`。
- tagとIDは`docker image inspect`で照会した。実行したcommandは前節と同じ2本である。

```text
Ran 45 tests in 7.517s
OK

Ran 15 tests in 0.069s
OK
```

この節の追記は試験後の文書だけの変更である。追加のQEMU測定、手元でのbuild、記録済みの測定値の書換えは行っていない。

## 3d7c918への再指摘と最終のhost試験

| 指摘 | 変更 | hostでの確認 |
| --- | --- | --- |
| QEMUの終了猶予切れを測定の期限切れと扱う | supervisorが失敗した段階を`failure_phase`へ保存する。終了段階の失敗は`QemuShutdownError`、測定の期限切れは`MeasurementTimeout`とする。seed準備と単体CLIの終了値は、それぞれ1と124で区別する | 実際のhost processをQEMUの代わりに起動し、quit後に終了しない状態を作る。測定の残り時間があっても、shutdownの失敗として保存・回収する。通常の期限切れ、終了値、公開する停止理由も別に確認する |
| thread併存時にworkerの回収を途中で抜ける | handlerではsignalを記録するだけとし、待機中の安全な位置で中断へ変換する。待機は0.1秒単位で確認する。回収中に届いたsignalは、process groupへのTERM・KILLとworkerの回収を終えてから伝える | 実subprocessの親へSIGINT・SIGTERMを送る場合と期限切れを、HTTPS threadの有無の両方で確認する。TERMを無視するworkerと子processを停止し、workerが回収されることを確認する |
| HTTPS threadを動かしたsignal試験がない | 実際のTLS応答が返る状態で、上記の中断・期限切れ試験を追加する。serverの後片付け中にTERMが届く試験も追加する | fixtureのCAで検証したHTTPS Range要求が成功してから親へsignalを送る。終了後のsocketの閉鎖とhandlerの復元を確認する。serverの後片付け中のTERMは、socketとthreadの終了後に伝わる |

`3d7c918`のsourceへ回帰試験だけを加えると、別threadに届いたTERMで回収の`join`が1回で途切れた。
main threadだけの`pthread_sigmask`では、別threadに届いたsignalによるPython handlerの実行を防げなかった。
この負の対照は回収ループの再現であり、実workerの残存を観察したものではない。実subprocessを使う停止・回収の試験は、修正後に別途行った。

```text
AssertionError: 1 != 3
Ran 1 test in 0.004s
FAILED (failures=1)
```

最初に追加したHTTPSの正の対照は、Range headerを付け忘れて416となった。headerを付けて修正した。fixtureのRange制限は緩めていない。
修正は`2028d857f17adc1c07da2611af58d38658d10416`、試験のheader修正は`52ef984dbee3e712218b1c039c7dc2d130004f48`に収録した。
保留signalの取出しと新着signalの競合を避ける変更は`020dc8e66300efb9b7665bc202a6921d7c0b1ab5`に収録した。
最終の2本のhost試験は、codeとhost試験がHEAD `020dc8e66300efb9b7665bc202a6921d7c0b1ab5`と一致する状態で実行した。作業treeの差分は本Review記録への追記だけだった。
imageは前節と同じ`msd-dev:local`で、IDは`sha256:d36ae25cd56a7fd4e1354a22fa5c38b3eaacc15f317a97e2065936d265c62e74`だった。

```text
Ran 50 tests in 17.532s
OK

Ran 16 tests in 0.076s
OK
```

共通のboot supervisorを変更したため、次の既存host試験も実行した。この2本の実行時HEADは`2028d857f17adc1c07da2611af58d38658d10416`である。
その後のcode変更は、上記のHTTPS試験へのRange header追加と、保留signalの取出しの変更だけである。共通のboot supervisorのsourceは変えていない。

```sh
docker/msd-dev python3 tests/qemu-boot/run.py
docker/msd-dev python3 tests/rauc-backend/run.py
```

```text
Ran 26 tests in 12.360s
OK

Ran 75 tests in 7.489s
OK (skipped=1)
```

追加のQEMU測定、製品build、記録済みの測定値の書換えは行っていない。host試験の停止・回収を、実QEMUや実機での追加確認とは扱わない。

## 58d102aへの追加指摘

| 指摘 | 変更 | hostでの確認 |
| --- | --- | --- |
| disk照合の期限切れがQEMUの終了失敗を上書きする | 最初の失敗と終了値を保持する。その後の照合エラーは`secondary_errors`へ段階名とともに追加する。先行する失敗がなければ、照合エラーを主な失敗とする | QEMUの終了失敗の後に照合が期限切れとなっても、CLIは1、主なerrorは`QemuShutdownError`となる。照合の読取り失敗・不一致、更新の期限切れが先行する場合、通常の成功も確認する。HTTPとresultの記録は残る |
| workerの送信途中で止まるとrecvから戻らない | 結果の受信を別threadに移す。main threadは受信全体の完了を待ちながら、期限と中断を確認する。停止時はworkerのprocess groupを止めて回収し、受信threadの終了も待つ | 65536 bytesと宣言して7 bytesだけ送信し、TERMを無視して待ち続ける実workerを使う。SIGTERMと期限切れの両方で自力で終了し、workerの回収と受信threadの終了を確認する。空と1 MiBの正常な送信も確認する |

`58d102a`のsourceへ途中送信の試験だけを加えると、SIGTERMと1秒の期限切れの両方で、親が4秒以内に終了しなかった。試験の後片付けでworkerを外から停止した。
これは実processと途中まで送ったIPC frameでの再現であり、QEMU測定ではない。

```text
subprocess.TimeoutExpired: ... timed out after 4 seconds
Ran 1 test in 8.259s
FAILED (errors=2)
```

修正とhost試験は`b388758718cce565c2cae6f0d94cf19020df44e1`に収録した。
追跡fileの差分がない同じHEADで、冒頭の2本のhost試験を実行した。image tagとIDは前節と同じである。

```text
Ran 53 tests in 19.441s
OK

Ran 16 tests in 0.073s
OK
```

この追記は文書だけの変更である。記録済みの測定値・判定・生logを書き換えず、追加のQEMU測定と製品buildも行っていない。

## init-scriptsのCI期限切れの調査

[失敗したjob 142059754761](https://github.com/uist1idrju3i/MSD-Linux/actions/runs/46478633189/job/142059754761)は、次の表示の後、180秒で打ち切られた。

```text
Raising version floor: elapsed=2s. Do not interrupt or power off.
Host test suite timed out.
=host-test=	init-scripts	timeout	124	180.001166
```

同じ`msd-dev:local`（IDは前節と同じ）で、CPU affinityを0・1に限定し、busy loop 2本と`tests/init-scripts/run.sh` 4本を並行して動かした。sourceは`22a5e13`で、healthとinit試験はmain `3e276db`と同一である。予備試行では180秒の期限切れを8回記録した。その後、別IDで200回を15秒ずつ観測し、68回成功、131回期限切れ、1回grep検査失敗となった。打切りや検査失敗も保存した。

131回ともhealth親がfd 9のlockを保持して`sigsuspend`で待ち、その子のtimerが`sleep 60`を待っていた。この試験の`rauc-version`はstubであり、実際の版下限の引上げ処理は実行しない。timerへの再TERMで先へ進む例も得た。`/proc/<pid>/stack`は権限で拒否されたため、processの木、`wchan`、syscall、fdを保存した。元のCIのprocess記録はなく、同じ競合だったとは断定しない。

製品側の停止処理は、mainから作った別branch `devin/1796064293-health-progress-stop`で修正した（`b38d382`、試験logの一行書込みは`39e67e6`）。表示専用timerを独立したprocess groupで動かし、TERMのtrapに依存せず停止して待つ。修正後も同じaffinity・busy loop・試験の並列数で200回を実行し、すべて成功した。追加したhost試験を含む77件も`OK (skipped=1)`となった。修正前の一部にtrace・介入試験も併走しており、発生率の比較には使わない。再現した待機箇所は特定できたが、最初のTERMが効かなかったshell内部の順序までは未確定である。

[調査の条件・生値・process抜粋](https://github.com/uist1idrju3i/MSD-Linux/blob/devin/1796064293-health-progress-stop/docs/experiments/2026-11-30-health-progress-stop.md)は修正branchへ分離した。#327にはこの追記だけを入れ、製品修正、追加のQEMU測定、記録済みの測定値の書換えは行っていない。
