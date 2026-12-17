# task 77: format前の空領域検査での起動停止

状態は原因調査完了。日付は2026-12-17。
[期限付きretryの実装と受入れ](2026-12-17-t77-terminal-retry.md)へ続く。
以下は製品修正前の調査記録で、失敗率と未確認範囲は当時の条件を示す。

再現した停止の直接原因は空領域のreadではなく、progressを表示するTTYのwriteが
`EAGAIN`となり、その一時エラーを起動失敗として返したことだった。
毎秒の観測用serial出力を加えた5並行で1件、逐次5件と観測用出力なしの5並行では0件。
観測器との出力競合が有力だが、kernel内部のlock競合と送信buffer不足はtraceで区別していない。
過去3件にはerrnoがなく、すべてを同じ原因へ確定帰属はしない。

[CSV](2026-12-17-t77-fresh-read-check.csv)は新規16件の全結果、
[JSON](2026-12-17-t77-fresh-read-check.json)は診断行・raw hash・成否別の集計。
過去13件はarchiveの`prior.json`と元logを参照する。
過去の記録は[task 59の原因調査](https://github.com/uist1idrju3i/MSD-Linux/blob/80eaebd65a7a5b8c9cdb19b29f222dc094e3d410/docs/experiments/2026-12-17-t59-first-setup-commit.md)と
[R54](https://github.com/uist1idrju3i/MSD-Linux/blob/80eaebd65a7a5b8c9cdb19b29f222dc094e3d410/docs/experiments/2026-12-17-r54-auth-syncfs.md)。

## 目的と事前基準

task 59/R54の13試行中3件で、format前の空領域検査中にBoot stoppedとなった。
元logにはerrnoがない。読取り・非ゼロ検出・progress出力の失敗を区別する。
基準commitは`ad72d39bad73346a87deab316e87fbb5b50ef982`。

診断用の写しで逐次5回・5並行のfresh imageを走らせ、全結果を数える。
512 MiB全体の分類が戻るまでを観測窓とし、PINを入力せずQMPで終了する。full boot試験ではない。
正常の判定はclassify=0、失敗はその戻り値と下位の失敗箇所が一致すること。
過去の3件と新しい再現の帰属を分け、過去のerrnoは推測で補わない。
対案を棄却するには、pread・非ゼロbyte・端末出力のどれが実際に失敗したかを診断で確認する。
再現した場合は毎秒observerなしの対照も5並行で行い、観測器の影響を調べる。
非ゼロbyteを置く負の対照は分類失敗を検出できるかの確認で、自然発生の率へ混ぜない。

## 過去13件の停止境界

| run | 最後に表示したbytes / 536870912 | 経過秒 | 最初のBoot stopped行 | 前後のtick uptime秒 |
|---|---:|---:|---:|---|
| t59-first-05 | 427032576 | 248 | 346 | 266.05-268.06 |
| r54-auth-01 | 375455744 | 216 | 320 | 231.51-233.06 |
| r54-auth-04 | 443940864 | 254 | 374 | 269.09-271.10 |

元logの直前・直後はp7=0、dm-0なし。PIN設定・format・auth保存へ進んでいない。
3件すべての保存diskで、p7先頭から512 MiBが全0であることもhostから読んで確認した。
その領域のSHA-256は`9acca8e8c22201155389f65abbf6bc9723edc7384ead80503839f49dcc56d767`。
これは保存diskに非ゼロdataが残ったという対案を否定するが、当時のread syscallの成功を証明はしない。

3/13件、23.1%がこの停止。別のt59-first-02は空領域検査を324秒で完了し、
auth保存後に停止したため、この3件には入れない。残り9件の空領域検査完了は285-318秒。
失敗3件のhost load・同時QEMU数は元記録にないため、過去の負荷相関は未確認。
Boot stopped後もtickが続き、R54の2件は最後にhostの1800秒制限となった。
host timeoutが最初の停止を発生させた順序ではない。

## 実行されたコード経路

初回の呼出し元は[initのS02msd-data](../../board/cardputerzero/rootfs-overlay/etc/init.d/S02msd-data)。
`early-io`のQEMU状態から`msd-data-boot start qemu`を起動する。
`msd-data-unlock`のPIN入力helperは分類成功後であり、今回の失敗はその前。

1. [boot-main.c](../../package/msd-data-unlock/boot-main.c)の`main()`は
   `/dev/ttyAMA1`を`O_NONBLOCK`で開き、`msd_boot_classify()`を呼ぶ。
2. [boot.c](../../package/msd-data-unlock/boot.c)の`msd_boot_classify()`は
   `probe()`が未知のLUKS metadataなら、imageで定義した先頭512 MiBを64 KiBずつ比較する。
   正のshort readはその長さだけ進む。負のread、0 byte、非ゼロdata、scanning callbackの失敗を返す。
   scan全体に時間制限はない。
3. `boot-main.c::scanning()`は毎秒、進捗文を`ui.message()`へ渡す。
4. [terminal.c](../../package/msd-data-unlock/terminal.c)の`message()`から`put()`へ進む。
   `poll(POLLOUT, 1000)`の成功後にwriteするが、writeの`EAGAIN`を再試行せず負のerrnoで返す。
5. callbackの失敗は分類結果となり、`boot-main.c::main()`の`done`で
   `Boot stopped. Safe to power off.`を表示して終了1となる。
   S02も同じ文を出して停止するため、過去logでは2回表示される。

この経路には/dataのformat・HOME作成・hash保存・syncfsはまだない。
R54の認証保存後の遅延commitとは別の失敗である。

## 条件と診断

| 項目 | 実行値 |
|---|---|
| source基準 | `ad72d39bad73346a87deab316e87fbb5b50ef982`、最新origin/mainから分岐 |
| host | Linux 7.0.0-48-generic、glibc 2.43、CPU affinity 0-5 |
| QEMU | 11.1.3、raspi3ap、512 MiB、icountなし |
| toolchain / kernel | Bootlin 2026.08-1、GCC 15.3.0 / 6.18.64-v8 |
| Buildroot / squashfs-tools | 2026.11 / 4.7.5 |
| OCI image ID | `sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743` |
| warm出力 | `output-kernel-hardening-product`を再利用。reconfigure・全体再build・ccache操作なし |
| 元imageの由来 | 既存記録の`c0d58dae1aa8c6231fc57fa70f9149d8c23bbb12`。今回のsource基準からの全体buildではない |
| 変える条件 | 毎秒のobserverあり/なし、同時QEMU 1/5 |
| 変えない条件 | fresh diskの元、kernel、診断binary、scan長・判定・UIのtimeoutとsignal処理 |
| host制限 | 逐次900秒、並行1800秒/件。今回の新規試行では到達なし |
| 終了境界 | 分類結果を採取後、PINを送らずQMP quit。full boot・auth試験ではない |

元のdisk SHA-256は`f6346a5d13df57f87056b4c7b3313707b17c0a83a9e9b7822512d5bb28a4e25b`、
rootfsは`bad65c00602857a430a2da121519de7a32774b35767b7a959c5abc44d46dfe20`。
launcherと入力記録で照合した測定binaryのhashは次のとおり。

```text
run-qemu: sha256 d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36  QEMU
run-qemu: sha256 be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19  Image
msd-data-boot: 7cd87ddc814a72c5ccd9ab56a8c639e44dbb7f4e2903ab21501b2b6631abc296
```

製品の写しのboot-main.c・boot.c・terminal.cに診断を加え、`-Os`でcross compileした。
元の3 sourceはR54の保存済みsourceとbyte一致する。
read失敗・非ゼロbyte・TTY出力失敗・分類結果を区別して記録する。
判定、read長、timeout、非同期I/O設定、signal処理は変更していない。
診断は失敗後に別fdからserialへ出す。診断出力は元の戻り値とerrnoを保持する。
source配置や診断で時機が変わり得るため、元の製品binaryとの失敗率の同等性は主張しない。

observerはtask 59の写しで、毎秒counterをRAMの`/run/t59-first/samples`と
`/dev/ttyAMA1`へ出す。後者が製品UIと同じ端末への追加writerとなる。
observerなし条件はinitへの追加自体を省き、同じ診断binaryを使った。

## 再実行手順

archiveから`output/t77/run.py`と元imageのhashに対応するwarm出力を用意する。
下の出力先が既にある場合は、新しいrun名を使う。既存結果は上書きしない。

```sh
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- \
  python3 output/t77/run.py prepare --build output-kernel-hardening-product \
  --out output/t77/with-observer --observer
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- \
  python3 output/t77/run.py prepare --build output-kernel-hardening-product \
  --out output/t77/without-observer
docker/msd-dev python3 output/t77/run.py batch \
  --build output-kernel-hardening-product --fixture output/t77/with-observer \
  --out output/t77/nonzero --runs 1 --jobs 1 --nonzero
docker/msd-dev python3 output/t77/run.py batch \
  --build output-kernel-hardening-product --fixture output/t77/with-observer \
  --out output/t77/sequential --runs 5 --jobs 1
docker/msd-dev python3 output/t77/run.py batch \
  --build output-kernel-hardening-product --fixture output/t77/with-observer \
  --out output/t77/parallel --runs 5 --jobs 5 --timeout 1800
docker/msd-dev python3 output/t77/run.py batch \
  --build output-kernel-hardening-product --fixture output/t77/without-observer \
  --out output/t77/no-observer --runs 5 --jobs 5 --timeout 1800
docker/msd-dev python3 output/t77/report_test.py
docker/msd-dev python3 output/t77/report.py \
  --group sequential=output/t77/sequential --group parallel=output/t77/parallel \
  --group no-observer=output/t77/no-observer --group nonzero=output/t77/nonzero \
  --out docs/experiments/2026-12-17-t77-fresh-read-check.csv
```

## 結果と対案の確認

| 条件 | 分類失敗/試行 | 成功のhost秒: 最小/中央値/最大 | 失敗のhost秒 |
|---|---:|---|---:|
| observerあり・逐次 | 0/5 | 303.183 / 317.217 / 349.025 | なし |
| observerあり・5並行 | 1/5 | 347.326 / 347.744 / 348.517 | 73.677 |
| observerなし・5並行 | 0/5 | 368.466 / 369.942 / 372.145 | なし |
| byte 23へ1を置く負の対照 | 1/1、期待どおり | 対象外 | 29.049 |

自然発生の失敗は1/15件。負の対照は率へ入れず、失敗秒を成功の中央値にも混ぜない。
逐次・並行・observerなしの順に実行したため、random化した因果効果の推定ではない。
各5件では負荷による失敗率増加を統計的に確定できず、observerなしの0も不存在保証ではない。
host samplerは途中の逐次run-02から記録し、同時QEMU数の最大は5。
全期間のload1は最小0.911・中央値1.408・最大6.502。過去13件の負荷の代用にはしない。

`parallel/run-05/guest.log:85-90`の診断は次のとおり。

```text
T77_DIAG site=put-write-error a=-1 b=11 c=133122 errno=11 interrupted=0 uptime=65.030
T77_DIAG site=scanning-message a=-11 b=70189056 c=46 errno=11 interrupted=0 uptime=65.032
T77_DIAG site=classify a=-11 b=-1 c=0 errno=11 interrupted=0 uptime=65.033
Boot stopped. Safe to power off.
```

`put-write-error`のaはwrite戻り値、bは直後のerrno、cはF_GETFL。
`133122 & O_NONBLOCK(2048)`は非0。
putのこのwriteはpollがPOLLOUTを返した後にしか到達しない。
その後scanningとclassifyがともに-11となり、起動停止へ進んだ。
ここまでの伝播はsourceと実際の診断行の両方で確認した。
readの負の戻り値・0 byte・非ゼロbyte・poll timeout・中断flagはこの失敗では観測されていない。
46秒・約67 MiBでの再現であり、過去の216-254秒をscan全体の固定timeoutとみなす案にも合わない。

負の対照では`nonzero-byte a=23 b=1`からclassify=-39、つまりENOTEMPTYを検出した。
非ゼロdataの拒否とTTY出力失敗は区別できる。正常時やこの対照の診断に残るerrno=2は、
直前syscallの失敗を意味しない。戻り値と併せて読む。
observerありの11件では採れたp7 counterがすべて0、dm-0なし。
observerなし5件ではguestのblock counterを採っていない。

TTYではpoll後も他writerによる状態変化があり、O_NONBLOCKのwriteはEAGAINとなり得る。
使用kernelの`drivers/tty/tty_io.c::tty_write_lock()`にもnonblockingでlockを取れない場合の
EAGAIN経路がある。ただし、今回そのkernel分岐をtraceで確認したわけではない。
追加writerを外す反証試行では0/5件となり、観測器による競合という説明を支持した。
kernelのmutex競合、送信buffer不足、host側serialの一時的な詰まりの内訳までは確定していない。

## 判定と最小修正案

確認できた直接原因は製品UIの一時的なwriteエラーを致命エラーとして扱う経路。
これはraw readのtimeout・short read・I/O errorを示す結果ではない。
観測fixtureが製品UIと同じserialへ追加出力することで、製品の端末出力の堅牢性不足が
表面化したと考える。通常の製品modeはtty1で、このobserverは製品にない。
通常製品での発生率や、QEMU固有の競合かどうかは未確認。

最初に直す候補はfixtureである。毎秒値は従来どおり/runへ残し、UIと同じTTYへ流さず、
分類や保存の境界を越えた後にまとめて回収する。製品動作・write policy・progress・
fail-closedを変えずに、観測器自身の干渉を減らせる。今回この変更の製品化はしていない。

製品側の最小候補は`terminal.c::put()`でEAGAIN/EWOULDBLOCKだけを、
単調時計の期限と中断flagを確認しながら再試行すること。
既存の1秒の出力待ちを無期限に延ばさず、pollの再確認と短い待機でbusy loopを避ける。
部分writeは未送信部分だけを送る。中断、永続的な出力不良、timeoutは従来どおり失敗とする。
read失敗や非ゼロdataを無視したり、空の領域だと仮定してformatへ進めたりしない。

この案の利用者に見える変更は一時的な出力競合だけで起動が止まるのを減らすこと。
永続writeは追加せず、progressを省略して処理を続ける設計にも変えない。
出力不能と中断は停止するためfail-closedを維持する。
今後の実装時は通常・partial write・一時EAGAIN後の成功・連続EAGAINの期限切れ・
中断・EIOをhost試験し、同じQEMU条件で確認する必要がある。今回は製品修正していない。

## 失敗、証拠、未確認

新規16件はすべて分類結果を採取でき、host側error・timeoutは0。
自然発生1件と負の対照1件の分類失敗もCSVへ残した。
全件QMP quitの応答を確認し、終了0をwaitで回収した。
これはhostの正常終了で、分類失敗をboot成功と数えるものではない。
最後のprocess一覧にQEMUは残っていなかった。

集計器の8 host試験は正常・空入力・出力エラー・結果不一致・未回収・負の時間・
診断欠落・非ゼロ対照を確認した。
準備中にhostの`/sys/fs/cgroup/cpu.max`が見えず、CPU制限値は未取得と記録した。
元のraw logとdisk、今回のraw log・runner・診断source・imageは削除も上書きもしていない。
vendor、製品source、設定の変更とpushは行っていない。

証拠は`output/t77/evidence-01.tar.gz`。171 memberを読戻し、manifestのhashと照合した。

```text
SHA-256: e4ca4690aa29ce9151ea968594377fcb80f003c1f58babcb3d10110f4690cc70
```

archiveは今回のfixture・source・instrumented squashfs・全16件のserial/launcher/result、
過去13件のserial/result/inputs、集計と入力hashを含む。
元の大きなdiskとkernelは同梱せず、保存済みのものを上記hashで対応付ける。
host loadは途中からであり、全試行の負荷追跡とは扱わない。
過去3件の正確なerrno、kernel内部の競合箇所、製品修正後の効果、full boot、
実SD・FTL・電断・LCD/keyboardは未確認。QEMUの結果を実機の証明にしない。
