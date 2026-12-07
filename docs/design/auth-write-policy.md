# 認証の書込み台帳（R02 PR2・実装中）

[書込み台帳へ戻る](write-policy.md)。認証状態を保存する時機・順序・確認範囲を記録する。

`S04msd-auth`はS03後・getty前に、hashが欠損・不正又は当該bootでrecoveryを使った場合だけ、
consoleで新しいpasswordを2回求める。起動後の`passwd`も同じwriterを使い、
一般利用者には現在のpasswordを要求する。

| 操作 | 書込み先・時機 | progress・確認状態 |
|---|---|---|
| 初回・recovery後のpassword設定 | 利用者の2回入力後だけ。homeを1000:1000/0700で作成・同期した後、`/data/etc/msd-auth/muromi.hash`を一時file、file fsync、rename、directory fsyncで保存して再読取りする | hash生成から保存まで経過秒と中断不可、成功失敗を英語表示。host試験のみ |
| 起動後のpassword変更 | 現在のpassword検証後に2回入力し、同じwriterへ渡す。sudo後のmuromi指定も許す。rootのpassword変更は拒否する | 検証・生成・保存中の経過秒と中断不可、成功失敗を英日併記。host試験のみ |
| 通常起動 | 有効hashがありrecovery未使用なら読取りだけ。永続home・hashを書き直さない | hostでdataのmtime/ctime不変を確認。block書込み量は未測定 |
| lock・合成shadow・recovery marker | `/run/msd-auth`だけ。合成shadowは元のRO shadowのmuromi欄だけを差し替える | RAM内の操作であり永続writeではない。実mountは未確認 |

初回・変更は利用者の操作を契機とする書込みであり、自動的な定期保存はない。
不正hash fileは適用せず、初回設定の入力後にatomic replaceする。
unsafeな親directoryは自動修復せず保存を拒否し、S04は安全停止する。

実装は[認証helper](../../package/msd-data-unlock/auth-main.c)と[atomic writer](../../package/msd-data-unlock/auth-state.c)。
[host試験](../../tests/msd-data-unlock/auth-runtime.py)ではmountとhome chownを専用wrapperで置換する。
実際のSUID・home所有者・mount、target BusyBoxのyescrypt、QEMU・実機は未確認である。
製品受入済みではない。継続作業は[HANDOFF](r02-r03-HANDOFF.md)に残す。
