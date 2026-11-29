# RAUC唯一writerへの切替えの受入

- 状態: QEMU受入の全条件を通過。実機は未確認
- 日付: 2026-11-29
- 担当: Devin
- 関連: [導入契約](../design/rauc-update-contract.md)、[更新手順](../UPDATE.md)

## 目的と仮説

RAUC⑤bのローカルfile入口でA→B→Aを更新し、healthによる確定と版下限の保存を確認する。
旧版・同版・異なるCAのbundleは、slotへの書込み前に拒否されると予想する。
実装の基準commitは`0e8dc74b499d767528fc31199fbab3c2aa2b1cd8`である。

## 採否の基準（実行前）

- Aの版100からBの200、Bの200からAの300へのinstallが各1回成功する。
- 各install後はreadback済みmarkerとtryingが対象slotを指し、p1のprimaryはまだ旧slotである。
- 試し起動のhealth後だけprimaryが対象slotとなり、tryingが空、下限が200、次に300となる。
- 同CAで署名した99・100と、異なるCAで署名した201は終了値が非0となり、p2・p3・p5・p6のwrite sector増分が全て0である。
- 計測器の正対照ではp3の既存の先頭sectorを同じ内容で書き戻し、p3のwrite sector増分が0より大きい。
- 正常なinstallではinactiveのboot・rootfsのwrite sector増分が共に0より大きく、activeの2区画は0である。
- 通常起動のS99では下限を保存し直さず、その同期区間のSD write増分が0である。
- guestに旧command・旧公開鍵directoryがなく、RAUCの新しい入口がある。
- 状態遷移の機能試験なので各条件1回とする。時間の性能比較や実機の電源断の保証には使わない。

## 条件

既存の`O=output-rauc-backend`をwarmで再利用する。downloadとccacheも再利用する。
`msd-data-unlock-rebuild`で初回下限初期化を含むbinaryを再構築し、full makeでoverlayとpost-buildを適用する。
RAUC・kernel・Buildrootの固定値は変えず、開発buildの`MSD_UPDATE_VERSION=100`だけを明示する。
build出力と試行の出力は分け、試行directoryが存在する場合は新しい名前で実行する。

payloadのrootfsはtargetの複製から作り、版99・100・200・201・300を設定する。
測定用のrootfs変更はS99前後のSD counterと終了値の出力、reboot要求の記録への置換だけである。
04以降のboot imageには試験用の`msd-writer-fixture-version.txt`を加え、署名する各版の内容を区別する。製品のpost-imageと起動用の設定は変えない。
初回Aの複製だけに入力bundleを入れ、guest初回起動後に明示的な準備操作で/dataへコピーする。
秘密鍵はhostのignore済み出力に置き、guest・image・CSVには入れない。
全bundleは開発用P-256署名とし、異CAの負対照だけ別の開発CAを使う。

## 手順

```sh
export MSD_DEV_IMAGE=msd-dev:work-rauc
docker/msd-dev make -C output-rauc-backend msd-data-unlock-rebuild
docker/msd-dev env MSD_UPDATE_VERSION=100 make -C output-rauc-backend -j2
docker/msd-dev python3 board/cardputerzero/tools/bench/rauc-writer-qemu.py \
  --build output-rauc-backend --output-dir output/rauc-writer-qemu-01
```

QEMUは同時に1本とし、SD imageの複製だけを接続する。fs-compareは実行しない。
既存harnessと同じく、firmwareの代わりにDTのpartition・trybootとcmdlineのroot・rauc.slotを指定する。
入口の`reboot '0 tryboot'`要求を記録し、その成功後にだけ次のslotを指定して再起動する。
これは実firmwareのtryboot処理・自動fallback・実SDの電断試験ではない。

## 結果

04の全5段階が終了値0で完了し、harnessの最終結果は`passed`となった。
元のSD imageは前後で同じSHA-256だった。QEMUは全てQMP quitで終了し、reaped=trueで回収した。fs-compareは実行していない。

- [全原票JSON](2026-11-29-rauc-writer-switch-04.json): command、応答、終了値、版、binary・bundleのSHA-256、区画配置

JSON原票はharnessの出力からそのまま複写し、`cmp`で一致を確認した。各counterの取得値を含み、下表ではその差分をbytesで集計した。公開した応答は認証操作後のcommand区間だけである。
全5段階のserial logでも既存harnessの秘密情報漏えい検査を通過した。秘密鍵と認証情報は記録へ含めていない。

### 状態遷移

| 段階 | 実行slot / 版 | tryboot | health後のprimary / 下限 | health同期区間のSD write bytes | host所要秒 |
| --- | --- | --- | --- | ---: | ---: |
| A-normal | A / 100 | 0 | A / 100 | 0 | 1281 |
| B-trial | B / 200 | 1 | B / 200 | 455680 | 62 |
| B-normal | B / 200 | 0 | B / 200 | 0 | 378 |
| A-trial | A / 300 | 1 | A / 300 | 455680 | 63 |
| A-final-normal | A / 300 | 0 | A / 300 | 0 | 54 |

初回の下限100は製品の初期化処理が作った。手動のinitは呼んでいない。
正常更新の直後には、両imageのreadback済みmarker、対象slotのtrying、旧primary、変更前の下限を検査した。
次のtrialのhealth後にprimaryと下限が切り替わり、tryingが空となることを検査した。
通常起動のhealthでは書込みが0であり、同じ下限を保存し直していない。
表の時間は各条件1回のhost計測値で、準備・console操作・同期も含む。性能比較には使わない。

### slotへの書込み

単位はbytesで、Linuxの各partitionの`stat`第7fieldの増分×512である。
installの区間には署名・版の検査、install、readback、trying保存、reboot要求を含む。p1とp7の書込み量をこの表から推定しない。

| 条件 | 終了値 | p2 (boot A) | p3 (boot B) | p5 (root A) | p6 (root B) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 計測器の正対照 | 0 | 0 | 4096 | 0 | 0 |
| 旧版99の拒否 | 1 | 0 | 0 | 0 | 0 |
| 同版100の拒否 | 1 | 0 | 0 | 0 | 0 |
| 別CAの201の拒否 | 1 | 0 | 0 | 0 | 0 |
| A→B / 200 | 0 | 0 | 16384 | 0 | 18739200 |
| B→A / 300 | 0 | 16384 | 0 | 18739200 | 0 |

正対照は同じ内容の512 bytesの書戻しだが、kernelの計数は4096 bytesだった。
双方のinstallでactiveの2区画は0、inactiveの両区画は正となった。adaptiveによる再利用があるため、write量はimageの全長とは一致しない。
全長の合否はwrite量ではなく、署名済みの長さとSHA-256を使う`rauc-readback`の成功で確認した。
guestでは旧commandと旧trust directoryの欠損、および新入口の存在も検査した。

### 固定値と入力

| 項目 | 値 |
| --- | --- |
| 実装commit | `0e8dc74b499d767528fc31199fbab3c2aa2b1cd8` |
| 実験scriptのSHA-256 | `f3578afff37e5e4aa182accb392254d9bc13965664d9cd75eea564d973092ab1` |
| 開発image ID | `sha256:3e45df0ab536bf9e143510609d4da48b15a3210d574947bf779f0f1c32f84a9b` |
| QEMU | 11.1.3 / raspi3ap / 512 MiB / icount off |
| RAUC / OpenSSL | 1.15.2 / 3.5.9 |
| mcopy / GCC | GNU mtools 4.0.48 / 14.3.0 |
| 元SD imageのSHA-256 | `9e44a461b4121dfba39458e3b9ebd8afaff390d5ae6899bbaeed95dea96410a7` |

kernel・rootfs・初期化helper・入口・S99・全bundleのSHA-256は原票JSONに記録した。
GCCの出力にある`Buildroot 2021.11-18033-g83947c7bb6`は外部toolchainの表示であり、製品のBuildroot固定値を戻したという意味ではない。
製品のBuildrootは2026.08.2、固定commitは`bbbdab36565d4941b6b0449a0eedb5aac8a10c2e`のままである。
再実行時は手順の出力先を`output/rauc-writer-qemu-04`のように未使用の名前へ変える。

### 確認できていないこと

rebootは要求を記録するstubであり、その後の各bootはhostがDTとcmdlineを選んで開始した。
firmwareのone-shot tryboot、失敗時の自動fallback、CM0 selector、実SDの電源断耐性は検証していない。
LCD・CJKの描画も視覚検査していない。512 MiBで最大slot長の任意のbundleを扱える保証や、実機での所要時間の評価ではない。

### 04の開始前に記録した修正

最初のbuildはdownload先がread-onlyで失敗し、repository内のdownload先を指定して成功した。
01はcompilerの推定pathが存在せず、QEMUの開始前に停止した。
エラーは`FileNotFoundError: [Errno 2] No such file or directory: '/work/output-rauc-backend/host/bin/aarch64-buildroot-linux-gnu-gcc'`だった。
`make printvars VARS=TARGET_CC`から実際のcompilerを取得するように直した。

02はAの初期化後にcounterの先頭へshell promptが重なり、解析を拒否して停止した。更新commandの実行前である。
[原票](2026-11-29-rauc-writer-switch-failed-02.json)を保ち、開始markerの前へ改行を追加した。通常S99のwriteは0 bytesだった。

03は99・100・別CAの201を全てslot write 0 bytesで拒否し、200のinstall・全長readback・trying保存・tryboot要求まで成功した。
ただしboot imageが初期slotと同じで、adaptiveが全chunkを再利用した。p3のinstall増分は0 bytes、p6は18,739,200 bytesである。
[原票](2026-11-29-rauc-writer-switch-failed-03.json)を保ち、「両inactive領域のwriteが正」という計測器の条件で失敗とした。
この条件を緩めず、04ではbootの版markerを署名対象へ追加して両imageを異なる内容にする。製品の挙動の修正ではない。
