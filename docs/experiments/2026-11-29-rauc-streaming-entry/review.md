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

## 再Review：期限後の資源解放と最後の進捗

修正commitは`400d5ccbedc5f8179dbc82453ed552f190a2f55a`である。
最初にRAUC本体へSIGTERMを送り、10秒の猶予後にprocess groupの残りを止める。
猶予中に親が子の終了を検出しても、watchdogを打ち切らない。
停止前後のmountinfo・sysfsからRAUCのmountとdeviceの関係を保存し、
固定名のdm-verityと、関連するloop・NBDを対象に後片付けを行う。
所有関係の不明・deviceの入れ替わりは解放を試みず、後片付けの失敗と同じ扱いにする。
詳細と再起動必須時の契約は[更新入口](../../design/rauc-update-entry.md#通信と再試行)を参照する。

後片付けを確認できない場合は、RAM作業directoryを残し、専用processがfdを引き継いでflockを保持する。
wrapperは英日で再起動必須と表示して非0で終わり、次の更新も拒否する。
新しいpackageは追加していない。製品には`nbd-client`がないため、
NBDのdisconnect-on-closeと残存検査で切断済みと確認できなければ再起動必須になる。
進捗は完了通知を見た後にもう一度logを読み、最初の読取りと通知の間に追記された最後の行も表示する。

| host確認 | 結果 | 原票 |
|---|---|---|
| 更新入口・後片付け・進捗 | 43件中42件成功、実kernel用1件は既定でskip | [出力](review-cleanup-entry-tests.txt) |
| mount後の期限切れを表すfixture | installのshimがmountinfoを書いてからstall。SIGTERM後に自分で片付ける場合と、残存dm→loop/NBDをwrapperが外す場合を確認。無関係なdevice・変わったUUIDには触れない | 同上 |
| 解放失敗 | 本物のflockをwrapperの終了後も取得できず、RAM作業directoryが残り、再実行がRAUCを呼ぶ前に拒否される。primary・rebootは呼ばれない | 同上 |
| 最後の進捗 | awkの最初の読取り後に100%と完了通知を注入し、25→100%が両方表示される | 同上 |
| ShellCheck | 変更した4 scriptで終了0、出力なし | 開発用imageの`docker/msd-dev shellcheck -x`で実行 |

fixtureのmount・dm・loop・NBD操作は偽物であり、実kernelの解放が成功した証拠ではない。
SIGTERM・process groupの停止と、wrapper終了後のflock保持は実際のhost processで確認した。
実kernel用の試験も追加し、専用のprivileged containerでread-only FATをloop mountして、
期限後にmountとloopが消えることを検査する形にした。

この環境では実kernel用の試験を完了できなかった。
最初の試行ではmountの記録が作られず[失敗](review-cleanup-kernel-first.txt)した。
deviceを明示的に割り当てる試行でも、wrapperの実行より前のdevice openで
`PermissionError: [Errno 13] Permission denied: '/dev/loop-control'`となった
（[原票](review-cleanup-kernel-permission.txt)）。
repositoryのcodeを読み込まない単独のdevice openでも同じ拒否を確認した。
そのため、この権限不足だけを実kernel用試験のskip条件にし、理由を[出力](review-cleanup-kernel-access.txt)へ残した。
このskipを成功と数えない。実kernelのmount・loop・dm-verity・NBDの後片付けは未確認であり、
deviceを使える別host、または利用者確認後の⑥bで確認する必要がある。

実kernel用の再実行は、loop deviceを使えるhostの、他のRAUC処理が動かない専用mount namespaceで行う。
環境変数`MSD_RAUC_TEST_KERNEL_RESOURCES=1`を付け、
`tests/rauc-update/run.py UpdateTests.test_kernel_mount_after_timeout_is_released`をrootで実行する。
試験後は自分で作ったmountとloopだけを後片付けする。QEMU・製品の再build・容量の再測定は行っていない。

## 再々Review：非同期削除の待機と中断可否

修正commitは`6d27842f92389b94c534ce308a456017bbedea17`である。
解放commandが非0でも、それだけで再起動必須にしない。
所有関係を確認できた対象だけに操作する条件は保ち、操作後に最大5秒、1秒間隔でmountとdeviceの残存を確認する。
対象が消えていれば成功とし、残存・検査不能・所有関係の不明時は従来どおりlockを保持する。
期限後は後片付けの案内より前にprogressを停止し、検証開始時の「中断できます」が後から出ないようにした。
通常完了時の最後のprogress読取りは維持する。

追加したhost試験は、`dmsetup remove`が非0で終わり、その0.2秒後にdeviceが消える場合と、
署名検証の期限後に「中断不可」を表示してから「中断できます」が出ない場合である。
前者では再起動必須の印がなく、flockを再取得でき、primary・rebootが呼ばれないことも確認した。
残存時の再起動必須、無関係・入れ替わったdeviceの非操作、最後のprogressの試験も含む。

```text
Ran 45 tests in 48.394s

OK (skipped=1)
```

[原票](review-settle-entry-tests.txt)。45件中44件成功、実kernel用1件は既定のskipである。
変更した2 scriptのShellCheckは終了0、出力なし。
実kernelのmount・device解放は前節の権限制約により引き続き未確認である。
追加の製品build・QEMU・容量測定は行っていない。

## 後片付け待機中の経過表示

修正commitは`84c6a8a0c5da9510aab677d9fa2ecc830008f8b4`である。
通常のprogressを停止した後、同じRAM作業directory内に後片付け専用のtimerを作る。
監視の終了待ちから残存確認が終わるまで、1秒ごとに英日の経過秒数と
`Cancellation unavailable / 中断不可`を表示する。通常の「中断できます」には戻さない。
timerは後片付けが終わってから停止し、通常完了のcallbackの最終読取りには影響させない。

host試験では、署名検証の期限後に監視の猶予を3秒にして経過表示を確認した。
解放に失敗するfixtureでは、残存確認の5秒間にも経過が進み、少なくとも4秒の表示があることを確認した。
両方で、秒数が逆戻りせず、英日で秒数と中断不可が表示されることを検査した。

```text
Ran 45 tests in 50.427s

OK (skipped=1)
```

[原票](review-cleanup-elapsed-tests.txt)。45件中44件成功、実kernel用1件は既定のskipである。
変更したwrapperのShellCheckは終了0、出力なし。
実kernelの後片付けとLCD表示は未確認のままである。
追加の製品build・QEMU・容量測定は行っていない。
