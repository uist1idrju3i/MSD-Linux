# RAUC⑥bの測定器のReview修正

PR #326の測定器をhost試験だけで修正した。追加のQEMU測定、fs-compare、製品buildは実行していない。
[元の実験記録](../2026-11-30-rauc-streaming-qemu.md)の対象はcommit `68a903e1378db01077bcedfa67d65ad8df67df2c`までであり、
今回の修正後に測った値としては扱わない。CSV・原票・省略したlogのhashは変更していない。

## 1. 起動とdata検査を含む全体の期限

runnerから絶対期限を`boot-test.py`の`supervise`へ渡す。
login待ちとdata検査の3回の受信で、その都度、期限までの残り秒数を計算する。
期限に達したときは既存の終了処理でprocess groupへSIGTERM、必要ならSIGKILLを送り、reapする。
後片付けの猶予は別枠であり、期限に達した瞬間の終了を保証するものではない。
絶対期限を渡さない既存の呼出しは、従来のtimeoutの扱いを維持する。

host試験ではQEMUの代わりに待機するPython processを起動し、serialをfixtureに置き換える。
loginとshell promptの後、data検査の最後の受信をstallさせ、短い全体期限で終了・reapされることを調べる。
これはVMの追加測定ではなく、host側のprocess監視の試験である。

## 2. 出力先の検査

`--output-dir`はrepo内に限定し、外部pathは引数の段階で拒否する。
symlinkを解決した後のpathで判断する。`run`を直接呼ぶ場合も、出力先を作る前に同じ検査を行う。
これにより、測定が成功した後で`relative_to`に失敗し、失敗した試行として保存されることを防ぐ。

## 3. HTTP故障の適用と失敗理由

fixtureはrequestごとにmodeを一度だけ取り出し、その応答と記録で同じ値を使う。
403・429・Rangeへの200は応答headerを送り終えた時、切断は応答bodyを途中で閉じた時に、適用回数を増やす。
indexの取得や、不正Rangeへの416は故障の適用に数えない。
request別の`fault_applied`とmode別の`fault_counts`をHTTP原票とresultへ残す。

`validate`は、該当する故障の適用が1件以上あることに加え、install中の故障準備markerより後のRAUC診断を調べる。
403と200は対応するHTTP code、429は429の診断とretry終了、切断は欠損応答などの診断とretry終了を必要とする。
別のdisk error、故障を有効にしただけの試行、診断が欠けた試行を成功にはしない。
判定できない診断形式も失敗扱いとし、guestで故障を確認できたと推測しない。

## 4. adaptive方式での完了

adaptive条件だけにRAM上のlog捕捉を加える。製品wrapperは成功時のRAUC診断を表示しないため、
fixture用のprogress helperで、元のhelperが終わった後、製品wrapperが段階のlogを消す前にstdout/stderrを保存する。
RAUCの実行file・引数・終了値は変えず、debug出力も有効にしない。
RAUC 1.15.2の`update_handler.c`でadaptiveのcopy・fsync後に限って出る
`access stats for zero chunk`を使い、2 image分の完了を必要とする。
adaptive error後の継続、data-directory未設定による無視、互換方式なしの診断があれば失敗とする。
署名・readbackの成功だけで、adaptive方式で完了したとは判断しない。

判定の根拠は固定版RAUCの`copy_adaptive_image_to_dev`・`copy_block_hash_index_image_to_dev`・
`write_image_to_dev`と、`stats.c`の`r_stats_show`である。vendorのsourceは変更していない。
host試験には、完了統計の欠損、一方のimageだけの完了、raw copyへの切替えを含める。
修正後のguest実行は未確認であり、元の時間上限による中止を解除するものではない。

## 追加のReview修正

`7f66f25`後のReviewで、次の4点をhost試験だけで修正した。追加のQEMU測定は行っていない。

- seed作成時も、capability・版・controlの各検査へ残り時間を渡す。
  `supervise`は検査の直後と終了判定の前にも期限を確かめ、期限後の成功を記録しない。
- 新しいseedはguestでlog捕捉の機能を調べ、`adaptive-log-v1`とdisk hashを`seed.json`へ保存する。
  adaptiveの実行前にこの情報を照合し、古いseedやhashが異なるseedは、試行用のdiskを作る前に拒否する。
  元のfull測定のseedは更新せず、adaptiveに流用できるとみなさない。
- 終了sampleを採った後にadaptive logをserialへ出す。log転送の時間を更新区間に含めず、fullとそろえる。
- 429の`Retry-After`を、RAUCの既定の1秒と区別できる3秒へ変更する。
  fixtureは応答header送信後の時刻とRangeを記録する。`validate`は同じRangeへの再要求について、
  応答から3秒以上待った区間を1件以上必要とし、3秒未満の区間があれば失敗にする。
  時間の記録がない古い原票から、headerを守ったとは判断しない。

host試験では、期限後に戻る検査、古いseedの事前拒否、sampleとlogの順序、
3秒の境界と1秒への切替えを調べる。guestでの動作は引き続き未確認である。

## 遅延の識別とmatrixの事前検査

`b257773`後のReviewに従い、429の判定をさらに厳しくした。
fixtureは同じ試行の連続する要求の間隔も記録する。
故障を注入していない200・206の連続する要求から基準の遅延の最大値を採り、
「429応答後の再要求までの間隔 − 基準の遅延の最大値」が3秒以上であることを必要とする。
基準の記録がない場合や、差が3秒に届かない場合は「区別できない」として失敗にする。
基準の最大値と差もresultへ残す。この判定は同じ試行で観測した遅延を差し引くもので、
将来のすべてのQEMU・relay遅延の上限を保証するものではない。

host試験では、RAUCが1秒で再試行し、転送に2.5秒かかったと仮定した3.5秒の間隔を、
基準の遅延2.5秒と組み合わせ、「区別できない」として拒否する。
実際のRAUCの待機を1秒へ変えた比較は、新しいQEMU測定が必要なため行っておらず、未確認である。

matrixは最初にseedのlog捕捉機能とdisk hashを検査する。
古いseedはpilotの読込み、見積り、出力先の作成、A/Aを含む最初のQEMU起動より前に拒否する。
host試験では、これらの処理が呼ばれないことを調べる。追加のQEMU測定は行っていない。

## 応答bodyの転送時間の除外

`162f93e`の基準は要求の開始から次の要求の開始までを使っていたため、
正常なbodyの転送時間まで差し引いていた。これを正常な待機まで拒否し得る測定器の誤りとして修正した。
fixtureはbodyの最後のbyteを送ってflushした後の時刻を`response_end_seconds`へ保存する。
正常時も429も、応答末尾から次の要求までの間隔を比較する。
正常時に応答が終わる前に次の要求が来た区間は、並行する通信なので基準に使わない。
利用できる基準や応答末尾の時刻がない場合は「区別できない」として失敗にする。

host試験では、正常な間隔1秒に対し、3秒待つ場合の合計4秒は受理し、
1秒で再試行する場合の合計2秒は拒否する。bodyの転送を0秒と120秒に変えた模擬の値で、
判定と差引き後の時間が変わらないことも調べる。実際のRAUCを1秒に変更した比較は引き続き未確認である。
追加のQEMU測定は行っていない。

## 429のheaderだけを読むclientへの対応

`09be3b7`では429にもbody全体の送信完了を必要としていた。
RAUCのNBDがheaderを読んで接続を閉じる場合も計測に残すため、429はheaderをflushした時刻
`response_headers_end_seconds`から再要求までを測るようにした。bodyの送信中に接続が切れても除外しない。
正常な200・206の基準は、引き続きbody末尾から次の要求までの間隔を使う。

host試験では、TLS clientがheaderを読んで閉じた後、body書込みをBrokenPipeとして返すfixtureを使う。
bodyが0 byteで送信未完了でも、headerの時刻と待機の余裕がそろえば判定に入ることを調べる。
実際のRAUCの待機時間を変えた比較は未確認であり、追加のQEMU測定は行っていない。
