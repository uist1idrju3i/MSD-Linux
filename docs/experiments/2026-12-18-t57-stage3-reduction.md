# task 57: 製品の未使用機能の削減

- 状態: 最終構成の確認完了
- 日付: 2026-12-18
- 関連: [部品監査](../research/component-options/README.md)

## 比較条件

測定時の基準は段階2の `8fa84fbf`。比較は製品defconfigを使い、固定Buildroot・
SDK・カーネル・開発イメージを変えない。別々の空の出力先で構築し、
downloadとccacheを共有する。基準の再構築と候補ごとの累積差分を
比較する。構築は各1回で、ビルド時間の性能比較には使わない。

採用の条件は対象の構成・機能・ファイルがなくなること、保つべき
機能・権限・救援経路を変えないこと、製品ビルドと対象試験が成功する
こと。最後にQEMU A/Bで起動し、アイドル測定に意図しない永続
書き込みがないことを確認する。構成・ファイル長・SquashFSの
絶対値と差分を区別し、失敗した候補は採用しない。

## 構築条件

ホストはUbuntu 26.04.1 LTS、kernelは `7.0.0-48-generic`。
Buildrootは2026.11（`fdd5941e9753447802dc5fdcd67da3fc31f86659`）、
Linuxは製品defconfigで固定した `a40f735325391b1705161b07f36ed45e1bf04521`。
開発OCIのイメージIDは
`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
内部更新番号は全試行で `1797528366` に固定する。
カーネルの表示版は `6.18.64-v8`、Bootlin SDKは2026.08-1
（GCC 15.3.0、GNU ld 2.45.1）。
通常のBuildrootのdownloadキャッシュとリポジトリー直下のccacheを共有する。
出力は試行ごとに空から始める。キャッシュは消去しない。
並行構築のためキャッシュの温まり方は同一ではない。
候補の `.config` に出るBuildrootの `2026.11-dirty` は、
コンテナー内でGit indexを読み取り専用でマウントしたときの表示。
同じ条件で固定コミットと表示を再確認し、ホスト側ではBuildrootの
追跡ファイルがそのコミットと一致することを確認した。

指定した比較コミットを別の作業ツリーで展開し、同じ固定submoduleを用意する。
開発OCI内の `/work` で次を実行する。番号ごとに異なる出力先を指定する。

~~~sh
o=/work/output/component-audit-stage3/6
export MSD_UPDATE_VERSION=1797528366
make -C vendor/buildroot BR2_EXTERNAL=/work O="$o" msd_cardputerzero_defconfig
make -s -C "$o" show-info > "$o/show-info.json"
make -s -C "$o" printvars \
  VARS='BTRFS_PROGS_CONF_OPTS CRYPTSETUP_CONF_OPTS LIBOPENSSL_TARGET_ARCH' \
  > "$o/option-args.log"
make -C "$o" -j6 > "$o/build.log" 2>&1
~~~

## 比較対象

| 試行 | 構築元 | 積み直し後 | 確かめる差 |
|---|---|---|---|
| base | `8fa84fbf` | `6fe8133a` | 段階2と同じ製品設定 |
| 1 | `47f36e8f` | `d087ce3d` | LVMの標準導入とBtrfs変換を無効化。device-mapper・ext救援は維持 |
| 2 | `bda8055c` | `9fef5ae4` | libcurlの追加プロトコル群・proxy・cookieを無効化。RAUCが使うHTTPSは維持 |
| 3 | `234ee78b` | `cece8d62` | BusyBoxのinetd・dnsd・tftp・telnetを無効化。権限とcronは維持 |
| 4 | `02f51333` | `35350c78` | LZOの例題とGLibの診断CLIを除外。ライブラリー・GIO module・schemaは維持 |
| 5 | `a7fe7f3e` | `8d25e35e` | cryptsetupの外部tokenとオンライン再暗号化を無効化 |
| 6 | `8d4ef5bf` | `2131615e` | OpenSSLのlegacy providerと旧算法を無効化。wpa_supplicantのビルドが参照するMD4・DESのAPIは残す |
| 7 | `07295c5e` | 同左 | BusyBoxを0755にし、crondとcrontabを無効化。sudoと専用passwdを維持 |
| 8 | `a8c778d2` | --- | ext救援ツールとBusyBoxのext作成用アプレットを製品から除く。host側と新旧のファイルシステム比較構成にはextツールを残す |
| 9 | `e1c4e14b` | 同左 | 製品からOpenSSL・圧縮CLI・V4L互換部品を除く。開発構成とカメラ・IR用4コマンドは維持 |

積み直し前後のGit treeは、基準と6候補の各組で一致した。
試行2はHTTPS Range更新が完了しなかったため採用しない。
以下の試行2以降の構築と測定には試行2の設定が含まれており、
libcurlの設定を戻した最終構成の結果ではない。
試行8と9の生成物の測定は未完了。試行9の予備構成 `22672b19` には
`unlzop` と `lzopcat` が残るため、両方を製品専用のfragmentで無効にした。
予備構成は最終構成と区別する。試行7は、最終SquashFSの権限、
一般利用者によるBusyBox su・passwdの拒否、専用passwdでの変更後の
再ログイン、認証なしのsudoの拒否と認証済みsudoの成功を確認する。
BusyBoxのpingとtracerouteはraw socketを使うため、0755では
一般利用者が従来のsetuid権限で実行することはできない。
試行8はhostと比較構成にextツールを残す。製品のBusyBox版
`fsck` は振り分け用であり、ext用の検査プログラムではない。
試行8のhost導入先には `e2fsck` と `mke2fs` があった。
両方の比較用fragmentはext用の検査と拡張を選択する。
試行8と試行9の構築途中のtargetには、e2fsprogsの代わりに
BusyBoxのext2用 `mke2fs` が現れた。このアプレットと別名の
`mkfs.ext2` も無効にしたため、その修正後のイメージで再確認する。
起動故障試験の `health-busy` もゲストでext4を作るため、
同試験専用の構成で `mke2fs` を残す。製品や標準開発構成には残さない。
新しい比較構成のホスト試験は、試験に対応するファイル所有者で
実行した再試行が `Ran 207 tests in 101.425s`、`OK` だった。
初回の `FAILED (errors=41)` は成功に含めない。
試行9はカメラ・IRのコマンドと依存ライブラリーを残す。
旧OpenSSL実験にはlegacy providerや旧更新入口を使うものがあり、
当時の入力で再実行する。ファームウェアとオーバーレイは変更しない。

試行1から6の構築元は測定に使ったコミットを示す。Gitの版情報は生成物に入るため、
測定したSHA-256を積み直し後の再ビルドの期待値にはしない。

## 生成物の比較

[容量の原票CSV](2026-12-18-t57-stage3-reduction.csv)に測定値とハッシュを記録する。

基準の製品ビルドは終了コード0。SD配置の検査で、
`OK: 7 partition entries; all starts align to 8192 sectors.` を確認した。
同じ基準のSquashFSを比較の両側に指定した対照では、構成差・
パス差はなく、両側とも30,072,832バイトでSHA-256も一致した。
比較器のゼロ差分を確認した対照であり、独立した再構築ではない。

| 試行 | 出力先（`output/component-audit-stage3/` 配下） | SquashFSのバイト数 | 基準との差（バイト） | 直前との差（バイト） | SHA-256 |
|---|---|---:|---:|---:|---|
| base | `base` | 30,072,832 | 0 | --- | `8a39dbb0fbc0cdf5e8b28c6c1f9594e2af4123dfa81e080e9554ac5516a5357a` |
| 1 | `1-verified` | 28,065,792 | -2,007,040 | -2,007,040 | `71447a2abc2bc2f05650d90666c764d9ce0504fcc0f471d430d91b87bde122e8` |
| 2 | `2` | 28,016,640 | -2,056,192 | -49,152 | `e22448815056ac381f44565d342d17e4dfaaf31c9d37b975e17641c940926baa` |
| 3 | `3` | 28,004,352 | -2,068,480 | -12,288 | `14905316b2bc73d914206de57f3a5a8b19e14f0b5efd00ba3358d44321176875` |
| 4 | `4` | 27,832,320 | -2,240,512 | -172,032 | `9f7841f7961a9fe259d1e2f922c3552530f2aa5ae708b6813f40b8b7b1a005db` |
| 5 | `5` | 27,811,840 | -2,260,992 | -20,480 | `81594833697a935390ce79a3f60d364721a08085751fd3d65390ae902fa8af3f` |
| 6 | `6-verified` | 27,725,824 | -2,347,008 | -86,016 | `2645ade7da98e49d6c132dd66afd33c2e237d90794403d07887838ff75f1f0af` |
| 7 | `7-verified` | 27,721,728 | -2,351,104 | -4,096 | `61f754b4e11f100ded24070cca3ed0a7e661d5010449bf66b8a519cc87657c1e` |
| 最終 | `final-no-curl-product` | 26,845,184 | -3,227,648 | --- | `4ae6b3307234c14bf586188bfcacad50fa4ba1cda67765e7ff8291853d68e57d` |

最終構成は候補1・3〜9を含み、候補2を含まない。構築元は
`2846b0e085004a3919522cf4f8453f410e2d85d6`。mainへの積み直し後も
Gitのツリーは同一だった。製品の構築は終了コード0。基準との比較では
162パスが減り、追加パスはなかった。試行7とはlibcurlの設定も異なるため、
直前との差を候補8・9の削減量とは扱わない。

試行1から7のビルドは終了コード0。試行1では基準から78パス減り、
試行2ではパス数を変えずに試行1から49,152バイト縮んだ。
基準の `lvm`（2,180,688バイト）と `btrfs-convert`（572,192バイト）は
なくなり、`dmsetup` と `libdevmapper.so.1.02` は残った。
`libcurl.so.4.8.0` は626,272バイトから514,960バイトに縮んだ。

試行7では `etc/init.d/S50crond`、`usr/bin/crontab`、
`usr/sbin/crond` の3パスが消え、新規パスはなかった。
製品の `/bin/busybox` は4755から0755になり、
`/usr/bin/sudo` と専用の `/usr/bin/passwd` は4755のまま。
版表示を除くBuildrootの構成差は、製品用の権限表の追加だった。

試行6は基準より95パス少なく、追加はない。これは6候補を適用した
累積結果であり、OpenSSL単独のSquashFS差ではない。基準にあった
`legacy.so`（124,624バイト）はなく、`libcrypto.so.3` は
5,184,408バイトから5,077,616バイトに縮んだ。手動診断で使う
`openssl` コマンドは残った。

試行1の `.config` では `BR2_PACKAGE_LVM2_STANDARD_INSTALL` と
`BR2_PACKAGE_LIBAIO` が無効。Btrfsの構成引数に
`--disable-convert` を確認した。
試行2では `BR2_PACKAGE_LIBCURL_{PROXY_SUPPORT,COOKIES_SUPPORT,EXTRA_PROTOCOLS_FEATURES}`
が無効。`BR2_PACKAGE_LIBCURL_OPENSSL=y` は維持した。libcurlの生成ヘッダーに
`CURL_DISABLE_{PROXY,COOKIES,DICT,GOPHER,IMAP,POP3,RTSP,SMTP,TELNET,TFTP}`
を確認した。
生成したRAUCのELFは `libcurl.so.4` を、libcurlのELFは
`libssl.so.3` と `libcrypto.so.3` を引き続き参照する。
追加プロトコル群のスイッチの対象外であるFTP、FILE、MQTTは
生成ヘッダーでは無効になっていない。リンク先の確認はHTTPS Range
更新の試験ではない。通信を実行するホスト試験7件は対応する
ネットワーク有効のhost RAUCを指定していないため省略された。

試行3の生成済みBusyBox設定では `INETD`、`DNSD`、`TFTP`、
`TELNET` は無効で、`FEATURE_SUID` と `CROND` は有効。
試行2から、無効にした4アプレットへのリンクがなくなり、
`/bin/busybox` は権限を変えず858,560バイトから838,080バイトに、
SquashFSは12,288バイト縮んだ。Buildrootの `.config` は
MSD/Linuxの版表示以外に差がない。

試行4ではLZOの例題4本とGLibの補助CLI 8本がなくなり、追加パスは
ない。Buildrootの構成値はMSD/Linuxの版表示以外に差がない。
`liblzo2`、`libgio`、`libglib`、`gio-querymodules` と、
もともと空のGIO module・GLib schemaのディレクトリーは残った。
試行3と4のどちらにもコンパイル済みschemaは同梱されていない。
試行4の構成ヘッダーからはBuildrootの `-dirty` 表示も消えたが、
設定シンボルの差ではない。
試行5は試行4から配布パスを増減せず、Buildrootの構成値はMSD/Linuxの版表示
以外に差がない。cryptsetupの生成済みヘッダーでは試行4で定義されていた
`USE_EXTERNAL_TOKENS` と `USE_LUKS2_REENCRYPTION` が未定義になった。
試行6でも両方が未定義。OpenSSLの `configdata.pm` には
`no-legacy` と `no-{rc2,rc4,md2,mdc2,idea,seed,rmd160,whirlpool,bf,ssl3,weak-ssl-ciphers,cast}`
がある。MD4・DESのBuildroot設定は有効のまま。これらの実効設定の
確認は、起動や更新の動作試験とは区別する。

各試行の `.config` とひとつ前の試行を `diff -u` で比較する。
`unsquashfs -lln -no-progress` で配布パス・権限・バイト数を比較し、
`stat -c %s` と `sha256sum` で配布SquashFS全体の長さとハッシュを得る。

## 識別に失敗した構築

- 試行1の初回はGit情報のないソースをコンテナーに渡したため、
  `M5STACK_CARDPUTERZERO_VERSION is empty` で停止した。
  固定submoduleのGit情報をマウントし、別出力 `1-retry` で再試行した。
  再試行では読み取り専用のGit情報に対するindex更新が拒否されたが、
  構築処理は続いた。初回の終了コードは2。
- 試行1の再試行と試行6では、候補のソースに基準のGit情報を
  読み取り専用で重ねた。両方の作業ツリーの追跡ファイル（各1,946件）は、
  それぞれ表の候補コミットのGit blobと一致した。ただしビルド時に
  `git rev-parse HEAD` が返した値は基準の `8fa84fbf` であり、
  `BR2_EXTERNAL_MSD_VERSION` も基準に `-dirty` を付けた値だった。
  この2試行のイメージを候補コミットの通常のクリーンビルドとは区別する。
  重複したこの2試行を停止し、候補のGit情報が一致する別出力
  `1-verified` と `6-verified` で構築をやり直した。

## 部品表の照合

試行6の構成で、段階1の選択照合は製品・開発の各124件、
生成した製品rootfsは2,316件で、いずれも欠落0件だった。
overlayの46ファイルはすべて残った。段階2の照合は削減前の
採取結果を再使用し、30区分で欠落0件だった。

最終構成では製品・開発の選択を各123件、製品rootfsを2,249件照合した。
いずれも欠落・余分・重複・不一致は0件で、overlayの46ファイルも残った。
`chattr`、`lsattr`、`fsck` はe2fsprogsの通常ファイルに代わり、
BusyBoxのアプレットへのリンクとして残る。

起動・更新・書き込みとホスト試験の条件、結果、失敗は
[動作確認](2026-12-18-t57-stage3-verification.md)を参照する。
