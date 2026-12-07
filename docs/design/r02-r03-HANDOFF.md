# R02 PR2とR03の続行記録（WIP）

## 最新checkpoint

手順1と2のsource設定・host確認まで完了。次は手順3の固定path認証helperである。
**このWIPから製品imageを配布・受入しない。** 初回password設定が未接続なので新規dataではloginできず、
旧S03も残るため、既存dataからroot shadowや認可fileを隠せる問題も未解消である。
helper、S03、初回設定、passwd、recoveryを一体で接続してから製品build/QEMUへ進む。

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
- [sudo調査](../research/component-options/sudo-auth.md): sudo 188 tokenを14機能群、libxcrypt 69 tokenを6機能群に分類。
  両方missing=0、重複0。全tokenをCSVに残し、仮名6個の除外と実引数の綴りを区別した。
- `board/cardputerzero/auth.mk`と`external.mk`: recipeの後へ追加引数を渡す。
  remote log client/serverを無効にし、sudoの全状態を/run/sudo配下へ固定。
  libxcryptはyescrypt/sha512cryptだけを残す。古いhashや旧APIは不要。
- defconfig、users.txt、busybox.fragment、overlay sudoers、post-build:
  製品root lock、muromi 1000:1000、sudo group、libc crypt、sudoers 0440を追加した。
  dev fragmentは変更せず、実際のKconfig生成でdev root login=y、空passwordを保持した。
- `.github/scripts/check-pins.py`: sudoとlibxcryptのrecipeを固定gitlinkから読み、週次のGitHub releases比較へ追加。
  sudoのstable p番号も比較する。正負のhost試験を追加した。

libraryは製品へまだlinkしていない。S02/S03、初回設定、passwd、recoveryは未変更。
したがって、このWIPを製品向けの修正完了として使わない。

## host試験と環境

固定`msd-dev:local`、container UID 0、`--cap-drop ALL`で実行する。
`output-r02-r03/unlock-host-02.log`に既存`tests/msd-data-unlock/run.sh`全体の結果を保存した。
新規試験はlibcrypt 4.4.38-1でyescryptの生成と正負検証を行う。target libxcryptは4.5.2で未確認。
最初の`auth-state-host-01.log`は、誤ownerのfixtureを`chown`する権限がなく15件中1件errorだった。
本番のowner判定は変えず、test専用fstat fault injectionへ置き換えた。
追加capabilityや環境設定の変更はしていない。両logを削除しない。

最新の`host-options-policy-03.log`はoption/collector 9件、hash状態15件、account policy 4件と既存unlock suiteが成功。
`release-host-03.log`は49件成功。rootの空・旧hash拒否とdev root維持を追加した。
`auth-effective-options.txt`は製品.configから得たprintvarsで、追加引数の末尾反映を確認した。
`config-product/`と`config-development/`はKconfig確認用で、target imageやtoolchainのbuildはしていない。
最初の`pins-auth-03.log`は、新監視対象の応答が既存のmockにないため失敗した。
mockへ両recipe/releaseを追加した`pins-auth-04.log`を残し、失敗logも保持する。

## 次の作業

1. 完了: sudo/libxcryptのbuild option分類と実行時設定群の採否。実効binaryの確認は手順9へ残す。
2. 完了: RO rootfsに入れるアカウント・sudoers・libc cryptの入力設定。
   users tableの実生成と開発Kconfigを確認済み。S03のRO保護は手順4へ残す。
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
