# RAUC入口の前段progressの追補確認

- 状態: 修正後のimageで全5段階を通過。実機は未確認
- 日付: 2026-11-29
- 担当: Devin
- 前回: [唯一writerの受入04](2026-11-29-rauc-writer-switch.md)

## 目的と採否

04で機能の受入を通過した後、lock取得・slot照合・同意確認の前後表示が不足していると分かった。
この3段にも英日併記の0%・100%と中断可否を表示する。I/Oの順序・署名・版・readback・tryingの条件は変えない。
host試験で表示を検査し、修正した入口を含むimageで、同じharnessの全5段階を1回ずつ確かめる。
採否は04と同じで、A→B→A、health確定、下限100→200→300、拒否3種類でslot write 0、通常healthのwrite 0、正対照と両inactive領域のwriteが正であることとする。

## 条件と手順

SDK・download・ccacheをwarmで再利用し、`MSD_UPDATE_VERSION=100`のfull makeで新しい入口をimageへ反映する。
同じ開発image、kernel、RAUC 1.15.2、OpenSSL 3.5.9、Buildroot固定値を使う。
試験用のboot版marker、S99のcounter、reboot要求のstubも04と同じである。更新した製品部分は入口の表示だけである。

```sh
export MSD_DEV_IMAGE=msd-dev:work-rauc
export BR2_DL_DIR="$PWD/dl"
docker/msd-dev env MSD_UPDATE_VERSION=100 make -C output-rauc-backend -j2
docker/msd-dev python3 board/cardputerzero/tools/bench/rauc-writer-qemu.py \
  --build output-rauc-backend --output-dir output/rauc-writer-qemu-05
```

QEMUは同時に1本で、元SDの複製だけを使う。fs-compareは実行しない。
bootの切替えはhostのDT・cmdline指定であり、実firmwareのtryboot、自動fallback、実SDの電断、LCD・CJKの視覚検査を保証しない。

## 結果

`a28836cd461042e266277e9a3607f7be68e071a8`をbuildし、05の全5段階が終了値0で完了した。最終結果は`passed`である。
[原票JSON](2026-11-29-rauc-preflight-progress-05.json)は出力をそのまま複写し、`cmp`で一致を確認した。
commandと応答、各counter取得値、bundleとbinaryの全SHA-256はこの原票に含む。
全QEMUがQMP quitで正常終了し、reaped=trueで回収された。全5段階のserial logで秘密情報漏えい検査も通過した。

### 表示と状態遷移

両方向の正常installの原票で、3段×開始・完了の計6行に、英日併記の段名・0%/100%・中断可能の表示があることを検査した。
実際のy/N同意を使い、署名・版検査からinstall、全長readback、trying保存、tryboot要求まで成功した。
試験用の自動同意optionは拒否3条件にだけ使った。

| 段階 | 版 / tryboot | health後のprimary / 下限 | health同期区間のSD write bytes | host所要秒 |
| --- | --- | --- | ---: | ---: |
| A-normal | 100 / 0 | A / 100 | 0 | 1271 |
| B-trial | 200 / 1 | B / 200 | 455680 | 63 |
| B-normal | 200 / 0 | B / 200 | 0 | 408 |
| A-trial | 300 / 1 | A / 300 | 455680 | 63 |
| A-final-normal | 300 / 0 | A / 300 | 0 | 53 |

初回の下限100は製品の初期化処理で作られた。
install直後は旧primaryと下限を保ち、対象slotのreadback済みmarkerとtryingがあることを検査した。
trialのhealth後だけprimaryと下限が切り替わり、tryingが空になる。通常S99の同期区間では書込みが0だった。
時間は準備とconsole操作も含む1回のhost計測値であり、性能比較には使わない。

### slotへの書込み

各partitionのLinux `stat`第7fieldの差分×512で、単位はbytesである。p1とp7の量をこの表から推定しない。

| 条件 | 終了値 | p2 (boot A) | p3 (boot B) | p5 (root A) | p6 (root B) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 計測器の正対照 | 0 | 0 | 4096 | 0 | 0 |
| 旧版99 | 1 | 0 | 0 | 0 | 0 |
| 同版100 | 1 | 0 | 0 | 0 | 0 |
| 別CAの201 | 1 | 0 | 0 | 0 | 0 |
| A→B / 200 | 0 | 0 | 16384 | 0 | 18726912 |
| B→A / 300 | 0 | 16384 | 0 | 18726912 | 0 |

正対照で計数器の反応を確認し、拒否3種類は全slot 0、正常installはinactiveの両imageだけが正となった。
全長readbackはwrite量から推定せず、署名済みの長さ・SHA-256との一致で確認した。
別CAの201はhostで発行元CAを信頼した`rauc info`にも通り、version=201を得た。壊れたbundleを負対照にしたのではない。
host試験20件も修正後に成功し、前段の6行の表示、lock・同意・trial・各失敗の拒否を検査した。

### 入力と再現条件

- 元SD imageのSHA-256: `2963e5f07e5e966828bd8f44472e72b8afaf438c5ecf1da96fc22ce3401e2990`
- 前後の元imageのhashは一致し、`input_unchanged=true`だった。
- 入口のSHA-256: `c74ebc514ca4d3acbc1c1e87d0fc97e7649f3f39776759ad3040a967e9ace4c3`
- harnessのSHA-256: `f3578afff37e5e4aa182accb392254d9bc13965664d9cd75eea564d973092ab1`

開発image IDと固定toolは04と同じで、QEMU 11.1.3、RAUC 1.15.2、OpenSSL 3.5.9、mcopy 4.0.48、GCC 14.3.0だった。
build時にも新入口とtargetの一致、旧commandと旧trust directoryの欠損を確認した。
05に新しい失敗試行はない。先行したcompiler・counter解析・同一boot内容の失敗は04の記録に保っている。
firmware・実SD電断・LCD/CJKに関する未確認の範囲は事前登録から変わらない。
