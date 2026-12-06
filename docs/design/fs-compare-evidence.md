# fs-compareの証拠のinventoryとtext export

## 目的と制約

`board/cardputerzero/tools/bench/fs-compare-v2/evidence.py`は、
保存済み証拠の読取り、hash照合、公開用textのcopyを分けます。
data branchへの書込みやgit操作は行いません。
PR4Aでexportを確認する対象はhost試験のfixtureだけです。
試行12の原本に対するexportは実行しません。

旧ext4を含む既存の記録、生の数値、改行は変更しません。
名前がtext archiveであっても、中身をtextだけとは見なしません。

## inventory

```text
python3 evidence.py inventory --source SOURCE --out NEW_INVENTORY.json
python3 evidence.py verify --inventory NEW_INVENTORY.json
```

sourceはdirectoryかtar archiveです。archiveをfilesystemへ展開せずに読みます。
絶対member名、親directoryへの遡り、重複member名は拒否します。
symlinkやdeviceをたどって内容を読むこともしません。

`fs-compare-evidence/1`のinventoryにはsourceの場所・種類・hash、
memberの名前・種類、通常fileのbyte数・SHA-256・text判定・秘密検出を記録します。
directoryのhashは整列したentry記録のhashです。
archiveは外側全体のhashも前後で照合します。
`verify`は保存済みinventoryを、現在のsourceから作ったものと比較します。
inventoryの出力先をsource内に置く指定は拒否します。

## coverageからの選択

旧text collectionで、coverageが列挙する完了probeを選ぶ場合は、
次の三つを同時に指定します。

```text
python3 evidence.py inventory --source COLLECTION --out NEW_INVENTORY.json \
  --coverage COLLECTION_ROOT/smoke/smoke-coverage.json \
  --source-prefix ORIGINAL_PREFIX/ --selection-out NEW_SELECTION.json
```

prefixは当時の証拠pathから、archiveのmember名へ対応させるための明示指定です。
一致しないpathを末尾検索で推測して通しません。
空のcoverage、同じconfig・pathの重複、成功でないprobe、
欠損・hash不一致を拒否します。
選択票にはcoverage自体、参照されたmember、probe数、照合した参照数を残します。
directory名や成功らしいlogだけで完了件数を増やしません。

途中・中止・失敗のmemberを、選ばれた成功probeと混ぜません。
選択対象外のmemberはexportの除外一覧へ残します。
中止理由、入力、harness等の補助証拠を加える場合は、
inventoryを確認したうえで選択票へ明示的に追加します。

## export-text

```text
python3 evidence.py export-text --inventory NEW_INVENTORY.json \
  --selection NEW_SELECTION.json --destination NEW_DIRECTORY
```

選択票は`inventory_sha256`と`members`の配列を持ちます。
inventoryのhashはキーを整列して空白なしでJSON化したbyte列のSHA-256です。
coverage指定で作った選択票は、この形式を満たします。

出力先は新規directoryだけです。原本内、既存の出力先、
空・重複した選択、管理file名との衝突を拒否します。
公開対象は明示的なmember一覧に限ります。

通常fileで、UTF-8として読め、NULを含まないものだけをtextと判定します。
binaryやsymlinkは公開しません。private keyのheader、
PIN・recoveryの代入らしい内容、credential・key等のfile名も拒否します。
この検出は人の秘密情報監査の代わりではありません。
検出時に値を隠して原票を修正するのではなく、公開を停止します。

元のbyte列をcopyするので、CSVをparseして保存し直しません。
整数の先頭0、浮動小数の桁、CRLF、引用、失敗の値もそのままです。
copy時のhashと原本の前後照合が通った場合だけ、
最後に`_export.json`を発行します。
失敗して途中の出力が残っても、この完了記録がなければ公開物として扱いません。

新しく作る管理fileは次の二つです。

| file | 内容 |
|---|---|
| `_SHA256SUMS` | copyしたtextのhashと出力名 |
| `_export.json` | 原本hash、inventory hash、選択票、元memberと出力の対応、除外一覧、完了状態 |

原本に書込みません。元archive、失敗した試行、
公開対象外のbinaryや大型画像を削除する機能もありません。
公開先のdata branchでの最終照合とcommitは、別の作業です。

## 試行12の扱い

設計時に確認した原票は`rerun-f28f4ff-12-text.tar.gz`です。
保存されたcoverageには、851件予定のsmokeのうち202件の成功が記録されていました。
これは本測定202件や全smoke完了を意味しません。
外側のSHA-256は次の値です。

```text
b865988185cbfe926126fc5e6fbd27659ed78a862a0018d06e2c2b6ebd1db679
```

設計時の読取りでは、202件が参照する1,264個の証拠参照がhashと一致しました。
元bundleにはbinaryもあるため、そのまま公開する案ではありません。
原票の大型fileについて、hashだけ残っていて実体を照合できないものを、
再確認済みとは記録しません。
PR4Aでは原票を再整形・exportせず、202件と中止した1件を模したfixtureで、
選択、照合、text限定、byte列の保存、失敗時の非公開を試験します。

時間と再判定は[時間記録と再判定](fs-compare-timing-judgement.md)を参照してください。
