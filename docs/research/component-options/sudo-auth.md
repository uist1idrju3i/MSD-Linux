# sudoとpassword認証の構成調査（R02 PR2、作業中）

[option調査の索引](README.md) / [製品login設計](../../design/r02-login.md)

## 方針と現在地

rootを`*`でlockし、muromi自身のpasswordでsudoを再認証する方針は利用者承認済みである。
`sudo -i`を含む全管理操作を許し、NOPASSWD・rootpw・targetpwは使わない。
この調査途中のcommitは製品構成を変更せず、新しい認証状態libraryも製品へlinkしない。
sudo・libxcryptの全optionの採否、BusyBox targetでの確認、製品buildは未完了である。

## 代替品と固定source

| 候補 | 判断と理由 |
| --- | --- |
| sudo 1.9.17p2 | 承認済みの選択。muromi自身での認証、通常timestamp、任意の管理操作に対応する |
| doas | 今回は不採用。利用者がsudoの操作とtimestampを指定しているため |
| BusyBox su | 管理入口の代替にはしない。rootのpasswordを設定せず、muromi自身で再認証する要件に合わない |
| 自作の汎用昇格helper | 不採用。sudoの認証・policyを自作しない。限定したhash保存・shadow合成だけを実装する |

固定Buildrootの[sudo recipe](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/package/sudo/sudo.mk)は1.9.17p2、licenseはISCとBSD-3-Clause。
[Config.in](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/package/sudo/Config.in)はMMUを要求し、glibcでlibxcryptをselectする。
取得した[公式archive](https://www.sudo.ws/sudo/dist/sudo-1.9.17p2.tar.gz)のSHA-256は
`4a38a1ab3adb1199257edc2a7c4a2bd714665eb605b04368843b06dada2cfcfb`で、recipeのhashと一致した。
上流最新版との差の照合は未完了である。固定版を更新する判断はしていない。

## build時と実行時を分けた採否

| 項目 | 調査結果・採否 | 残る確認 |
| --- | --- | --- |
| `BR2_PACKAGE_SUDO` | 追加予定。固定recipeを使う | defconfigと最終.configはまだ未変更 |
| PAM | 既存製品は未採用。recipeは`--without-pam`になる | 実効configure引数・linkをbuildで確認する |
| passwd/shadow | 上流は`getspnam`等とcryptによる認証を持つ。shadow認証を維持する | targetのsudoで正負のpasswordを検査する |
| libxcrypt | 固定recipeは4.5.2。BusyBoxも有効時にbuild依存を追加する | 全configure optionとtargetのlibcryptを照合する |
| `CONFIG_USE_BB_CRYPT` | 無効にし、libc/libcryptのcryptを使う予定 | BusyBoxのlogin・passwd・suで同じ`$y$`を確認する |
| yescrypt | 16 byte乱数、count 5の`$y$j9T$`、22文字salt、43文字digestを保存libraryの候補とした | host libcrypt 4.4.38-1で生成・検証済み。target 4.5.2は未確認 |
| SHA-512 crypt | 今は選ばない | targetでyescryptが使えない場合だけ高roundsと理由を記録する |
| `%sudo ALL=(ALL:ALL) ALL` | RO sudoersへ配置予定。muromiをsudo groupへ入れる | NOPASSWD・rootpw・targetpwの不在と`sudo -i`を検査する |
| timestamp | 上流既定を維持。`--with-timeout`のhelp既定は5分 | 固定sourceと生成config、`sudo -k`での再認証を照合する |
| log・cache・一時file | 永続領域へ自動配置しない。recipeはsyslogを指定する | timestamp、I/O log、logsrvd等の実効path・既定値は調査中 |

上流の`configure --help`から188 tokenを抽出した。
[help原文](sudo-auth-configure.txt)と[未評価を明示した一覧](sudo-auth-options.csv)を保存する。
抽出した行数を全optionの採否完了とは扱わない。
recipe固有のtzdir、tmpfiles.d、lecture、sendmail、umask、logging、interfaces、env-editor、
PAM、zlib、LDAP、OpenSSLと、上流だけの認証・log・path optionを次に照合する。

## 保存libraryの境界

`package/msd-data-unlock/auth-state.c`は、単一hashのload/storeとRO shadowからの合成だけを持つ。
directoryはFD相対で開き、symlinkをたどらず、root所有とgroup/other書込み禁止を確認する。
hashはroot:root、0600、通常file、hardlinkなしに限定する。
一時fileのfsync、rename、directory fsync、再読取りの順で保存する。
合成はmuromiのhash欄だけを置き換え、rootと他の欄を入力のRO shadowから保持する。

このlibraryはまだS03、初回設定、passwd、recoveryへ接続していない。
従来の`/data/etc:/etc` overlayも残るため、R02/R03の対策完了ではない。
