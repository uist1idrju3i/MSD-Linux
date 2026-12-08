# sudoとpassword認証の構成調査（R02 PR2、作業中）

[option調査の索引](README.md) / [製品login設計](../../design/r02-login.md)

## 方針と現在地

rootを`*`でlockし、muromi自身のpasswordでsudoを再認証する方針は利用者承認済みである。
`sudo -i`を含む全管理操作を許し、NOPASSWD・rootpw・targetpwは使わない。
sudo・libxcryptのbuild optionの採否を機能群で決め、製品構成へ追加した。
新しい認証状態libraryはまだ製品へlinkしていない。BusyBox targetでの確認と製品buildは未完了である。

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
本作業のGitHub `releases/latest`照会では、[sudo](https://github.com/sudo-project/sudo/releases/latest)はv1.9.17p2、
[libxcrypt](https://github.com/besser82/libxcrypt/releases/latest)はv4.5.2で固定版と一致した。
版の更新や、それに伴うoption・既定値の差はない。
libxcryptの[公式archive](https://github.com/besser82/libxcrypt/releases/download/v4.5.2/libxcrypt-4.5.2.tar.xz)のSHA-256は
`71513a31c01a428bccd5367a32fd95f115d6dac50fb5b60c779d5c7942aec071`でrecipeと一致。
licenseはLGPL-2.1+、個別fileのBSD/public domain等はsourceの`LICENSING`に従う。
週次のcheck-pinsへ両recipeとGitHub releasesの比較を追加した。sudoのp番号もstableとして比較する。
Buildroot側のmailer修正patchは保持し、sendmailもrecipeどおり無効にする。

## build時と実行時を分けた採否

| 項目 | 調査結果・採否 | 残る確認 |
| --- | --- | --- |
| `BR2_PACKAGE_SUDO` | defconfigへ追加。固定recipeを使う | 生成.configでsudo/libxcrypt=y、PAM=nを確認 |
| PAM | 既存製品は未採用。recipeは`--without-pam`になる | 実効configure引数・linkをbuildで確認する |
| passwd/shadow | 上流は`getspnam`等とcryptによる認証を持つ。shadow認証を維持する | targetのsudoで正負のpasswordを検査する |
| libxcrypt | 固定recipeは4.5.2。hashはyescrypt/sha512cryptに限定し、旧APIはrecipeどおり無効 | targetのlibcryptを照合する |
| `CONFIG_USE_BB_CRYPT` | fragmentで無効にし、libc/libcryptのcryptを使う | BusyBoxのlogin・passwd・suで同じ`$y$`を確認する |
| yescrypt | 16 byte乱数、count 5の`$y$j9T$`、22文字salt、43文字digestを保存libraryの候補とした | host libcrypt 4.4.38-1で生成・検証済み。target 4.5.2は未確認 |
| SHA-512 crypt | 今は選ばない | targetでyescryptが使えない場合だけ高roundsと理由を記録する |
| `%sudo ALL=(ALL:ALL) ALL` | overlayへ配置。users tableはmuromi 1000:1000、sudo group、home=/data/home/muromi、初期hash=* | runtimeのNOPASSWD不在・再認証と`sudo -i`を検査する |
| timestamp | 上流既定を維持。`--with-timeout`のhelp既定は5分 | 固定sourceと生成config、`sudo -k`での再認証を照合する |
| log・cache・一時file | syslogのみ。remote log client/serverを無効にし、全状態pathを/run/sudoへ固定した | 実際のwrite先とRAM mountをtargetで確認する |

上流の`configure --help`から抽出した188 tokenを[14機能群](sudo-auth-options.csv)で照合した。
libxcryptも[help原文](libxcrypt-auth-configure.txt)から[6機能群](libxcrypt-auth-options.csv)へ分類した。
各CSVのoption欄に全tokenを残す。説明用の`--enable-`等6個は機能ではないため除外した。
既存抽出法は英小文字・数字・hyphenだけなので、`--enable-tmpfiles`は実引数の`--enable-tmpfiles.d`を指す。
元の[sudo help](sudo-auth-configure.txt)を保存し、抽出tokenと実際の引数を混同しない。

追加引数は`external.mk`から`board/cardputerzero/auth.mk`を読み、recipeの後へ加える。
Buildroot Makefileはpackage群の後にexternalをincludeするため、vendor変更やoverride fileは不要。
生成した製品.configの`printvars`で、recipe引数を保持したまま追加引数が末尾へ入ることを確認した。
recipeのtzdir、tmpfiles.d=no、lecture/mail無効、umask維持、syslog、interfaces無効、
env-editor、without-pam/without-ldap、zlib/OpenSSL選択は変えていない。

## 実行時設定の機能群

| 設定群・入口 | 製品の扱いと理由 |
| --- | --- |
| sudo.confのPlugin、Path、Set、Debug | 標準sudoers pluginと保護の既定値を使う。独自plugin、askpass、debug出力を追加しない |
| sudoersのUser/Host/Runas/Cmnd指定 | ROのroot行と%sudo行だけ。muromi本人のpasswordで全runas・全commandを許す。rootpw/targetpw/runaspw/NOPASSWDを設定しない |
| Defaultsの認証・timestamp・session | 既定のtty別5分、3回、use_ptyを維持。lectureはrecipeで無効。`sudo -k -p`で再認証を試験する |
| Defaultsの環境・実行制限 | env_resetと固定secure_pathをRO sudoersへ指定。他の環境保持、NOEXEC、INTERCEPT、command/time/resource制限を追加しない |
| Defaultsのlog・mail・I/O記録 | syslogだけ。log_input/log_output、logfile、log_servers、mailを有効化しない。予備のI/O/relay pathもRAMへ固定する |
| NSS、LDAP、PAM、外部group | local passwd/group/shadowだけ。可変dataに認可やplugin設定を置かない |
| sudo CLI・環境変数 | 標準CLIを維持しsudo -iも許す。testは-nの拒否と-kによる本人認証を使う。SUDO_ASKPASS/SUDO_EDITOR等をinitから設定しない |
| libxcrypt API | 実行時設定fileやdaemonなし。crypt/crypt_rはhash prefixで検証方式を選ぶ。writerはcrypt_gensalt_rnで$y$/count 5を明示する |

上流はrun=/var/run/sudo、var=/var/adm/sudo、I/O=/var/log/sudo-io、relay=/var/log/sudo_logsrvdが既定。
run/varを`/run/sudo`、I/Oを`/run/sudo/io`、relayを`/run/sudo/relay`へ変えた。
SHA-512の生成はBusyBoxの既定・開発互換のため残すが、永続hashのvalidatorはyescryptだけを受理する。
libxcryptのall/strongによる不要なhash群と旧APIを採らず、同じlibcryptをlogin/su/sudo/helperで使う。

## 保存libraryの境界

`package/msd-data-unlock/auth-state.c`は、単一hashのload/storeとRO shadowからの合成だけを持つ。
directoryはFD相対で開き、symlinkをたどらず、root所有とgroup/other書込み禁止を確認する。
hashはroot:root、0600、通常file、hardlinkなしに限定する。
一時fileのfsync、rename、directory fsync、再読取りの順で保存する。
合成はmuromiのhash欄だけを置き換え、rootと他の欄を入力のRO shadowから保持する。

このlibraryはまだS03、初回設定、passwd、recoveryへ接続していない。
従来の`/data/etc:/etc` overlayも残るため、R02/R03の対策完了ではない。
