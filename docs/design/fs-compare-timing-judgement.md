# fs-compareの時間記録と再判定

## 対象と未確認の範囲

fs-compare-v2のPR4Aでは、時間の記録、実行と判定の分離、
原本を変えない再判定を扱います。並列化、資源予約、build再利用、
容量modelは含みません。製品のinitと更新経路も変更しません。

確認はhostのfixtureとfake launcher・serial・QMPに限ります。
実QEMU、製品build、seed生成、実際の比較試行は別の承認が必要です。
後処理の約80〜90秒という参考値の内訳は、まだ測定していません。

## 通常実行と判定の延期

入口は`board/cardputerzero/tools/bench/fs-compare-v2/fs-compare.sh`です。
通常は従来どおり、実行、判定、検証済み保存、cleanupまで進みます。
単発の入口で`--judgement deferred`を指定すると、
実行の証拠を保存しますが、成功判定を発行しません。

```text
fs-compare.sh E1 T3 RUN --judgement deferred
fs-compare.sh E1 T1-sample RUN --points 1,2 --judgement deferred
```

`--points`はT1-sampleだけに使えます。
seed指定、永続保存先、入力検査などの条件は通常実行と同じです。
事前smokeやguest内の検査を省く指定ではありません。
matrixとsmokeの集約へ、判定待ちの実行を成功として加えません。

`capture.json`は`fs-compare-capture/1`です。run ID、test、driver終了値、
判定方式、規則のhash、seed・profile・matrix・planのidentityを記録します。
保存直前の終了値は`capture-completion.json`にも残します。
延期時は`status=unjudged`で、`summary.csv`や`result.json`を発行しません。
終了0はcaptureの実行完了であり、試験の合格ではありません。

保存前にはQEMU回収、log上限、archiveの読戻しを検査します。
延期時も検証済みの証拠を保存した後だけpayloadをcleanupします。
未回収、保存失敗、照合失敗では原本を残します。
作業用credentialは既存のtrapで削除し、masterは削除しません。

## 常駐collector

試行ごとに`timing.py`を一つ起動します。Bashはpipeで境界を送り、
確認応答を待ちます。Pythonの処理は短いUnix socketへ通知します。
記録するのは固定の区間名・状態・byte数だけです。
commandの引数、PIN、recovery key、serialの本文は通知しません。

区間の境界ごとにPythonを起動する方式ではありません。
通知と確認応答の費用は、host観測時間に含まれます。
collectorの異常を無視して測定を成功扱いにはしません。
INT・TERM・HUPや管理processの消失では、開いた区間を中断として閉じます。
QEMUの回収条件は計測の終了とは独立しています。

計測物はrun directoryの外側にある、
同じ保存rootの`.timing/<run ID>/`へ置きます。

| file | 内容 |
|---|---|
| `events.jsonl` | 到着した境界通知。途中停止の調査用 |
| `timing.json` | 完結した区間とclock情報 |
| `receipt.json` | timingのSHA-256とpayloadのmanifest hashの結合 |
| `endpoint.json` | collector用の一時socketの参照 |

このdirectoryも証拠の保全対象です。後から計測を追記しても、
payloadのinventoryを変えません。payloadに完全な計測を入れて
自己参照のhashを作ることもしません。
最終receipt自体の保存時間は、payload後処理の計測範囲外です。

## fs-compare-timing/1

`timing.json`は次を持ちます。

- schema、attempt ID、captureのidentity。
- hostのboot IDとtime namespaceで識別するclock domain。
- UTC開始時刻と、monotonicの開始・終了ns。
- 各spanのID、親ID、stage、operation、phase、開始・終了ns、状態。
- 区間のduration、子区間の和集合を引いたexclusive時間。
- hash処理の読取byte数。取得できた区間だけに付ける。

durationにwall clockを使いません。状態は`ok`、`failed`、
`interrupted`、`skipped`、`incomplete`を区別します。
通知がない処理を0秒だったとは扱いません。

| stage | 記録する処理 |
|---|---|
| `clone` | seed検査を含むcopy |
| `rootfs` | 展開・組込み・packと、SDへの書込み |
| `boot` | 各phaseの起動から最初の公開progressまで |
| `unlock` | PIN設定・解錠promptから公開progressまで |
| `workload` | runの公開progressから完了またはcutまで |
| `cut` | marker待ち・delayと、cut送信・回収 |
| `recovery` | verifyの公開progressから回復完了まで |
| `judge` | log走査、規則評価、結果の生成 |
| `save` | inventory、archive、objectの保存 |
| `hash` | seed、clone、payload等のSHA-256と読取byte数 |
| `verify` | archive、source、objectの照合 |
| `cleanup` | payload・credential copyの削除、停止・回収 |
| `postprocess` | 保存側の最終処理全体 |

bootとunlockはhost観測値です。cryptsetupだけの時間ではありません。
markerが観測できなければ、完了した区間へ補いません。
guestのclockとの引き算もしません。T1の各replay候補など、
guest内の細部は既存のraw logと併せて解釈します。
親子のinclusive時間を単純に足すと二重計上になります。

## 原本を変えない再判定

```text
python3 judge.py --input BUNDLE --expect-sha256 SHA256 --output NEW_DIRECTORY
python3 judge.py --input BUNDLE --expect-sha256 SHA256 \
  --ruleset current --output NEW_DIRECTORY
```

`judge.py`はbench directoryにあります。入力はrun directory、
通常のarchive、共有object型smoke archiveです。
directoryの期待hashは`evidence.py inventory`が返す`sha256`を使います。
archiveの期待hashはarchiveそのもののSHA-256です。
共有object型ではarchiveと同階層の`objects/`も必要です。

判定は一時的な写しに対して行います。保存されたscriptをimport・実行せず、
新しいQEMU、build、download、collectorへの通知も起こしません。
原本の前後照合を行い、出力先は入力の外の新規directoryに限定します。
入力側の結果、raw CSV、log、archiveは書き換えません。

既定の`--ruleset recorded`は、記録された規則のhashが
現在の判定器と一致するときだけ使えます。古い規則を取得したり、
入力bundleにあるPythonを実行したりはしません。
規則を更新して比較するときは`--ruleset current`を明示します。
旧形式でcaptureがない場合も、この明示指定が必要です。

旧text collection内の一試行を読む場合は、
`--member-prefix COLLECTION/ATTEMPT`を追加します。
collection全体のhashとmemberの安全性を検査してから、
その試行の証拠だけを読みます。自動で試行を選びません。

`fs-compare-judgement/1`の`judgement.json`には
入力hash、規則hash、captureのidentity、元の結果hash・状態、
新しい結果、判定差分、file・行・規則IDの根拠、欠損、経過nsを残します。
`pass`は終了0、`fail`は終了1、`unknown`は終了2です。
入力破損、未対応、出力衝突も終了2で停止します。
証拠が足りなければ、保存されていない画像を再生成せず`unknown`とします。

旧ext4記録を現在の環境へ適合させるために修正しません。
再判定は別の判断記録であり、当時の成功数を自動更新する機能ではありません。

## 確認方法

`tests/fs-compare-v2/run.sh`でcollector、延期保存、offline判定、
旧text adapter、改変・欠損・空の証拠、共有object、原本不変、
read-only入力、signal、未回収時の保持をhostだけで検査します。
serial対話の回帰は`tests/qemu-serial/run.sh`で確認します。

原票の公開については[証拠のinventoryとtext export](fs-compare-evidence.md)を参照してください。
