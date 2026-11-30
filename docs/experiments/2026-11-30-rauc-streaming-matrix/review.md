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
