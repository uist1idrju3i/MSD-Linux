# 試行12のfile索引

[説明と選択範囲](README.md) / [data branchの索引](../../README.md)

## file

| file | 内容 |
|---|---|
| [collection.tar.zst](collection.tar.zst) | 元text archive由来の10,564原票。member名は`rerun-f28f4ff-12/`から始まる |
| [host.tar.zst](host.tar.zst) | 外側の保全記録由来の486原票。member名は元directoryからの相対名 |
| [export-records.tar.zst](export-records.tar.zst) | `collection/`と`host/`それぞれの`_export.json`、`_SHA256SUMS` |
| [selection.json](selection.json) | 11,050原票の選択・対象外・hash分冊の索引 |
| [lists/index.json](lists/index.json) | 中止、対象外、失敗の一覧の索引 |
| [SHA256SUMS](SHA256SUMS) | archive、manifest、説明、索引、分冊checksumのhash |

収録集合は`selection/included-0001.jsonl`から`selection/included-0153.jsonl`までの153分冊です。
対象外は`selection/excluded-0001.jsonl`から`selection/excluded-0185.jsonl`までの185分冊です。
各recordはsource集合、元member名、種類、size、hashを持ちます。
収録recordは役割を、対象外recordは理由を持ちます。
directoryなど通常fileでないentryも対象外一覧に含むため、対象外10,932 entryはfile数とは異なります。
元の全文inventoryではなく、公開の選択と照合に必要な情報を記録したmanifestです。

## 展開先での照合

このdirectoryを作業場所とし、空の`verify` directoryを用意して実行します。

```sh
sha256sum -c SHA256SUMS
mkdir -p verify/collection verify/host verify/records
tar --zstd -xf collection.tar.zst -C verify/collection
tar --zstd -xf host.tar.zst -C verify/host
tar --zstd -xf export-records.tar.zst -C verify/records
(cd verify/collection && sha256sum -c ../records/collection/_SHA256SUMS)
(cd verify/host && sha256sum -c ../records/host/_SHA256SUMS)
```

`_export.json`の`complete=true`、`exported`の件数と各hashを確認します。
`inventory_sha256`は元inventoryのcanonical JSONに対するhash、
`source_sha256`は元sourceのhashです。原本の所在を表す文字列そのものを根拠には使いません。
公開側では11,050 file・173,883,758 bytesを照合し、不一致0件でした。

`hashes/collection-*.sha256`と`hashes/host-*.sha256`もsource集合別のmember hash一覧です。
`checksums/*.sha256`は管理fileのhash一覧の分冊です。
archive本体のhashと、展開後の各原票のhashを区別してください。
