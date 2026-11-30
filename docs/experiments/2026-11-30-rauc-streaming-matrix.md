# RAUC⑥bの全matrix

- 状態: 全31本実行、29本成功・2本失敗。readback中cancelの別ID追試は成功、429は識別不能のまま
- 日付: 2026-11-30
- main: `3e276db1a1ac2022109d59b55e652dfaec024dfb`
- 関連: [前回の予備測定](2026-11-30-rauc-streaming-qemu.md)、[測定器のReview修正](2026-11-30-rauc-streaming-qemu/review.md)

## 目的と採否の基準

許可された10時間以内でfull・A/A・adaptive cold・warm・corruptを各5本、
403・継続429・Range拒否200・切断・install中cancel・readback中cancelを各1本実行する。
正常25本は両imageのreadback、trying=B、tryboot要求を必要とする。
故障6本は非0、非activate、lock解放、RAUC資源残存なしを必要とする。
全試行で実行中slotと共通bootへの書込み0を必要とする。判定はmainの測定器をそのまま使う。
429はheader送信後の再要求間隔から正常時の基準の最大値を引き、3秒以上を必要とする。
基準が足りない場合は「区別できない」として失敗に数える。
adaptiveは両imageでblock-hash-index完了の証拠を必要とし、通常copyへのfallbackは成功にしない。

## 再利用と条件

開始時の空きは304 GiB。製品source `9228169`以降の差分は測定器・試験・文書であり、
製品のoverlay・設定・依存には変更がない。前回完了済みのbuildを再利用し、再buildやreconfigureはしない。
`O=output-rauc-streaming-qemu-1796010422/build`。開発imageは
`sha256:d36ae25cd56a7fd4e1354a22fa5c38b3eaacc15f317a97e2065936d265c62e74`。
旧seedにはadaptive logの捕捉機能の記録がないため使わず、現行scriptでfixtureとseedを新設する。
旧full 1本も測定器とfixtureが異なるため、今回の5本には含めない。全31本を新しく実行する。
fixture用CAのみ追加し、製品のTLS・CMS検証は維持する。初期版100から署名済みの版200へ更新する。
QEMUは毎回起動し直し、同じseedの写しを使う。host page cacheとCPU affinityは未制御である。
warm/corruptのcacheはseedからhostで作る列であり、過去のRAUC更新で自然に残ったcacheではない。

## 手順と時間上限

```sh
docker/msd-dev python3 board/cardputerzero/tools/bench/rauc-streaming-matrix.py \
  --build /work/output-rauc-streaming-qemu-1796010422/build \
  --build-source 922816928c5637fbdc07020dd445f109b7a90ff4 \
  --output-dir /work/output-rauc-streaming-matrix-1796036078 \
  --budget-seconds 36000 --timeout 1800
```

新しい実行器は準備からの単一の期限を持ち、1本の期限も残り時間で制限する。
失敗した試行も保存して次へ進む。残りの見積りが期限を超える場合、又は空きが10 GiB未満なら次の試行を始めない。
既測定の条件は実行時間の最大値に25%を加え、未測定の条件はfullの最大値の1.5倍、
fullがまだなければ900秒を使う。最後に記録用の600秒を確保する。
full・A/A・cold・warm・corruptを1本ずつ5巡し、その後に故障6本を実行する。
製品の不具合はこのbranchでは修正しない。fs-compareは実行しない。

RAUCの既定1秒との実比較は、固定したsourceで待機を変更する設定がなく、patchが必要なため省略する。
その比較は未確認とする。

## 結果・失敗・log

最初のmatrixは2026-11-30 10:58:31 UTCに開始し、準備を含め19,204.855秒、約5時間20分で終了した。
fixture・seed・indexの準備は471.293秒、そのうちseedの起動・検査は427秒だった。
計画31本に対して31本実行、29本成功・2本失敗。未実施・重複run IDはない。
途中の失敗で停止せず、最後のcancelまで実行した。時間・容量のguardによる中止もない。
追試は元の失敗と別に数え、性能の中央値へ混ぜない。

### 正常系25本

時間は更新区間のguest uptime差。括弧内は最小〜最大、単位は秒である。
HTTP bodyはserverが送ったbytesであり、guestのRXとは異なる。

| 条件 | 成功/実行 | 更新時間の中央値（最小〜最大） | host全体時間の中央値 | HTTP body、全5本同値 |
|---|---:|---:|---:|---:|
| full | 5/5 | 468.61（453.59〜478.71） | 563.028 | 36,325,884 |
| A/A | 5/5 | 464.47（451.51〜465.72） | 556.821 | 36,325,884 |
| cold | 5/5 | 781.06（778.27〜835.07） | 883.627 | 21,981,802 |
| warm | 5/5 | 543.49（538.12〜555.51） | 671.630 | 21,981,802 |
| corrupt | 5/5 | 542.27（531.97〜558.44） | 668.811 | 21,981,802 |

host全体時間はseedの写し・hash・起動・解錠・検査・更新・終了を含む`wall_seconds`である。
`boot_and_probe_seconds`はその一部を整数秒で記録した値であり、両者を混同しない。
全正常試行で両imageの全長readback、trying=B、tryboot要求の記録、primary=A、版下限100、
lock解放、RAUCのmount・device残存なしを確認した。firmwareの実際のB起動は試していない。

次の値はbytes。RX・RAM・dataへのwriteは中央値、非実行slotへのwriteは全5本同値である。
RAMは200msごとのsystem used sampleの最大値で、RAUCだけのRSSでも真の瞬間peakでもない。

| 条件 | guest RX | RAM sample peak | p3、非実行boot write | p6、非実行rootfs write | p7、data write |
|---|---:|---:|---:|---:|---:|
| full | 38,228,113 | 73,228,288 | 67,108,864 | 27,164,672 | 1,818,624 |
| A/A | 38,243,196 | 73,908,224 | 67,108,864 | 27,164,672 | 1,753,088 |
| cold | 23,176,853 | 79,691,776 | 16,384 | 20,795,392 | 4,042,752 |
| warm | 23,181,013 | 78,020,608 | 16,384 | 20,795,392 | 3,563,520 |
| corrupt | 23,141,543 | 76,546,048 | 16,384 | 20,795,392 | 3,293,184 |

p7は更新区間だけの値である。warm/corruptはこの前にindexを置くため、別途3,219,456〜3,252,224 bytesを書いた。
この準備writeを含む生の値はCSVの`precondition_p7_write_bytes`で分けている。
coldの開始時index論理長は0、warm/corruptは1,473,024 bytesで、終了時は全adaptive試行とも1,473,024 bytesだった。
全31本でp1、実行bootのp2、実行rootfsのp5へのwriteは0だった。

### adaptiveの証拠と限界

全15本で両imageのblock-hash-index完了logとaccess statsを捕捉した。通常copyへのfallbackはなかった。
corruptは各indexの32-byte hash列を1要素ずらし、deviceの内容は変えない条件である。
warm/corruptの配置時にはSHA-256をguestでも確認し、異なるseedのindexを使っていない。

ただし、今回のlogはcold・warm・corruptともactive_slotの成功hitが0だった。
corruptの更新成功は確認したが、破損entryを実際に読んで不一致を検出した証拠はない。
active slot由来の再利用効率や、破損entryの検出・回復経路を検証済みとはしない。
active_slotのhitが0だから通常copyだった、とも扱わない。両imageのadaptive完了は別のlogで確認している。

### 故障・中断6本

「成功」は故障注入の受入に成功した意味で、更新commandの成功ではない。
時間はguest uptime差、bodyはbytes。非0・非activate・lock解放・資源解放の条件を満たす必要がある。

| run ID | 判定 | 更新時間 | HTTP body | 観測 |
|---|---|---:|---:|---|
| 403-1 | 成功 | 66.42 | 5,298,905 | 13要求へ403を適用し、更新は非0 |
| 429-1 | 失敗 | 294.07 | 5,169,124 | 更新は安全に拒否したが、Retry-Afterの判定は区別できない |
| 200-1 | 成功 | 78.31 | 100,424,188 | 13要求へRange無視の200を返し、更新は非0 |
| disconnect-1 | 成功 | 153.34 | 5,511,676 | 84要求の本文切断と再試行上限を確認、更新は非0 |
| cancel-install-1 | 成功 | 341.95 | 36,325,884 | write開始後にTERM、中断保留後に安全な境界で非0 |
| cancel-readback-1 | 失敗 | 484.31 | 36,325,884 | TERMを注入できず更新0、trying=B・tryboot要求あり |

403・429・200・切断・install中cancelはtrying空、readback印なし、版下限100、primary=A、lock解放、資源残存なしだった。
429-1とcancel-readback-1は共通superviseが`ValueError`を保存し、元のvalidatorの説明を落としていた。
CSVには元の`QEMU supervision failed: 1`を残し、保存済みlogを同じvalidatorへ再入力した説明を
[失敗の再診断](2026-11-30-rauc-streaming-matrix/diagnostics.json)へ分けた。
この2本はQMP quitではなくSIGTERMでVMを終了したが、終了0・reaped=trueだった。
これを試験成功への読み替えには使わない。

### 429の判定

slotへの実write後に故障を有効にし、84要求へ429を適用した。
wrapperは更新1、trying空、readback印なし、再実行案内ありで終了した。
一方、同じ試行の正常応答のbody末尾から次の要求までの基準は68区間あり、最大4.825745982秒だった。
429のheader flushから同じpath/rangeへの再要求は71区間、最小3.152471446秒だった。
固定した式の最小の差は−1.673274536秒で、必要な3秒を満たさない。

最初に失敗した比較は次のとおりで、結果を見て閾値や基準を変えていない。

```text
Retry-After indistinguishable / 区別できない: interval=3.235956194999744s minus baseline_max=4.82574598199426s is less than 3s
```

応答bodyの転送時間は基準に入れていない。最大の基準はHTTP event 2→3である。
この結果はRAUCがheaderを無視した証拠ではなく、規定の判定では区別できなかったという失敗である。
実RAUCを1秒へ変更する比較はpatchが必要なため行っておらず、未確認である。

### readback中cancelの失敗と追試

元のguest helperは`/proc/*/cmdline`が特定の`dd ...`表記に一致し、`rchar`が1MiBを超えた場合だけTERMを送る。
cancel-readback-1では`MSD_CANCEL=readback`がなく、更新は0でtrying=Bを保存した。
したがって製品が中断を無視した、と結論づけない。
実行中processのcmdlineの写しは残っていないため、一致しなかった細かな理由は未確定である。
BusyBoxのstandalone/noforkは無効、kernelのTASK_XACCT・TASK_IO_ACCOUNTINGは有効であり、
それらが無効だから失敗した、という候補は採らない。

修正は測定用guest helperだけで、製品のscript・binary・設定は変えていない。
readback固有のFIFOが存在し、p3を開くfdを持つprocessの`rchar`が1MiBを超えたことを確認してTERMを送る。
argvの表記に依存せず、FIFOなし・別device・読取り不足・io消失／不正値をhost試験で拒否した。
別のfixture・seedを作り、cancel-readback-2という新しいIDへ保存した。
旧31本のseedやlogは変更せず、追試を正常系の性能比較へは混ぜない。

追試は成功した。p3を開いた`/proc/4720/fd/0`と`rchar=29362979`を記録してTERMを送り、
`Cancellation pending`の後、`Update cancelled at a safe boundary; not activated`、更新1、
trying空、readback印なし、primary=A、版下限100、lock解放、資源残存なしを確認した。
QMP quit・終了0・reaped=true、fallbackなしだった。

更新区間468.08秒、boot/probe 549秒、HTTP body 36,325,886 bytes、RX 38,271,394 bytes、
RAM sample peak 73,293,824 bytes、p3/p6/p7 writeは67,108,864 / 27,164,672 / 1,572,864 bytes。
p1・p2・p5 writeは0だった。元の31本と同じ製品buildだが、fixture・証明書・seedは作り直している。
追試seedの起動・検査は386秒、hashは`63415f3711c85b23c216fa340e415aa97266657f9ae2ba33d99710ddf26a186c`。
修正helperのhashは`28b9c10109584bf2453d20d7b3e0c9648e939d3fd46a2e5a6024b921b5759621`である。

結果fileの最終更新は2026-11-30 16:39:23 UTCだった。最初の実行器の開始から20,451.867秒、
約5時間41分で追試まで終了した。branch作成からの事前準備233秒を足しても約5時間45分で、10時間以内である。
最初の31本の失敗2本は消さず、追試成功1本を足した計32本として保存する。

## 原票・入力・再集計

- [生値CSV](2026-11-30-rauc-streaming-matrix.csv)：最初の31本と追試1本。失敗は`valid=0`で残し、追試も正常系の中央値へ混ぜない。
- [run別JSON](2026-11-30-rauc-streaming-matrix/rows.json)、[集計](2026-11-30-rauc-streaming-matrix/summary.json)。全列、重複ID、非有限値、反復数を確認する。
- [追試原票](2026-11-30-rauc-streaming-matrix/retry-rows.json)：旧31本と別に保存。
- [入力・tool・seed・終了状態](2026-11-30-rauc-streaming-matrix/metadata.json)：fixture、署名bundle、TLS CA、CMS CA、index、seed、scriptのhash。
- [429の時刻の生値](2026-11-30-rauc-streaming-matrix/429-timing.csv)：全153 eventから判定に必要な列を抽出。indexは0始まり。
- [各runの抜粋](2026-11-30-rauc-streaming-matrix/runs.excerpt.txt)、[seedの正の対照とidle](2026-11-30-rauc-streaming-matrix/seed-control.txt)。抜粋の改行はLFにそろえる。
- [省略した全文logの長さとSHA-256](2026-11-30-rauc-streaming-matrix/logs.json)：update・serial・HTTP・precondition・process終了状態など。全文はrepo内の元の出力に保持するが、公開済みartifactとは扱わない。秘密鍵・PIN・disk全文は収録しない。

CSVとseed対照の公開用の写しは改行をLFにそろえ、末尾空白を除く。数値と元のlogは変えない。

測定moduleのSHA-256は`c7e9ddfba4f9b17fe8737b11ce15c8f674c22d32ddee3ce25ceed31c6fd69556`、
10時間実行器は`3d9f6680104cf3dfab8b29b7728a72799ee8ecfb2b9653568b2824406c223d79`。
最初の31本のguest helperはmainの`c313c34952775ddefd336048aba19895e08c66c30798d7eb63e98c7dadff660b`で、追試だけ修正版を使う。
fixtureの`implementation`は準備時のbase HEADであり、未commitの測定器は別記したscript hashで識別する。
旧pilotの測定moduleは`d204787660ede8b07b8d23269e0b283c4507c542280ee91b084decc093ebe5cf`で、一致しないため今回へ算入しない。

実行環境はUbuntu 26.04.1 LTSのhostと固定した開発container。
QEMU 11.1.3、raspi3ap・512MiB・icount=off、kernel 6.18.64-v8、RAUC 1.15.2、OpenSSL 3.5.9、GCC 14.3.0を使った。
Buildrootの固定sourceとccache無効で作った旧buildを使い、今回はmake・reconfigureを実行していない。
QEMU binaryのhashは`82248f8b0b31dcdc63d59c3f21b1f57a74e3f57346c582d740d33c0e8edcef04`、
kernel Imageは`15060ae3f7f7901c79e8f188ed68cb51a2a3a18f8696f791fbe52af370f2714f`。
製品SDのhashは`174a8bbc924387e3c582e6357022ff5ed0b8e82cb59320f6ea6a1b589fe0fbba`、
製品CMS CAは`8df833493f1f46ed6d32cbc5e802e3987a8a685b2906b849c342ac4988103b00`で、旧buildの記録と一致した。
今回のseedは`c020ae7ecf9dead2b9f0b804c95e9dfd50be256a71d41ef9bdbfd29a2d4c2244`、`adaptive-log-v1`を持つ。
全runで元seedのhash不変を確認した。seedのcontrol writeとidleの生値は上記原票を参照する。

fixtureのmksquashfsでは、共通sort表にある未収録moduleに`Cannot stat sortlist entry`の警告が出た。
固定containerで必要なtoolとmodule構成を確認し、前回同様の非致命的警告と判断した。
fixture作成は完了し、RAUCの`Verified inline signature`も確認した。build失敗としては数えない。

### 再実行

新しいclone・作業branch・未使用の出力先を使う。製品buildがなければ、
[前回の再生成手順](2026-11-30-rauc-streaming-qemu.md#再生成の手順)で製品source `9228169`から作る。
その後、本branchの測定器を取り出す。最初の31本は旧guest helperで測ったため、実行前に次の1 fileだけをmainから取り出す。
これは再現用の別作業treeで行い、測定中にはfileを変えない。

```sh
git archive 3e276db1a1ac2022109d59b55e652dfaec024dfb \
  board/cardputerzero/tools/bench/rauc-streaming-qemu-guest.sh | tar -x
```

冒頭のmatrix commandの出力先を新しくして実行する。出力先は鍵の生成前にローカルの`.git/info/exclude`へ登録する。
TLSの証明書とfixtureは毎回生成するため、再実行のhashや時間が元と一致するとは限らない。
追試は本branchの修正版guest helperへ戻した別treeで、同じ製品buildを使い、次の順に実行する。

```sh
TOOL=board/cardputerzero/tools/bench/rauc-streaming-qemu.py
BUILD=/work/output-rauc-streaming-qemu-1796010422/build
RETRY=/work/output-rauc-streaming-matrix-1796036078/readback-retry
docker/msd-dev python3 "$TOOL" prepare --build "$BUILD" --fixtures "$RETRY/fixtures" --output-dir "$RETRY/fixtures"
docker/msd-dev python3 "$TOOL" seed --build "$BUILD" --fixtures "$RETRY/fixtures" --output-dir "$RETRY/seed" --timeout 800
docker/msd-dev python3 "$TOOL" run --build "$BUILD" --fixtures "$RETRY/fixtures" \
  --output-dir "$RETRY/cancel-readback-2" --seed "$RETRY/seed/disk.img" --variant cancel-readback --timeout 800
```

実行時はprepareの外側にhostの`timeout --signal=TERM --kill-after=30 1800`、seed/runには各900秒を付けた。
追試開始時にも元の10時間の期限まで余裕があることを確認した。追試のための製品buildはしていない。

保存済みの元出力がある場合、次でCSV・JSON・抜粋・全文hashを再生成できる。
この再集計はQEMUを起動しない。全logを失った場合は、収録済みのCSV/JSONの再集計と全文logの再確認を区別する。

```sh
python3 board/cardputerzero/tools/bench/rauc-matrix-record.py \
  --source output-rauc-streaming-matrix-1796036078 \
  --driver-log output-rauc-streaming-qemu-1796010422/matrix-authorized-1796036078.log \
  --output-dir output-rauc-streaming-matrix-1796036078/publication-new
```

`results.csv`を同名CSV、その他の生成fileを本記録と同名のdirectoryへ対応させる。
全文logは再実行で再生成できるが、別の実行なので元のSHA-256との一致は要求しない。
元のlogの照合には`logs.json`の相対path・bytes・SHA-256を使う。`driver.log`だけは`--driver-log`で渡したfileを指す。

host試験は計測器・fixtureが39件、実行器・記録出力が6件成功した。
記録出力では通常の書出し、上書き拒否、空・重複ID・非有限値の拒否も確認した。
ShellCheckは変更したguest helperとtest runnerを対象に終了0だった。

## 結論と未確認

このfixtureではadaptiveのHTTP bodyはfullより約39.5%少なく、非実行slotへのwriteも減った。
一方で更新時間はfullより長く、RAMとdataへのwriteは増えた。転送削減をそのまま高速化・低write全般とは呼ばない。
warmはcoldより短かったが、host page cacheやCPU affinityは未制御で、A/Aの結果も統計的同等性を証明するものではない。
正常25本と故障4本の受入は成功し、429は識別不能、元のreadback中cancelは注入失敗だった。
readback中cancelの追試は成功したが、429を含む全条件の受入完了とはしない。
測定で製品の不具合と確認できたものはなく、製品codeはこのbranchでは変更していない。

QEMUの値は実機性能ではない。実機tryboot・実SDの電源断・LCD・実GitHub signed URLの有効時間は未確認である。
実RAUCの1秒比較、active slotからの再利用、破損entryの読出し後の不一致検出も未確認である。
fs-compareは実行していない。
