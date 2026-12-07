# 認証の書込み台帳（R02 PR2）

[書込み台帳へ戻る](write-policy.md)。認証状態を保存する時機・順序・確認範囲を記録する。

`S04msd-auth`はS03後・getty前に、hashが欠損・不正又は当該bootでrecoveryを使った場合だけ、
consoleで新しいpasswordを2回求める。起動後の`passwd`も同じwriterを使い、
一般利用者には現在のpasswordを要求する。

| 操作 | 書込み先・時機 | progress・確認状態 |
|---|---|---|
| 初回・recovery後のpassword設定 | 利用者の2回入力後だけ。homeを1000:1000/0700で作成・同期した後、`/data/etc/msd-auth/muromi.hash`を一時file、file fsync、rename、directory fsyncで保存して再読取りする | hash生成から保存まで経過秒と中断不可、成功失敗を英語表示。初回設定・中断後の再設定・recovery-key unlock後の強制resetと次bootの新password loginを製品QEMUで確認 |
| 起動後のpassword変更 | real UID 1000が引数なしのpasswdを実行し、現在のpassword検証後に2回入力して同じwriterへ渡す。root実行と、muromiを含むtarget指定は拒否する | 検証・生成・保存中の経過秒と中断不可、成功失敗を英日併記。製品QEMUで変更後の再起動・旧password拒否・新password loginとsudoを確認 |
| 通常起動 | 有効hashがありrecovery未使用なら読取りだけ。永続home・hashを書き直さない | hostでdataのmtime/ctime不変を確認。block書込み量は未測定 |
| lock・合成shadow・recovery marker | `/run/msd-auth`だけ。合成shadowは元のRO shadowのmuromi欄だけを差し替える | RAM内の操作であり永続writeではない。QEMUのmountinfoでpolicyのRO mountを確認 |

初回・変更は利用者の操作を契機とする書込みであり、自動的な定期保存はない。
不正hash fileは適用せず、初回設定の入力後にatomic replaceする。
unsafeな親directoryは自動修復せず保存を拒否し、S04は安全停止する。

実装は[認証helper](../../package/msd-data-unlock/auth-main.c)と[atomic writer](../../package/msd-data-unlock/auth-state.c)。
passwdは処理の初めに環境を消去してlocaleをCへ固定し、検証した/dev/nullでfd 0〜2を置換する。
余分なfdも閉じる。秘密の入出力は改めて開くcontrolling ttyだけを使う。
stateはroot所有のdirectoryをFDで保持し、openat・O_NOFOLLOW・fstatで辿る。
実setuid時のloaderとreal UIDの検査は[認証実験](../experiments/2026-12-07-r02-r03-auth.md)に記録する。
[host試験](../../tests/msd-data-unlock/auth-runtime.py)ではmountとhome chownを専用wrapperで置換する。
hostの隔離containerでは実SUIDを確認した。製品SquashFSのpasswdはroot:root 4755である。
QEMUでyescrypt、A/Bのfresh・restart、sudo再認証とRO mount、初回設定中断後の再設定を確認した。
targetの起動後passwd変更・recovery強制resetと、それぞれの次bootの旧password拒否を
[追加QEMU試験](../experiments/2026-12-08-auth-password-recovery.md)で確認した。
home所有者のtarget stat、実機は未確認である。
製品の実機受入済みではない。証拠と未確認の範囲は上記の認証実験と[残件R02/R03](../research/pending-work.csv)に残す。
