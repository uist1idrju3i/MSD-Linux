# R02 PR2とR03の続行記録（WIP）

## 基準と方針

branchは`devin/1796675217-r02-r03-auth`。
開始時のmainは`e120b6b05f0887ce6da42558d4e4f84d4f466794`。
利用者の追加指示により、build前にmain `483cc330a01d221ec3dd8fede3cc537d9dbe609e`をfast-forwardで取り込んだ。
PR #352と#353を含み、Buildroot submoduleは`fdd5941e9753447802dc5fdcd67da3fc31f86659`へ更新済み。
rebase・force-pushはしていない。製品buildとQEMUはまだ始めていない。

利用者承認済みのroot lock、muromi UID/GID 1000、home、sudo再認証、
全管理操作許可、NOPASSWD禁止、recoveryによるpassword再設定、開発root loginを変更しない。
元の依頼全文は会話にあり、[R02設計](r02-login.md)と[権限調査](../research/security/privileges.md)も参照する。

## 保存した実装

- `package/msd-data-unlock/auth-state.[ch]`: hash load、atomic store、RO shadowのmuromi欄だけの合成。
- `tests/msd-data-unlock/auth-state.py`、`auth-faults.c`: host 15試験。既存`run.sh`から実行する。
- [sudo調査](../research/component-options/sudo-auth.md): source hash確認、configure helpと188 tokenの未評価一覧。

libraryは製品へまだlinkしていない。defconfig、S02/S03、post-build、login、passwd、recoveryは未変更。
したがって、このWIPを製品向けの修正完了として使わない。

## host試験と環境

固定`msd-dev:local`、container UID 0、`--cap-drop ALL`で実行する。
`output-r02-r03/unlock-host-02.log`に既存`tests/msd-data-unlock/run.sh`全体の結果を保存した。
新規試験はlibcrypt 4.4.38-1でyescryptの生成と正負検証を行う。target libxcryptは4.5.2で未確認。
最初の`auth-state-host-01.log`は、誤ownerのfixtureを`chown`する権限がなく15件中1件errorだった。
本番のowner判定は変えず、test専用fstat fault injectionへ置き換えた。
追加capabilityや環境設定の変更はしていない。両logを削除しない。

## 次の作業

1. sudo/libxcryptの全build・実行時optionを一次資料から分類し、一覧の未評価を解消する。
   recipeが渡す引数と追加の渡し方、timestamp・syslog・logsrvd等の既定pathも確かめる。
2. root `*`、muromi users table、sudo、libc crypt、RO sudoersを構成する。
   dev fragmentは`board/cardputerzero/tools/configure-dev.py`から参照先を探す。
3. libraryを使う固定pathのhelperを実装する。標準入力・argv・環境からhashやpasswordを受け取らない。
   composeの出力FDはRAMの未公開一時fileとし、成功後だけshadowへ公開する。
4. S03のlowerdirから`/data/etc`を除き、RO由来のetcとtmpfs upperだけにする。
   allowlistは`/data/etc/msd-auth/muromi.hash`一つ。未知・不正なfileは適用せずconsole警告を出す。
   初回helperは不正な既存hashもuser操作後にatomic replaceできるが、unsafeな親directoryの扱いは未接続である。
5. S03後・getty前のpassword 2回入力、home 1000:1000/0700、fsync後readyを接続する。
   password入力を隠し、core/debug・buffer消去を既存terminal helperと同じ水準にする。
6. recovery利用は`unlock.c`の`MSD_AUTH_RECOVERY`成功からcoordinatorへ伝える。
   helperはcoordinatorの子processなので、親のstructだけを変更しても伝わらない。
   既存の制御socket/pipeのprotocolを確認し、RAM markerで初回helperのresetを強制する。
7. 永続passwd、root password変更拒否、通常muromiとsudo再認証、開発rootを接続する。
8. category aの製品QEMUをuserへ切り替え、legacy-rootを製品CIから除く。
   GPIO6のraw block診断を製品受入から分ける。任意root shellの試験APIを製品向けに増やさない。
9. build/QEMU前にexperiment-recordの計画を追加する。Buildroot 2026.11で製品build、
   A/Bのfresh/restart、初回password保存中のSIGKILL・再起動、root/sudo拒否を実測する。
10. R02 PR2節、privileges、pending-work R02/R03、write-policy、product-decisions、
    実験索引を更新する。yomiyasu・関連host試験・全repo検査後、このHANDOFFを削除する。
    日本語の非WIP commit・通常push。PRは作らない。

## 注意点

- root passwordを含む旧`/data/etc/shadow`は絶対に適用しない。
- shell initは非zero exitだけでは後続を止めない。失敗停止はS02の待機方式に合わせる。
- homeを先に永続化し、hashのatomic保存・再読取りの成功後だけbootを進める。
- 既存directoryのowner/mode検査、hardlink・FIFO・symlink、fsync失敗を維持する。
- hash profileは現在`$y$j9T$`、salt 22文字、digest 43文字だけ。
  targetで確認するまではyescryptの製品受入やSHA-512 fallbackを決めたことにしない。
- `output-r02-r03/`はsource・logの永続作業場所であり、旧出力と混ぜない。
  以前のBuildroot出力を勝手に上書きせず、再利用するならstampとtoolchain差を記録する。
