# task 77: 端末出力の期限付き再試行

状態は実装・QEMU受入れ完了・実機未確認。日付は2026-12-17。
[原因調査](2026-12-17-t77-fresh-read-check.md)に続く製品修正の記録。
[CSV](2026-12-17-t77-terminal-retry.csv)に全10件、
[JSON](2026-12-17-t77-terminal-retry.json)に入力照合・終了状態・集計を保存した。

## 計画と採否の基準

基準は原因調査の`9f07d0f6533485c1a5615df7e84251befee9a20c`へ
R54 branchをmergeした`e740074b0eb52fa2717c5ed168874a5a403dfff2`。
競合した索引2件は双方の記録を保持した。vendorの変更はしない。

製品の`terminal.c::put()`は1回の呼出し全体に単調時計の1秒期限を設ける。
従来のpollの待機時間1000 msに合わせ、一時EAGAINで無期限に延長しない。
部分writeとEINTRも期限を更新しない。EAGAIN/EWOULDBLOCK後だけ10 ms待ち、
再度pollする。中断flag、出力エラー、期限切れは失敗のまま。
共通putを使うmessage・recovery表示・progressのcontrol送信に同じ扱いを適用する。
入力側、scan、画面文言、他のtimeout、永続write先は変更しない。

従来は部分writeごとにpollの1秒が復活したが、変更後は1回のput全体の期限となる。
ゆっくり送信し続ける端末でも、次の再試行や部分送信の前に期限を確認する。
これは無期限待ちを防ぐための動作変更で、失敗後にformatへ進む変更ではない。

hostの単体試験で、一時EAGAIN後の成功、部分writeの連結、連続EAGAINの
1秒期限、中断、EINTR、EIO、0 byte、空入力、poll error/timeoutを確認する。
fresh QEMUは次の2群を各5並行で行う。失敗も除外せず記録する。

- 旧条件：毎秒の観測値をUIのTTYにも出し、scanの最初のprogress writeへ
  EAGAINを1回注入する診断用の写し。retry成功と正常bootを確認する。
- 新fixture：毎秒値を/runにだけ保存する。製品のputを改変せず、
  初回設定・login・45秒idle・診断sync・35秒idleを完了してから回収する。

採用基準は各群5/5のboot完了、旧条件5/5の注入とretry成功、
scan中p7=0、設定保存progress後とlogin/idleのp7・dm-0増分0。
pollの期限を模擬時計で検証し、実機の遅延上限の証明にはしない。
既存のcounter正対照と非ゼロbyte拒否は原因調査・R54の記録を参照する。

## 条件

QEMU・kernel・toolchain・元imageは原因調査と同じwarm出力
`output-kernel-hardening-product`。全体再build、reconfigure、ccache変更はしない。
各fresh diskへ、現sourceからcross compileしたmsd-data-boot・msd-data-unlock・
msd-authを含むsquashfsを両slotへ配置する。authには既存の時刻診断を加える。
元image全体を最新sourceからbuildした試験とは扱わない。
旧条件のwrite注入はboot binaryの写しだけで、製品sourceには入れない。
raw log・入力とbinaryのhash・終了状態を各runへ保存する。

## 実行と結果

各群でn=01..05の5 processを同時に起動した。旧条件を全件回収してから新条件を開始した。
host loadを固定した速度比較やrandom化した比較ではない。

```sh
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- \
  python3 -u tests/home-write-audit/first_qemu.py \
  --build output-kernel-hardening-product --out output/t77-fixed/tty-01 \
  --tty-observer --inject-write-eagain --auth-pause 45
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- \
  python3 -u tests/home-write-audit/first_qemu.py \
  --build output-kernel-hardening-product --out output/t77-fixed/ram-01 \
  --auth-pause 45
docker/msd-dev python3 tests/home-write-audit/t77_report.py \
  --out docs/experiments/2026-12-17-t77-terminal-retry.csv \
  output/t77-fixed/tty-0? output/t77-fixed/ram-0?
```

| 条件 | boot・検査完了 | 注入後のretry成功 | QEMU起動から検査終了までhost秒: 最小/中央値/最大 | password保存progress秒: 最小/中央値/最大 |
|---|---:|---:|---|---|
| 旧TTY observer・EAGAINを1回注入 | 5/5 | 5/5 | 570 / 571 / 578 | 1.263 / 1.492 / 1.575 |
| 新RAM observer・注入なし | 5/5 | 対象外 | 571 / 574 / 575 | 1.210 / 1.466 / 1.753 |

host秒にはscan、初回設定、45秒のauth後待機、loginと45秒idle、診断同期と35秒idleを含む。
起動時刻そのものやretry単独の増加時間を示す値ではない。
login後のHISTFILEは既存fixtureどおり/runへ置く。R53の永続履歴の扱いは変えていない。

| 計測区間 | 旧条件5件のp7 / dm-0増分 | 新条件5件のp7 / dm-0増分 |
|---|---|---|
| read-only scan中 | 全件p7=0、dm-0なし | 終端との対応は未計測 |
| auth前の境界間 | 全件0 / 0 | 全件0 / 0 |
| 保存progress後の最初のtickから検査終了 | 全件0 / 0 | 全件0 / 0 |
| init終了からlogin確認 | 全件0 / 0 | 全件0 / 0 |
| login後45秒idle | 全件0 / 0 | 全件0 / 0 |
| 診断syncとその後35秒idle | 全件0 / 0 | 全件0 / 0 |

sectorは512 bytes。全10件で保存後のBtrfs commits増分も0。
観測は1秒周期であり、progress終了直後から最初のtickまでの1秒前後は直接切り分けない。
新条件はtickを事後回収するため、serial上のscan完了行との時系列対応を採っていない。
CSVの新条件のscan_zeroは未計測を表す空欄とし、0や成功へ置き換えない。
read-only区間のcounter確認には旧条件5件を使い、変更していないread checkの動作と分ける。

旧条件の`tty-01/guest.log`には次が残った。

```text
T77_INJECT write=-1 errno=11
T77_RETRY_SUCCESS
T59F_AUTH event=saving-start uptime=415.706 result=0 pid=527
T59F_AUTH event=progress-ended uptime=417.226 result=0 pid=527
T59F_POINT phase=auth-flow-ended uptime=420.55 p7=79112 dm0=12448 generation=10 commits=2
T59F_POINT phase=login-idle-ended uptime=528.65 p7=79112 dm0=12448 generation=10 commits=2
T59F_POINT phase=synced-idle-ended uptime=564.42 p7=79112 dm0=12448 generation=10 commits=2
```

注入はscanningのwriteを-1/EAGAINへ置き換え、次の正のwrite後だけ成功markerを出す。
判定やformatを飛ばさない。全5件で各markerが1回ずつ現れ、全initとlogin後の検査も完了した。
新条件5件には両markerがない。これは注入しない対照で、自然発生EAGAINの回数は測っていない。

## host試験と変更範囲

```text
ok - terminal write: transient retry, partial output, deadline, interruption, EINTR, EIO, empty
Ran 15 tests in 0.238s
OK
Ran 17 tests in 1.659s
OK (skipped=1)
Ran 4 tests in 0.245s
OK
All msd-data-unlock tests passed.

Ran 18 tests in 0.421s
OK
T77_RETRY_CONTROL=PASS before_fix=-11 attempts=1
T77_SHELLCHECK=PASS
```

`tests/msd-data-unlock/run.sh`へ加えた単体試験は実際のputを呼ぶ。
連続EAGAINでは模擬時計の1000 msでETIMEDOUT、writeは100回で、
各回の間に10 msの待機を通る。中断は待機後とpoll成功後の両方でEINTRになる。
旧sourceの写しでは同じ一時EAGAINを1回で-11として返す負の対照も確認した。
native setuid loaderの1件は従来どおり専用flagなしでskipした。
`tests/home-write-audit/run.py`はRAM出力、事後回収、旧条件の明示指定、
集計の空入力・非0 counter・未回収・marker不一致を検査する。

製品差分は[terminal.c](../../package/msd-data-unlock/terminal.c)の共通putだけ。
message、recovery表示、tickerのprogress、checkpointのcontrol送信はこの関数を通る。
同fileの他のwrite直接呼出しはなく、read/pollの入力側の待ち時間は変更していない。
EIOなど他のwrite失敗、出力不能、期限切れは負の戻り値を保つ。
初回scanではboot.cからboot-main.cへ失敗が戻り、S02が停止する既存経路を変えていない。
永続write、保存の同期窓、progressの内容、fail-closedは維持する。

## binary、保存した証拠、限界

実行環境はLinux 7.0.0-48-generic、QEMU 11.1.3、
Bootlin 2026.08-1 / GCC 15.3.0、squashfs-tools 4.7.5。
kernelは原因調査と同じ6.18.64-v8のImage。
launcherの実際の出力からQEMUとImageのhashを照合した。

```text
run-qemu: sha256 d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36  QEMU
run-qemu: sha256 be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19  Image
旧条件msd-data-boot: 6549008831104bb88c386866e9105ff67bbddcb7b7105849a988535f6d9b8fd5
新条件msd-data-boot: c02fbb6f62d49f529ae0404264226f291d90a1829d78fbf1c4c56910ae98a0c9
両条件msd-data-unlock: b2b23a93f77c2c030aa8895859b4630f854636b92fa591aa707a197b7ae0056e
両条件msd-auth: b5fb5c03a39eacff1bc3c578def6089e976525a27f48f3c739ac13fc66e549a1
```

全10件の入力source・生成source・binary・imageのhashを再照合した。
全件のQMP quit、終了0、waitによる回収を確認し、signalでの強制終了は0件。
最後のprocess一覧にもQEMUは残っていない。
旧条件の結果待ちtoolは280秒で応答scriptが終了したが、QEMUにはsignalを送っておらず、
5件とも自然に検査を完了して正常回収された。試行の中断としては数えない。
unsquashfsの版表示は文字列を出した後に終了1となった。版は採取できており、
QEMUの失敗数へは含めない。kernelの8250・ASB・mmc警告もrawに保持した。

証拠は`output/t77-fixed/evidence-01.tar.gz`へ保存した。
元diskは削除せず、archiveには全10件のraw log、process結果、入力hash、
生成source、測定binaryとsquashfs、runner、集計とhost試験を含めた。
元の大きなdiskとkernelはhashで対応付け、重ねて同梱しない。
350 memberを読戻し、manifestのhashと照合した。

```text
SHA-256: 872a9634ee00c52b63216df92c45c8c10e978625a1ea9a6cf30ab7d88f866441
```

実LCD/keyboardの見え方、実SD・FTL・電断、実機での1秒期限の妥当性は未確認。
QEMUでの正常bootや0 sectorsを実機の保証にはしない。
過去3件のerrnoが不明という原因調査の制限も変わらない。
