# 秘密入力のecho制御

[securityの入口](README.md) / [権限の境界](privileges.md) / [製品認証](../../design/r02-login.md)

BusyBox 1.38.0の`bb_ask_noecho`は、promptを表示してからechoを切っていた。
通常loginでprompt観測後に1回だけ送ったpasswordがechoされたため、
[Buildroot patch](../../../board/cardputerzero/patches/busybox/0001-askpass-disable-echo-before-prompt.patch)
で設定順を変える。DNSの受入れは別branchで中断したままとする。

## BusyBoxの修正と限界

先に`tcgetattr`・`tcflush(TCIFLUSH)`・`tcsetattr(TCSANOW)`を成功させ、
事前入力を捨て、echoを切ってからpromptを出す。復元も送信完了を待たずに行う。
TCSAFLUSHではserialの出力停止中に送信待ちでsignal処理へ戻れないため使わない。
設定失敗時はpromptもreadも行わず、復元失敗時もpasswordを返さない。
SIGINT・SIGALRM・SIGHUP・SIGQUIT・SIGTERM・SIGPIPE・SIGTSTPを扱い、
TTYを復元してから元のhandler・signal maskへ戻す。
SIGINTと関数自身のtimeoutは失敗として返し、それ以外は元のhandlerへ再送する。
`ppoll`で待機中だけ元のmaskを使い、signalの確認とreadの間で通知を失わないようにする。
入力fdを一時的にO_NONBLOCKとし、POLLINの直後にISIGが入力を捨ててもreadで待ち続けない。
EAGAINではppollへ戻る。stdoutも一時的に非blockingとし、promptを出せなければ入力しない。
失敗・中断では改行を出さず、正常終了の改行も待たずに試みるだけとする。
TTYと入出力fdのflagを復元してからhandlerとmaskを戻し、必要なsignalを再送する。
そのため、IXONで出力が止まっていても終了時の改行はtimeoutやsignalを妨げない。
SIGKILL・SIGSTOP、致命的な実行時故障、復元syscall自体の失敗での復元は保証できない。

## ほかの入力経路

次の表はpromptとecho解除の順序の監査である。他のhelperについては、
今回のserial送信停止中のTCSAFLUSH待ちを再試験していない。

| 入力経路 | 現行の順序・到達性 | 今回の扱い |
|---|---|---|
| BusyBox login・su・passwd等 | 非PAMのlogin・suは`correct_password.c`から、BusyBox passwdは直接`bb_ask_noecho`へ到達する | 共通関数を修正。製品の`passwd`入口は下記のmsd helper |
| 初回password・変更・recovery後reset | `auth-main.c`で`msd_terminal_open`が成功してからpasswordのpromptを出す | 同じ競合は見つからない。termios失敗は入力前に終了 |
| PINとrecovery key | `main.c`で同じterminalを開いてからUIへ進む。`terminal.c`はraw化とTCSAFLUSHを先に行う | 同じ競合は見つからない。通常解錠はlibcryptsetupへ値を渡す |
| sudo 1.9.17p2 | `src/tgetpass.c`はnoecho設定後にpromptを出す | prompt前にechoを解除する順は正しい。ただし設定失敗の一部では入力を続けるため未修正として残す |
| cryptsetup 2.8.9 CLI | `src/utils_password.c:interactive_pass`はpromptの後でtcsetattrし、戻り値を検査しない | 同じ競合がある。製品の自動解錠はこのCLIを呼ばないが、管理者の対話実行は対象になる。未修正として残す |

msdの根拠は[`terminal.c`](../../../package/msd-data-unlock/terminal.c)、
[`auth-main.c`](../../../package/msd-data-unlock/auth-main.c)、
[`main.c`](../../../package/msd-data-unlock/main.c)と
[`crypt-backend.c`](../../../package/msd-data-unlock/crypt-backend.c)。
sudo・cryptsetupは製品buildの固定版sourceを読んだ静的監査であり、故障注入は未実施。
sudoのtermios設定とsignal handler設置の間にも中断の窓が残る。
このPRではBusyBoxだけを修正し、上流への報告は行わない。
試験方法と残る条件は[実験記録](../../experiments/2026-12-13-busybox-noecho.md)に分ける。

## 固定版のsource照合

固定版はBuildrootの`vendor/buildroot/package/sudo/sudo.mk`と
`vendor/buildroot/package/cryptsetup/cryptsetup.mk`で確認した。
読んだ製品buildのsourceを次のSHA-256で識別する。

| source | SHA-256 |
|---|---|
| sudo 1.9.17p2 `src/tgetpass.c` | `5e3990047dfeabf7bdfd526628f26b11ed1130fa1097d0d8328779492a27ce05` |
| sudo 1.9.17p2 `lib/util/term.c` | `3f0969da81b3df31f59c25db8cacdbe2720223e53ff2a6a44a532749310ffbc4` |
| cryptsetup 2.8.9 `src/utils_password.c` | `9021f483771722c4509511fa6357339aa387e8b954acebfb54c52014038b8828` |

sudoは`sudo_term_noecho`が失敗しerrnoがEINTRでない場合もpromptと`getln`へ進む。
cryptsetupは`tools_get_key`でTTY入力が選ばれた場合に`crypt_get_key_tty`から
`interactive_pass`へ進む。これらの分岐を実機で故障させた結果ではない。
