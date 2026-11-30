# healthのprogress停止待ちを負荷下で再現する

## 目的と条件

PR #327の[job 142059754761](https://github.com/uist1idrju3i/MSD-Linux/actions/runs/46478633189/job/142059754761)では、`init-scripts`が次の表示の後に180秒で打ち切られた。単なる実行時間の揺れとは扱わず、progress停止と`rauc-version raise`を切り分ける。

```text
Raising version floor: elapsed=2s. Do not interrupt or power off.
Host test suite timed out.
=host-test=	init-scripts	timeout	124	180.001166
```

- 修正前のsource: `22a5e138406b84bc12856fe62b460b0ca5a68193`。healthと`tests/init-scripts/run.sh`はmain `3e276db1a1ac2022109d59b55e652dfaec024dfb`と同一である。
- 修正: mainから別branch `devin/1796064293-health-progress-stop`を作成。製品と回帰試験は`b38d38204dbc8bec50df59dd77294f6c44053a77`、stubのlog書込みは`39e67e6c13c7aba7e8e8db02d74acd70a3645ac7`。修正後200回は後者のHEADに追跡fileの差分がない状態で実行した。
- image: `msd-dev:local`、ID `sha256:d36ae25cd56a7fd4e1354a22fa5c38b3eaacc15f317a97e2065936d265c62e74`。前回の調査から変更していない。host kernelは`7.0.0-44-generic`、containerの`/bin/sh`はdashである。元のCIのhost kernelとの一致は未確認。
- 全子processのCPU affinityを0・1に限定。Pythonの`while True: pass`を2本常時動かし、init試験を4本ずつ並行して実行する。build・ccache・QEMUは使わない。
- 初期の期限は180秒、15秒ごとにprocessを保存する。8回の180秒期限切れを得た後、調査を切り替えるため実行中の4回を中断した。原票は残し、別の出力先で200回を最初から実行した。こちらの期限は15秒とし、停止前に同じprocess情報を保存する。
- 観測器の負の対照: 親Pythonと子sleepを意図的に待機させ、親子関係、`wchan`、syscall、fdが保存されることを確認した。`stack`の読取りは権限で拒否され、そのエラーも保存した。

## 生の値と停止の記録

| sourceと期限 | 開始 | 成功 | 検査失敗 | 期限切れ | 調査切替で中断 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 修正前、予備180秒 | 29 | 16 | 1 | 8 | 4 |
| 修正前、15秒 | 200 | 68 | 1 | 131 | 0 |
| 修正後、15秒 | 200 | 200 | 0 | 0 | 0 |

原票は[予備29回](2026-11-30-health-progress-stop/preliminary.csv)、[修正前200回](2026-11-30-health-progress-stop/before.csv)、[修正後200回](2026-11-30-health-progress-stop/after.csv)。失敗も打切りも削除していない。

成功した試行だけの壁時間は、修正前が中央値3.9816675秒、最小3.473378秒、最大6.182928秒、修正後が中央値4.3814195秒、最小4.036967秒、最大4.678503秒だった。打切り時間はこの集計に入れない。修正前の一部には下記のtrace・介入試験も併走しており、負荷の実行履歴までそろえた性能比較や発生率の推定には使わない。

検査失敗は予備の23回目と200回の41回目で、いずれも`not ok - valid health did not raise floor`だった。healthの100%表示は出ていたが、fixtureのcommands.logは試験の後片付けで消えており、この2回のgrep不一致の原因は未確定である。別のsnapshotでは複数processのstub出力が一行へ混ざる例を保存した。修正branchではstubの一行を組み立ててから一度に書くようにした。

## processから分かったこと

[processの抜粋](2026-11-30-health-progress-stop/process-excerpt.txt)は予備7回目の15秒時点である。同じ試行は180秒まで戻らなかった。

```text
2306 tests/init-scripts/run.sh       do_wait
 2913 S99msd-health                 sigsuspend.isra.0  fd9=update.lock
  2958 S99msd-health (timer)         sigsuspend.isra.0  fd9なし
   2960 /bin/sleep 60               hrtimer_nanosleep
```

15秒で打ち切った131回にも、fd 9を保持したhealth親の`sigsuspend`をすべて記録した。親のstderrは`/dev/null`へ退避中で、sourceの`stop_progress`の`wait "$TICK_PID" 2>/dev/null`と対応する。timerとsleepは生き続け、`rauc-version`のprocessは残っていなかった。

このhost試験はhealthの`LIBEXEC_DIR`をfixtureへ書き換え、`rauc-version`をstubに置き換える。`raise 1`はlogを出して0で終了するだけで、実際の版下限ファイルは操作しない。stubの`sleep 1`は意図的に`/bin/sleep 60`へ置き換わるため、timerが停止しなければ60秒ごとにelapsedが増える。この表示を、実際の版下限処理が60秒かかっている証拠とは扱わない。

仮説を確かめるため、別の20回はhealthのshell traceを有効にしたが再現しなかった。さらに通常sourceの20回では2回再現し、待機中のtimerだけに再びTERMを送った。8回目は試験全体が0で終了した。15回目は最初のtimerが消え、同じhealth親の下に別PIDのtimerが現れ、次の段階で再び待った。再TERMが全く効かなかったわけではない。

以上から、再現したhangは一度のTERMの後にtimerを無期限に待つ停止処理である。最初のTERMが効かなかったdash内部の順序までは特定していない。また、元のCIのprocess記録はないため、元の180秒timeoutも同じ競合だったとは断定しない。

`/proc/<pid>/stack`は`PermissionError: [Errno 13] Permission denied`となった。kernel stackを取得できたとは扱わない。代わりに`status`、`stat`、`wchan`、syscall番号、fdの参照先と`fdinfo`を保存した。元のCIのstackを後から取得したものでもない。

## 修正と回帰試験

表示専用timerを`setsid`で独立したprocess groupへ移し、停止時はそのgroupをKILLして親が待つ。session作成前ならPIDを停止し、groupも再確認してから回収する。lockのfd 9は起動前とtimer入口で閉じる。RAUCや版下限処理はこのgroupに入れず、既存の順序でforeground実行する。通常起動に永続writeを加えず、bootの英語表示も変えない。

追加した回帰試験は、TERMが無視される状態と、session作成前でlauncherが停止した状態を模擬する。前者を旧healthへ適用した負の対照は5秒で期限切れとなった。修正後は両方とも終了し、sleepの残存やlock fdの継承も検査する。

```text
# 旧healthへ新しい試験を適用した負の対照
subprocess.TimeoutExpired: ... timed out after 5 seconds
Ran 1 test in 5.020s
FAILED (errors=1)

# 修正sourceと追加2件を含むbackend試験
Ran 77 tests in 7.416s
OK (skipped=1)

# init試験
Ran 1 test in 0.563s
OK
Ran 9 tests in 0.337s
OK
All init-script host tests passed.
```

backendの77件は`b38d382`へcommitしたものと同じsourceをcommit直前に試験した。修正後の200回は`39e67e6`で実行し、全200回が0、snapshotと期限切れは0となった。実機や別shellでも競合しないことの証明とはしない。

## 原票と再実行

原票と実行scriptはrepo内の`output-pr327-health-stress-200/`、`output-pr327-health-stress-200-short/`、`output-pr327-health-stress-fixed-200/`、`output-pr327-health-trace/`に保存した。大きなlogとsnapshotはcommitせず、[全文のSHA-256](2026-11-30-health-progress-stop/logs.sha256)と抜粋を収録する。これらはQEMU matrixの原票とは別である。

再実行では比較したいcommitを別worktreeへ展開し、同じimageの中で、CPU affinityを2個に限定した親からbusy loop 2本とinit試験4本を起動する。200回すべての終了値と壁時間を記録し、15秒を超えたら停止前に次の情報を採る。180秒の再現を調べる場合は、採取を15秒ごとに繰り返し、180秒で停止する。再試行は新しい出力先で行う。

以前の抜粋は`killpg(process.pid)`だけで後片付けしていた。この方法では、別sessionへ移ったtimerは停止・回収できない。以後の試験では[ProcessScope](../../tests/process_scope.py)のsupervisorを介して起動する。supervisorはLinuxのsubreaperとなり、子孫のPGIDを調べてgroupを停止し、孤児になった子孫も`waitpid`で回収する。通常終了、失敗、期限切れのいずれでもこの処理を行う。

試験本体の親が消えた場合も、専用pipeのEOFで後片付けを始める。backendのhealth試験と、CIの`run_suite`で動かす`init-scripts`・`rauc-backend`に適用した。PGIDと回収したPIDはJSONに残す。通常終了時には最大2秒の自然終了待ちを設け、残るPIDを`forced`に記録する。その後の強制回収は5秒を上限とし、回収できなければsupervisorは125で失敗する。supervisor自身を外部からKILLした場合の保証ではない。

healthの停止試験では、強制回収が必要だったsleepも残存として拒否する。supervisorが停止漏れを隠していないかを確かめるため、fixtureだけでstageの停止処理を省いた負の対照も加えた。子孫は回収しつつ、停止試験では漏れを検出する。

PR #328のReviewでは、終了直後のsleepを残存と誤判定する問題も指摘された。`684abdc`で、消滅またはzombieになるのを最大2秒待ち、`ProcessLookupError`も消滅として扱うようにした。修正直後の対象試験30回は`Ran 30 tests in 2.365s`、`OK`、`repetitions=30 failures=0 errors=0`だった。これらは試験側の補正であり、製品codeは変えていない。

上記の回収方法は、過去の原票を採ったrunnerからの変更である。過去の成功・打切りの値を変更せず、当時の200回成功をdetached timerの回収試験へ読み替えない。

### 公開runnerでの再実行

並列実行とprocess採取を行ったscriptを[run.py](2026-11-30-health-progress-stop/run.py)へ収録した。原票採取時のscriptをCLI化し、上記のsupervisorでの回収とsignalによる中断を加えたもので、当時のscriptと同一のhashではない。当時のscriptのhashは既存の`logs.sha256`に残す。この追補では200回の負荷試験をやり直さず、生の値と集計も変更していない。

修正branchのrepo rootで、未使用の出力先を指定する。使用するimageを手元に用意し、`MSD_DEV_IMAGE`で選んだimageのIDを調べ、そのIDを固定して起動する。未指定なら`msd-dev:local`を使う。imageがなければ試行前に停止する。

```sh
image="${MSD_DEV_IMAGE:-msd-dev:local}"
image_id="$(docker image inspect "$image" --format '{{.Id}}')" &&
MSD_DEV_IMAGE="$image_id" docker/msd-dev python3 docs/experiments/2026-11-30-health-progress-stop/run.py \
  --output-dir output/health-stress-replay-01 \
  --count 200 --jobs 4 --busy-loops 2 --cpus 2 \
  --deadline 15 --snapshot-interval 15 \
  --source-head "$(git rev-parse HEAD)" \
  --image-id "$image_id"
```

180秒の観測にする場合は`--deadline 180`へ変え、新しい出力先を使う。別commitのfixtureを調べる場合は、そのworktreeをcontainerへmountしたうえで`--root`を指定し、`--source-head`にもそのcommitを指定する。runnerとsupervisorは修正branchのものを使い、試験対象の3ファイルのSHA-256もmetadataに残す。

既存の出力先は空でも拒否する。`metadata.json`、各試行のlog・snapshot・回収したPGID/PID、`results.csv`、`summary.json`を保存する。成功例だけでなく、失敗、打切り、中断、未開始も残す。SIGINT・SIGTERMでは実行中のscopeを回収し、未開始を区別して非0で終了する。開始前には、既知の待機processの木が採取できることを対照試験で検査する。

supervisorを加えた後にも、対象の終了待ち試験を30回実行した。`Ran 30 tests in 4.408s`、`OK`、`repetitions=30 failures=0 errors=0`だった。公開runner自体は短い模擬commandで並列成功、失敗、期限切れ、SIGTERM中断、空の試行数、出力先の重複を検査する。これらを新しい製品の負荷測定値とは扱わない。

これは競合を再現する手順であり、将来のrunで同じ回数の期限切れや同じPIDが得られる保証ではない。kernel stackの取得権限がない場合は、そのエラーも残す。

追加の製品build、QEMU、実機のtryboot、実SDの電源断、LCD、実GitHub signed URLの試験は行っていない。#327には製品修正を入れず、調査の追記だけを入れる。

## PR #328 第2回Reviewの確認

着手時にPRのsource branchとremote HEADが`652e3ca`のままであることを照合した。4件とも、次の入力・状態で問題を再現してから直した。製品codeは変更していない。

| 指摘 | 修正前の確認 | 修正と検査 |
|---|---|---|
| session準備前のtimer | fixtureの停止呼出しを省くと、記録したtimerが`forced`にあっても既存試験が成功した | 全timer PIDを追記して記録し、`forced`との共通部分があれば失敗にする。停止を省いた負の対照も常設した |
| 非UTF-8のprocess名 | 無関係なprocessの名前を`bad-\xff`にすると、`process_tree`が`UnicodeDecodeError`を出した | 置換して読み取る。無関係なprocessを巻き込まず、別sessionの子孫を停止・回収できる実process試験を追加した |
| imageのID | shellのstub試験で`custom:test`を選んでも、旧手順はdefault imageの仮IDを記録した | 上記の手順で選択したIDに起動と記録を固定する。default・custom・ID指定・image欠落を検査した |
| commandの125 | commandが125で終了し、`cleanup_ok=True`でも`close`が例外を出した | 終了値とは別のpipeで回収結果を通知する。125の正常な回収、回収失敗、通知欠落、起動失敗時のfd回収、親の消滅を検査した |

旧health（main `3e276db`）でも、新しいsession準備前の試験は失敗した。旧経路には`setsid`の呼出しがないため、この負の対照だけはsleep shimへPID記録を移し、TERMを無視して60秒待たせた。healthの本体は旧sourceのままで、通常のfixture用path置換だけを行った。結果は`failures=1 errors=0`で、`session-setup timer needed supervisor cleanup`を検出した。同一shimをそのまま適用した比較ではなく、旧progress経路の停止漏れを検出する対照である。

### 30回のhost回帰試験

同じ開発imageのIDに固定し、CPU affinityを`[0, 1]`、同時実行を最大2 suite、各suiteの期限を120秒、`MSD_TEST_REQUIRE_CRYPTSETUP=1`として実行した。`1ffceea`に第4項の未commit差分を適用したsourceで検査し、開始から終了まで対象sourceのhashが変わらないことを照合した。[metadata](2026-11-30-health-progress-stop/review-2-metadata.json)に各sourceのhashを保存した。実行中のsourceは編集していない。

| suite | 成功/実行 | 1回ごとの件数 | suite時間の中央値（最小〜最大、秒） |
|---|---|---|---|
| `rauc-backend/run.sh` | 30/30 | process-scope 11、runner 7、image 4、backend 82（1 skip） | 24.1218765（23.907342〜25.234973） |
| `init-scripts/run.sh` | 30/30 | 内部のunit試験1件と9件を含む | 2.402926（2.282372〜2.579590） |
| process-scope | 30/30 | 上のbackendに組み込んだ11件 | backendの時間に含む |

失敗・期限切れは0回、全体は399.890秒だった。これはhost回帰試験の所要時間であり、製品の性能値ではない。結果は[60回分のCSV](2026-11-30-health-progress-stop/review-2.csv)と[集計](2026-11-30-health-progress-stop/review-2-summary.json)に保存した。全文log・回収報告など124ファイルは実行環境で保持し、[SHA-256](2026-11-30-health-progress-stop/review-2-logs.sha256)だけを公開する。既存の200回試験のCSV、process抜粋、724件のhashは変更していない。

再実行はrepo rootで次のように行う。出力先は未使用のものを指定する。全文logは各suiteのdirectoryに残り、終了状態はJSONで標準出力へ出る。同じPID・所要時間・hashになる保証ではない。

```sh
image="${MSD_DEV_IMAGE:-msd-dev:local}"
image_id="$(docker image inspect "$image" --format '{{.Id}}')" &&
MSD_DEV_IMAGE="$image_id" docker/msd-dev python3 -c '
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
root = Path.cwd()
spec = importlib.util.spec_from_file_location("host_runner", ".github/scripts/run-host-tests.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:2])
os.environ["MSD_TEST_REQUIRE_CRYPTSETUP"] = "1"
out = root / "output/health-review-r2-replay-01"
out.mkdir(parents=True, exist_ok=False)
def trial(item):
    name, index = item
    directory = out / f"{name}-{index:02d}"
    directory.mkdir()
    return module.run_suite(name, [f"tests/{name}/run.sh"], directory, 120, cwd=root)
tasks = [(name, index) for index in range(1, 31) for name in ("rauc-backend", "init-scripts")]
failed = False
with ThreadPoolExecutor(max_workers=2) as pool:
    for row in pool.map(trial, tasks):
        print(json.dumps(row), flush=True)
        failed |= row["status"] != "passed"
raise SystemExit(failed)
'
```

### image欠落時の手順の追補

push後に通常のshellでも検査し、上記の手順に不足があると分かった。最初のstub試験は暗黙に`-e`を付けていた。これを外すと、存在しないimageの検査に失敗しても空のIDで次のcommandへ進み、試験も失敗した。手順の検査と起動を`&&`でつなぎ、shellのoptionに依存せず停止させる。stub試験も通常の`/bin/sh -c`へ変更した。default・custom・ID指定・image欠落の4件を含め、merge後にhost試験を再検査する。

30回のCSV・metadata・集計は当時のsourceの記録として保持する。この追補後のimage試験とはsourceが異なり、30回の実行をこの追加条件まで検査した結果とは扱わない。timerとprocess-scopeのsource、およびその30回の結果は変更していない。
