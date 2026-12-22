# R54: 認証保存のprogress内同期

[実験記録へ戻る](README.md)

## 目的と事前基準

[原因調査](2026-12-17-t59-first-setup-commit.md)で再現した、初回account保存後の336 sectorsをprogress内へ収める。
基準commitは`1f5c900bcdd8c89c2ae80c4cfbc5759829bd2ae3`。作業開始時のorigin/mainは統合済みだった。
製品の`auth-main.c`で、HOME作成を試みる直前から変更の可能性を追い、成功・部分失敗ともprogress終了前にsyncfsを待つ。
読取りのcompose・設定済みinitialize・password照合失敗には同期を追加しない。

fresh QEMUは同一条件を3回以上実行する。利用者指定の最小回数による機能回帰で、性能上限や実SDの保証には用いない。
合格基準は全成功試行でprogress終了後のp7・dm-0増分0、login後45秒idleの増分0。
自然commit後の診断syncfsと35秒idleも追加増分0であることを確認する。
保存progressの開始から終了までを計り、同じfixtureでsyncfs呼出しだけを無効化した負の対照と比較する。
負の対照では336 sectorsの遅延増分が再現することを期待する。
同期は読み取り専用fdに対するsyncfs(2)。EINTRは再試行し、それ以外の失敗は既存の非0結果を維持する。

## 条件と再現

元のSD image・kernel・QEMU・OCIとwarm build出力は原因調査と同じものを再利用する。
QEMUは11.1.3、cross compilerはBootlin 2026.08-1のGCC 15.3.0。
OCI IDは`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
製品sourceの写しへRAMの時刻診断だけを加えたmsd-authをcross compileし、fresh imageのSquashFSへ置く。
同期を含む修正後の制御経路はそのままで、負の対照だけ`--skip-auth-sync`で呼出しを0へ置き換える。
入力hashと診断sourceをrunごとのoutputへ保存し、元の証拠は上書きしない。
各runは前後45秒のpauseとlogin遅延70秒で、後続service・loginからaccount commitを分離する。

```sh
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- python3 tests/home-write-audit/first_qemu.py --build output-kernel-hardening-product --out output/r54-auth-01 --pre-auth-pause 45 --auth-pause 45 --login-delay 70
```

固定条件のA/Aを01-03、負の対照を04とする。各試行の起動前に同じ元imageからコピーする。
01/04の終了を待つ間に、同じ固定条件の05を追加する。完了した02/03を含む全試行を保持し、成功3件以上を判定に使う。
同じ理由で負の対照06も追加する。4並行で始めた01-04と、02/03完了後に始めた05/06はhost負荷が同一ではない。
progressの絶対時間と観測上の差を示し、差の全てをsyncfs単独のCPU時間とは解釈しない。
計測器は原因調査と同じ毎秒観測で、実際の間隔と時刻はguest uptimeに従う。
カウンタは原子的な同時読取りではないので、終了後の安定した値とper-second観測を併用する。

## 製品経路とhost試験

`home()`と`msd_auth_store()`の製品callerはauth-main.cの保存経路だけである。
初回initialize・passwdによるpassword変更・recovery marker後のresetは同じ経路を通る。
hash削除はauth-state.cの失敗時の一時file cleanupだけで、公開されたhashを削除する別の製品APIはない。
`publish()`とrecovery markerのunlinkは/runであり、永続変更ではない。

password作成成功後、homeを試みる直前に`modified`を立てる。
途中でhome・store・publish・markerの処理が失敗しても、この印を失わずsyncfsを待ってからprogressを終了する。
home側の既存directoryへのfchmod・fchownも変更として扱う。
同じ/data fdを維持し、fdを再取得したり、失敗後に汎用syncを呼んだりしない。
同期のEINTRは再試行する。中断のflagは消さず、progress終了時の既存処理で失敗を返す。
同期失敗は直前が成功なら-errnoへ変え、既に失敗ならその結果を保持する。
認証要件・root lock・sudo再認証・setuid/capability・表示文言は変更しない。

```sh
docker/msd-dev tests/msd-data-unlock/run.sh
docker/msd-dev python3 tests/home-write-audit/run.py
```

hostの実行は次の結果だった。

```text
Ran 15 tests in 0.243s
OK
Ran 17 tests in 1.605s
OK (skipped=1)
Ran 4 tests in 0.244s
OK
All msd-data-unlock tests passed.
```

17件のruntime試験ではstore→directory fsync→syncfs→progress終了の順序、同期EIOの非0終了と成功表示の抑止、
EINTRの再試行、同期時の中断flag、store失敗時のunlink cleanup、homeの途中失敗後の同期を確かめた。
password変更・recovery resetもsyncfsを通り、compose・設定済みinitialize・password照合失敗は通らない。
native setuid loader試験1件は専用環境flagを付けていないためskip。setuidの実環境の再検証とは扱わない。
別のfixture集計試験では正常・同期無効対照・空・欠落device・逆転したprogress時刻を検査する。

## QEMU結果

修正ありの02/03/05は成功し、全てp7・dm-0の遅延増分0だった。同期無効の06では各336 sectorsが再発した。
下表の増分は512 bytes単位で、p7/dm-0は同じ値だった。account前の45秒、login操作、login後45秒、
診断同期、同期後35秒の増分は成功4件とも全て0だった。
login時のsudo再認証もfixtureで確認し、履歴は既存fixtureどおりRAMのHISTFILEへ置いた。R53の判断は変更しない。

| 試行 | 条件 | host秒 / status | Saving→progress終了 秒 | store完了→終了直前 秒 | progress後 sectors | commits |
|---|---|---|---|---|---|---|
| 01 | 修正あり | 1800 / 124 | 到達せず | 到達せず | 未測定 | dm-0なし |
| 02 | 修正あり | 662 / 0 | 1.373 | 0.177 | 0 | 2→2 |
| 03 | 修正あり | 662 / 0 | 1.291 | 0.167 | 0 | 2→2 |
| 04 | 同期無効 | 1800 / 124 | 到達せず | 到達せず | 未測定 | dm-0なし |
| 05 | 修正あり | 678 / 0 | 1.722 | 0.328 | 0 | 2→2 |
| 06 | 同期無効 | 677 / 0 | 1.490 | 0.041 | 336 | 1→2 |

**progress全体の中央値は修正あり1.373秒、対照1.490秒で、観測差は-0.117秒だった。**
この4標本では全体の時間増加を検出しなかった。store完了後の区間は中央値0.177秒対0.041秒で、+0.136秒だった。
この区間にもpublishと診断出力が入り、syncfsだけを測った値ではない。負荷と順序が同一の反復性能試験ではないため、
全体の負の差を高速化と解釈したり、追加待機時間の上限としたりしない。

06のprogress終了はuptime 453.258秒、最初のpost-progress標本は454.17秒だった。
account復帰時はp7=78776・dm-0=12112・generation=10・commits=1で、
init終了時は79112・12448・10・2へ進んだ。loginより前の遅延commitが再現した。
修正3件ではaccount復帰時に既に79112・12448・10・2となり、最後まで不変だった。
最初のpost-progress標本は終了の0.421-0.838秒後である。
UARTの標本間のblock requestを直接traceしてはいない。同期を待つ実装・hostの順序試験と、
従来30秒付近に出たcommitの再発有無を合わせた受入れである。

### 失敗と終了処理

01は空領域の読取り検査の375455744/536870912 bytes・216秒の表示後、
04は443940864/536870912 bytes・254秒の表示後に`Boot stopped. Safe to power off.`となった。
p7=0・dm-0なしで、account処理にも今回のsyncfsにも未到達だった。
1800秒の受信timeoutでstatus 124になり、supervisorがSIGTERMで終了してreapした。
QMPによる正常終了とは数えない。停止のerrnoと並行負荷との因果は未確認である。
原因調査時の[format前に停止した試行05](2026-12-17-t59-first-setup-commit.md)と同一原因かも未確認。
rawと入力を残し、02/03/05の成功3件と06の対照を受入れに用いた。失敗2件を成功数へ足していない。
成功4件はQMP終了・returncode 0・reaped=trueを確認した。

集計コマンドは次のとおり。出力先が既にある場合は上書きせず止まる。

```sh
docker/msd-dev python3 tests/home-write-audit/r54_report.py \
  --out docs/experiments/2026-12-17-r54-auth-syncfs.csv \
  --control output/r54-auth-06 \
  --failed output/r54-auth-01 --failed output/r54-auth-04 \
  output/r54-auth-02 output/r54-auth-03 output/r54-auth-05
```

```text
Ran 15 tests in 0.403s
OK
R54_VERIFY=PASS fixed=3 control=1 rejected=2 hashes=matched post_progress=0 login_idle=0
R54_PROGRESS median=1.373 control=1.490 increase=-0.117
```

hostの集計試験は全15件成功。全6試行を[CSV](2026-12-17-r54-auth-syncfs.csv)と
[入力・raw hashのJSON](2026-12-17-r54-auth-syncfs.json)に残した。
初回の集計CLIで--outに拡張子を付け忘れたため、生成したCSVの内容を変えず.csvへ移動した。rawや集計値は再生成していない。

全6試行のper-second観測4624行は`output/r54-auth-samples.csv`とJSONにもまとめた。
raw・入力・診断source・実行file・集計器・host試験log・全memberのmanifestを
`output/r54-auth-evidence-01.tar.gz`に保存し、187 memberを読戻して照合した。

```text
R54_ARCHIVE=PASS members=187 readback=matched
SHA-256: 7b6db5fc4461587f59cd3da747dae417591dc6e46e18ccafdb0ffdbe1d31e08a
```

## 判定と制限

R54は**実装済み・実機未確認**とする。製品コードの共通保存経路に同期を追加し、fixtureだけの回避策にはしていない。
初回設定のfresh QEMU 3成功で、従来のprogress後の遅延writeがなく、負の対照では再発した。
password変更とrecovery resetの同期・失敗処理はhost試験で確認した。両操作のQEMU、製品image全体の再build、
実SD・FTL・電断・実LCD/keyboard・長期idleは未確認である。QEMUの0を実SDの無書込み保証とはしない。
後日のQEMU測定は[パスワード変更と回復リセットの記録](2026-12-22-r54-post-progress-writes.md)に分ける。
同期失敗時のhashのrollbackは追加せず、既存のエラー終了を維持した。
利用者に見せる文言や画面配置を変えていないため、GUIによる見え方の再検査は行っていない。
