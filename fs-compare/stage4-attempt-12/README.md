# 試行12の原票

[data branchの索引](../../README.md) / [fileの索引と照合手順](INDEX.md)

## 保管範囲

試行12は851件を予定した実行を中止した時点の記録です。
coverageには202件の成功したprobeと1,264件の証拠参照があります。
この202件を全予定の結果として扱いません。実験結果の再判定や再実行はしていません。

公開を承認された11,050 memberだけを、元のbyte列のまま保管しました。
CSV・JSONの再生成、改行の変換、失敗値の修正、伏せ字への置換はしていません。
rootfs、content-addressed object、binaryは含めていません。
これらのpath・size・hashは、内容ではなく対象外の記録としてmanifestに残しています。

| 集合 | member数 | 収録先 |
|---|---:|---|
| coverage JSON自身と直接参照先 | 1,265 | `collection.tar.zst` |
| 元text archive内の補助証拠 | 9,299 | `collection.tar.zst` |
| 外側の保全記録にある補助証拠 | 486 | `host.tar.zst` |
| 合計 | 11,050 | 173,883,758 bytes |

`host`はsource集合を区別する名前です。根拠の識別には元archive名とmember名を使い、
特定machineのdirectory位置には依存しません。
入力・harness・設定・log・中止記録を含みますが、これらを成功probeへ加算しません。
中止、対象外、非0終了値などの一覧は[状態一覧](lists/index.json)からたどれます。

## 出典とbyteの照合

元text archiveは`rerun-f28f4ff-12-text.tar.gz`です。
SHA-256は次の値です。

```text
b865988185cbfe926126fc5e6fbd27659ed78a862a0018d06e2c2b6ebd1db679
```

mainのcommit `6e940950c2beff003edfa0e7dab454d3b6b5ded1`にある
`board/cardputerzero/tools/bench/fs-compare-v2/evidence.py`の`export-text`を使いました。
coverageの参照hash、入力inventory、選択集合を照合してからcopyし、出力も再照合しています。
元archiveと外側の原本には書き込んでいません。

収録11,050 fileのhashは入力inventoryと出力archiveで一致しました。
file名とhashの組は[selection manifest](selection.json)が列挙するhash分冊にあります。
`export-records.tar.zst`には、二つのexportが生成した`_export.json`と
`_SHA256SUMS`をbyte保持で収録しました。これらは11,050原票とは別の管理記録です。
tar headerの所有者・mode・時刻は保管用に固定しており、元のfilesystem metadataを復元するarchiveではありません。
内容byteとmember名を照合対象にしています。

## 秘密検査と対象外4 member

承認された集合に対する内容規則とprivate filename規則の検出は0件でした。
copy後の出力archiveも同じ規則で検査し、検出0件でした。
これは検査規則による結果であり、あらゆる秘密の不存在を保証するものではありません。

次の4 memberは選択に含めていません。共通prefix `rerun-f28f4ff-12/`を省略します。
値や一致箇所の前後の文字は記録していません。
各memberの規則名と判断理由は、[対象外の分冊](lists/out-of-scope.json)にもあります。

| member | 規則 | 誤検出と判断した理由・除外を続ける理由 |
|---|---|---|
| `archives/objects/2057c3b0d96ed44dc828f217d95d6e7eb3e0cd56c09e95c657cf4d57347fcd53` | `RECOVERY_ASSIGNMENT`、1件 | libssl ELF内の公開QLOG event識別子をrecovery情報の代入と誤認。objectなので対象外 |
| `representative/archives/objects/2057c3b0d96ed44dc828f217d95d6e7eb3e0cd56c09e95c657cf4d57347fcd53` | `RECOVERY_ASSIGNMENT`、1件 | 上記と同一byte。同じ識別子による誤検出。objectなので対象外 |
| `smoke/attempt-1795882008877713480/probe-B3-T4-nosync/build/rootfs/usr/lib/libssl.so.3` | `RECOVERY_ASSIGNMENT`、1件 | 上記objectと同一byte。公開識別子による誤検出。rootfs・binaryなので対象外 |
| `smoke/attempt-1795882008877713480/probe-B3-T4-nosync/build/rootfs/etc/shadow` | `PRIVATE_FILENAME:shadow`、1件 | 内容検出ではなくfile名で停止。password hashはなく、root欄は空、他8 accountはロック記号だけ。hash漏えいには該当しないが、認証file名の規則は無効にせずrootfsとして対象外 |

QLOG識別子はOpenSSL 3.5.9の公開sourceにある
`include/internal/qlog_event_helpers.h:36`と`include/internal/qlog_events.h:15`に対応します。
二つのobjectは全226 archive manifestで`build/rootfs/usr/lib/libssl.so.3`に対応していました。
上記の判断は一致箇所についてのものであり、library全体の秘密不存在を証明したものではありません。

## manifestと一覧の読み方

- [selection manifest](selection.json)は収録・対象外の分冊、件数、bytes、coverage、規則を記録します。
- [状態一覧](lists/index.json)は中止・対象外・失敗を分けています。
  失敗一覧はJSONの非0終了値または`ok=false`の122記録であり、122件の実験失敗という意味ではありません。
  期待した負の対照も、異常終了した補助commandも原票どおり残しています。
- JSONLとhash一覧は1 recordを分断せず、各fileを19,000 bytes以下に分冊しました。
  原票本体は分割・改変せずarchiveに入れています。
- [索引](INDEX.md)に展開とhash照合の手順があります。
- 収録sourceの権利表示は各原票を保持しています。GPL-2.0の原文は
  [既存のlicense記録](../stage4-attempt-07-08.licenses.txt)にもあります。

このdirectoryは生データの保管用です。data PRのbaseは`data/fs-compare-experiments`とし、
`main`にはmergeしません。
