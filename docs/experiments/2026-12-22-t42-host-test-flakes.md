# Task 42：ホスト試験で断続的に起きる3件の失敗

## 目的と判定

製品や測定器の期限は変えず、試験の失敗を3件に分けて調べる。
early-ioは対象試験の逐次5回と、公式のホスト試験ランナーの2並行5回で確認する。
元の異常を再現できなければ、次回の診断に必要な出力だけを追加する。
fs-compare-v2は起動を遅らせても3種類の信号を処理して回収できること、
RAUCの試験では孫プロセスの停止を確認し、生存中のプロセスを終了と判定すれば失敗とする。
どの試験も失敗後に自動で再試行しない。

## 条件と手順

- 基準は作業開始時の `origin/main`、`7ecf15b40df356b9114953860d022645223f9ad7`。
- ホストはUbuntu 26.04.1、Linux 7.0.0-48-generic、Python 3.14.4、GCC 15.2.0。
- 開発用イメージは `ghcr.io/uist1idrju3i/msd-dev:inputs-dabc7cecf9d72823`
  （イメージID `sha256:df5a1a652cc43d68ac91d7632c59e83baf1155d3c694c89b46a9b6d365670ea2`）。
  Python 3.13.5、GCC 14.2.0。rootless Dockerでコンテナー内UID 0を使い、
  この実験用の作業ツリーと出力先だけに書き込めるようにした。
- ホスト試験であり、QEMU起動、Buildroot構築、実機での計測は対象外。

```sh
# 開発用イメージ内。各回の出力先は新規とする。
python3 tests/early-io/run.py EarlyIO.test_bad_keymap_and_stale_ready -v
python3 .github/scripts/run-host-tests.py --jobs 2 --output-dir /evidence/paired-1
FAIL_KEYMAP=1 python3 tests/early-io/run.py EarlyIO.test_bad_keymap_and_stale_ready -v
tests/early-io/run.sh
tests/fs-compare-v2/run.sh
tests/rauc-update/run.sh

# ホストで修正前と修正後を各12回。
python3 tests/rauc-update/streaming-qemu.py \
  MeterTests.test_bounded_stage_terminates_a_stalled_external_command \
  MeterTests.test_stage_interrupts_reap_worker_and_stop_its_process_group

# 起動を遅らせる3信号の対照を単独で実行。
python3 tests/fs-compare-v2/run.py SerialProcesses.test_signal_reaps_serial_vm -v
```

## early-io：診断の追加のみ

[#392の失敗ジョブ](https://github.com/uist1idrju3i/MSD-Linux/actions/runs/50037706551/job/154251515596)では
`test_bad_keymap_and_stale_ready` の初回の `prepare` が終了値1だった。
試験が不正なkeymapを指定するのはこの後である。
初回が失敗したら、`prepare` の経過時間と標準出力・標準エラーを表示する。
対照では初回から `FAIL_KEYMAP=1` を渡し、終了値1、0.091秒、
標準エラーの `early-io end failed; boot blocked` を採取できた。
この対照は採取の確認であり、#392の原因を示すものではない。

| 条件 | early-ioの結果 | 経過時間の中央値（最小 - 最大）、秒 |
|---|---|---:|
| 対象試験だけを逐次 | 5回中5回成功 | 0.458（0.339 - 1.423） |
| ホスト試験ランナー内（`--jobs 2`） | 5回中5回成功 | 20.261（19.717 - 22.824） |

逐次の時間は対象の1試験、2並行の時間はearly-ioの24試験全体を表す。
元の異常は再現せず、#392の原因は不明のまま。
ランナー全体は最初の4回が19件成功。5回目は18件成功、1件失敗だった。
失敗したのは範囲外の `release-signing` で、SIGTERM対照の
`test_probe_signals_reap_separate_session_and_clean_copies` が
`JSONDecodeError: Expecting value: line 1 column 1 (char 0)` で終了した。
この試行を除外せず記録し、別の試験やランナーの挙動は変更しなかった。

## fs-compare-v2：信号を早く送る試験の修正

以前は試験が起動から0.3秒で信号を送った。監視側の信号ハンドラーは
Pythonの起動後、模擬VMの起動前に設定される。旧版の試験で、
監視プログラムの `Popen` を0.7秒待ってから `execv` する起動器に置き換えると、
SIGINT、SIGTERM、SIGHUPの
3件とも `phase-run.json` がなく `FileNotFoundError` になった。
修正後は、模擬VMがシリアル接続を受けた後に作る試行ごとの目印を待つ。
同じ起動遅延の下で3信号とも `interrupted` になり、
監視側の回収結果と、模擬VMのPIDが存在しないことを確認した。
目印がなければ試験は失敗する。監視側の期限と信号処理は変更していない。

## RAUC streaming：終了を早く判定する試験の修正

監視側はプロセスグループに信号を送り、直接の子を `join` する。
それは、孫のコマンドが既に終了状態になったことを保証しない。
旧版の即時検査では12回中3回、停止した外部コマンドの試験で
`'R' != 'Z'` が再現した。別の観測では、即時検査が `R` を読んだ
同じPIDの `/proc` 項目が2.309 ms後には消えていた。
最初の読み取りが `R` だった場合に限り、同じパスを1 ms間隔で再読した。
初回に読んだ `R` を元の検査に渡したため、その試行の失敗も保存した。

試験側の2箇所で、孫が終了して `Z` になるか、PIDが消えるまで最大1秒待つ。
直接の子の回収確認と、従来のステージ経過時間の上限は残した。
対照では検査を実行しているプロセス自身を指定し、生存状態を拒否することを確認する。
修正後の12回では、終了確認に関する2試験が全回成功した。

## 失敗した環境と対象外

最初のコンテナー実行ではrootless DockerのUID変換により
ホストと同じ数値のUIDを指定しても出力先に書き込めなかった。
試験が始まる前の失敗として区別し、コンテナー内UID 0で実行した。
別のホスト直実行では開発用イメージを使わなかったため
fs-compare-v2全体が `BASH_ENV` の拒否や `dtc` の欠如などで
2失敗・31エラーだった。信号試験はホストでも成功し、開発用イメージでは全207件が成功した。
実機の終了処理や試験した期限より長い負荷の影響は測っていない。

[結果CSV](2026-12-22-t42-host-test-flakes.csv)に試行ごとの所要時間、
合否、ログのSHA-256を保存した。2並行の行はランナーの `results.csv`
とスイート別ログ、単独試験の行は各コマンドの標準出力と標準エラーから採取した。
