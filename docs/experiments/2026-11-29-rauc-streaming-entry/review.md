# RAUC⑥aのReview追補

[主記録](../2026-11-29-rauc-streaming-entry.md)の測定済みbuildと、Review後の修正を区別する。

## 圧縮の順序とbuild原票


測定時の`conditions.json`にあるmksquashfsのhashは、実体ではなくpost-buildが置くwrapperのhashである。
Review時に残っていたwrapperのhashがその原票と一致すること、およびwrapperが参照するsort fileと、
保存済みの[squashfs-sort.txt](squashfs-sort.txt)がbytesまで一致することを確認した。
sort fileのSHA-256は`544437554b01dff0f06d773075e3d3bfaae5af24dc0278e8bf3e07828cbce390`である。
[圧縮入力の追補原票](packing-provenance.json)にwrapper本文・hash、
sort hash・実体の現在のhash・復元した引数を保存した。当時のargvのtraceそのものは未採取であり、
元のhelperとhashが一致するwrapperから復元した。実体のhashはReview時の追記である。

再実行ではwrapperの暗黙の引数に頼らず、実体とsort fileを明示する。
更新したhelperは全5条件の実行引数とsort hashを出力し、同じ圧縮optionの末尾へ`-sort`を追加する。
入力rootfsと未patchのRAUCは既存の`conditions.json`と同じhashのものを用意する。
例は次のとおりである。出力先は存在しないpathを選ぶ。

```sh
D=docs/experiments/2026-11-29-rauc-streaming-entry
sha256sum "$D/squashfs-sort.txt"
python3 -c 'import json,sys; print("\n".join("ca-certificates,./"+p for p in json.load(open(sys.argv[1]))["ca_files"]))' "$D/conditions.json" > output/rauc-streaming-entry/replay-ca-files.txt
MSD_DEV_IMAGE=msd-dev:work-rauc docker/msd-dev /usr/bin/python3 board/cardputerzero/tools/bench/rauc-streaming-size.py \
  --rootfs output-rauc-backend/images/rootfs.squashfs \
  --baseline-rauc output/rauc-streaming-entry/rauc-unpatched \
  --host output-rauc-backend/host \
  --ca-file-list output/rauc-streaming-entry/replay-ca-files.txt \
  --mksquashfs output-rauc-backend/host/bin/mksquashfs.orig \
  --sort-file docs/experiments/2026-11-29-rauc-streaming-entry/squashfs-sort.txt \
  --output output/rauc-streaming-entry/replay-sizes
```

この手順はReview時に再測定していない。helperのhost試験2件で全5条件の引数とhashの保存を確認した。
試験は圧縮commandを偽物に置き換え、製品imageも比較用SquashFSも生成していない。

build全文3件、計約1.6 MBは必要行の抜粋へ置き換えた。
抜粋の`original line`は元の行番号であり、選んだ行の本文は変更していない。
[全文のSHA-256](build-full.sha256)を保存し、
削除前の保存copyとhashが一致することを確認した。全文はsource保存commitから次のように再取得できる。

```sh
git show a4a75a7500a49a4431d2b190d559791c535c05ce:docs/experiments/2026-11-29-rauc-streaming-entry/product-build.txt > output/rauc-streaming-entry/product-build-full.txt
sha256sum output/rauc-streaming-entry/product-build-full.txt
```

RAUC再構築とbaselineも同じcommitから、それぞれ`patched-rauc-build.txt`と`baseline-build-03.txt`を取り出す。
buildの再生成は[主記録の条件と再実行](../2026-11-29-rauc-streaming-entry.md#条件と再実行)のdefconfig・make手順に従う。componentの再構築は
`make -C output-rauc-backend rauc-reconfigure host-rauc-reconfigure`を使う。
未patchの対照は別の作業copyでRAUC patchだけを外して`rauc-reconfigure`する。
いずれも同じtoolchainと保存したconfig・source hashを使う。cacheと時刻を含む全文のbytes一致は保証しない。
Review対応ではbuild原票の再取得と照合だけを行い、製品の再buildはしていない。

## Review追補：通信の期限・進捗・CI

修正commitは`fddb6b72f5d890a85f2f91b9d6843448e9fae58b`である。
libcurlの低速10秒・要求60秒と、表示から独立したwatchdogのHTTPS段階1800秒を追加した。
watchdogは取消保留とは別にprocess groupを止め、期限切れではactivateしない。
進捗は単一の表示processが読んだ行数と最大割合を保持し、終了時の先頭からの再表示をやめた。
CodeQLは試験serverの最低TLS版の指定不足を指摘したため、明示的にTLS 1.2以上とした。
圧縮引数の明示は`4923d17335e45d6384c5742518c06100aafa1a83`である。

| host確認 | 結果 | 原票 |
|---|---|---|
| wrapper入口 | 34件成功。stallするHTTP serverへ接続したinstallのshimを2秒の試験用期限で停止。lockを再取得でき、primary・rebootを呼ばず、英日再実行案内を確認。25→50→75%が重複・逆戻りしないことも確認 | [出力](review-entry-tests.txt) |
| 実host RAUCの通信 | 8件成功。header前とbody途中でstallするserverが各90秒以内に失敗し、slotとboot状態のsnapshotは不変 | [出力](review-transport-tests.txt) |
| 圧縮helper | 2件成功。5条件すべての実行file・sort引数・hashの記録を偽物のcommandで確認 | [出力](review-size-tests.txt) |

試験用host RAUCだけは新しいpatchを適用した生成済みhost sourceから差分を再compile・linkした。
製品のimage・target RAUCは再buildしていない。patchの逆適用で復元したsourceへの全hunkの適用確認も成功した。
製品用scriptのShellCheckは終了0。nativeのstall試験は`info`であり、成功する実RAUC installの証拠ではない。
wrapperのinstallはshimである。QEMU・容量測定・実機表示を追加検証したという意味ではない。
容量・test-boot.shの結果は引き続き`a4a75a7`の製品sourceに限り、このReview修正を含まない。
