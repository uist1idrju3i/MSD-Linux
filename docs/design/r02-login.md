# R02: 開発profileと製品認証

[構築手順へ戻る](../BUILD.md)

PR1の節と分類表は当時の記録であり、本文中の「PR2で実装する」や移行用の`legacy-root`はPR1時点を指す。PR2/R03は製品へ実装済みで、現在の認証動作と確認範囲は末尾のPR2節にまとめる。

## 承認済みの製品方針とPR1の範囲

製品はrootを`*`でロックし、一般利用者を`muromi`（UID/GID 1000、home `/data/home/muromi`）にする。管理操作には固定Buildrootのsudo 1.9.17p2を使い、muromi自身のpasswordで再認証する。`sudo -i`を含むすべての管理操作を許し、`NOPASSWD`は使わない。この製品側の設定はPR2で実装する。試験用APIは引き続き固定argvだけを使い、root shellを取得しない。

初回起動ではpasswordを2回入力し、shadowとhomeを永続化・同期してからreadyにする。recovery keyによるpassword再設定もPR2で実装する。不変の認可設定はRO rootfsだけに置き、S03の可変fileを限定する。PR1は製品defconfig、root password、user table、S02/S03、sudo設定を変えない。

## 開発構成

`BR2_MSD_DEVELOPMENT_IMAGE`は既定無効。開発fragmentはroot login有効・password空を明示する。構成scriptは製品の`output/`を拒否し、別の`O=`を使う。既存の製品`.config`を開発用として再利用しない。fs-compareもこのfragmentを合成するため、以前の出力treeは新しい出力先へ切り替える。

開発版はPRETTY_NAME、VERSION、issue、boot表示に`-dev`を付け、ROのos-releaseに`VARIANT_ID=dev`を保存する。BUILD_ID、VERSION_ID、anti-rollback整数、RAUC compatibleは変えない。開発imageの製品へのinstall拒否・配布の分離は、この印だけでは保証しない。compatibleの分離はPR2以降の課題である。

## loginと秘密

`legacy-root`は現在の製品CIだけの移行用接続で、PR2で削除する。`root-dev`はUID 0とRO os-releaseの開発印を検査する。`user`はmuromiでloginし、nonce付き応答のUID/GID 1000を確認する。失敗からrootへ自動fallbackしない。

試験の管理操作は固定argvの`sudo -k -p`で再認証する。許可した試験操作以外を渡すAPIは設けない。初回password、login、sudoの入力は同じRAM内のpasswordを使う。PINとは別の乱数で作り、argv、環境、file、JSONへ保存しない。stdout、stderr、serialのどこかへ漏れたらlogを保存しない。製品promptはPR2で追加し、PR1ではfake guestで入力の契約を検査する。

## 測定器の分類

pathの先頭の`bench/`は`board/cardputerzero/tools/bench/`を表す。

| 対象 | 分類 | 接続と理由 |
|---|---|---|
| qemu/test-boot.sh | a | 製品のA-slot受入。現状は互換接続 |
| qemu/test-ab.sh | a | 製品のB-slot受入。現状は互換接続 |
| qemu/test-powerfail.sh | a | 製品のGPIO6受入。現状は互換接続 |
| qemu/boot-test.py | a/b | loginを診断から分離。raw Btrfs診断は開発操作 |
| bench/cryptsetup-version.py | a | 版の読取り。共通の互換接続 |
| bench/tty-count/run-tty-count.sh | a | ttyとmoduleの読取り。共通の互換接続 |
| bench/data-boot-acceptance/run.py | b | slot削除、label、mount、deviceの障害注入 |
| bench/fs-compare-v2/seed_vm.py | b | raw hashとumountでseedを確定 |
| bench/pqc-groups/qemu.py | b | module、外部媒体、library差替え |
| bench/seedrng-zram/run.py | b | seed診断と任意の負荷binary |
| bench/write-inventory/run.py | b | 任意guest scriptと対照書込み |
| bench/write-inventory/run-timed.py | b | 任意guest scriptと時間計測 |
| bench/rauc-buildroot-qemu.py | b | moduleと対照書込み |
| bench/rauc-backend-qemu.py | b | bootstateと内部helperの差替え |
| bench/rauc-pki-qemu.py | b | 時計変更と内部RAUC検査 |
| bench/rauc-writer-qemu.py | b | raw partitionへの対照書込み |
| bench/rauc-streaming-qemu.py | b | network、時計、raw partition操作 |
| bench/openssl-cnf/run.py | c | 旧writerの履歴。直接実行を拒否 |
| bench/openssl-features/probe.py | c | 旧writerの履歴。直接実行を拒否 |
| bench/release-signing-qemu/run.py | c | 旧鍵・旧version・旧writerの履歴。直接実行を拒否 |

bは共通のroot-dev接続を使い、開発imageを要求する。cの測定内容は保存する。aの製品経路をPR2で切り替えるとき、raw block診断のためだけに製品の試験APIを広げない。

## 確認の範囲

PR1ではhostで構成合成、製品版表示のbyte一致、開発表示、loginの正常・拒否・秘密漏えいを検査する。通常CIの製品buildを開発buildへ置き換えず、追加のBuildroot buildも行わない。cacheは従来のdownloadとccacheを維持する。

指定host suiteはfake processとfixtureで実行し、実QEMUを起動しない。RAUC更新suiteのnetwork host依存7件は、専用のhost RAUCを指定していないためskipである。GPIO6のraw block診断を製品受入から分離する作業はPR2に残る。互換接続の試験成功を、製品のuser接続の検証とは扱わない。

開発imageの実build、実QEMU、製品imageでのmuromi/sudo login、製品promptは未確認で、PR2で確認する。実機のLCD・keyboard・電源断はQEMUの結果と区別する。

## PR2: 製品認証とR03の接続

製品defconfigでrootを`*`に固定し、users tableからmuromi 1000:1000とsudo groupを作る。
homeは/data/home/muromi、modeは0700。開発profileのroot loginは変更しない。
開発と物理復旧は分離する。PR1が製品loginを変更しなかった経緯は上記のPR1の節に残す。
sudoersはROの`%sudo ALL=(ALL:ALL) ALL`であり、本人passwordで再認証後はsudo -iも許す。
PAMは使わず、sudoの状態は/run/sudoへ置き、既定のtimestampを維持する。
[sudo/libxcryptの採否](../research/component-options/sudo-auth.md)にbuild optionをまとめた。

hashはlibxcryptのyescryptを選び、BusyBoxのinternal cryptを無効にした。
S03はRO /etcとRAM upperだけを使い、永続状態から適用するのは
`/data/etc/msd-auth/muromi.hash`一つである。root行は必ずRO shadowからコピーする。
未知の/etc fileは適用せず、欠損・不正hashを警告して初回設定へ進む。
S03の「その他のfileを無視する」警告は、allowlist外のfileやsymlinkが実在するときだけ表示する。
空directoryと許可されたhashだけなら、この警告は出さない。
unsafeな親directoryは自動修復せず、保存を拒否して安全停止する。

S04はS02の暗号化data初期化・解錠とS03の後、getty前にpasswordを2回求め、homeとhashを同期し、再読取りしてからbootを進める。
recovery key使用時は/runのmarkerで同じbootの再設定を要求する。
有効hashがありrecovery未使用なら、S04は永続状態を書かない。
保存方法と失敗時の扱いは[認証の書込み台帳](auth-write-policy.md)に示す。

製品の/usr/bin/passwdはsetuid helperである。real UID 1000・引数なしだけを受け付け、
現在passwordを検証する。root実行や`passwd muromi`等のtarget指定、optionは拒否する。
環境を消去しlocaleをCへ固定する。検証した/dev/nullでfd 0〜2を置換し、余分なfdも閉じる。
passwordは改めて開いたcontrolling ttyだけから読む。stateはFDとopenat/O_NOFOLLOWで辿る。
実setuid・AT_SECUREを含むhost試験は[認証実験](../experiments/2026-12-07-r02-r03-auth.md)に記録する。

製品のtest-boot・test-ab・test-powerfailはuser既定とし、legacy-rootを拒否する。
root-devは開発imageだけに限定する。試験の固定操作で、sudo -nの拒否、root lock、
NOPASSWD等の不在、sudo -i、healthを確認する。BusyBox本体が0755であり、
一般利用者からのBusyBox su・passwdがsetuidなしとして拒否されることも確認する。
専用passwdによる変更は `test-boot.sh --password-change` で別に試す。
`test-boot.sh --password-cut`はhash生成開始でQEMUをSIGKILLし、同じdiskで再設定と再起動を試す。
GPIO6のroot書込み拒否は再認証後に確認し、製品APIへraw block診断は足さない。
PR1表の補助benchはこの製品受入には使わない。

製品buildとtargetのyescrypt照合、A/Bのfresh・restart、初回設定中断後の再設定を確認した。
RO mountは固定したmountinfo probeで確認した。
[追加QEMU試験](../experiments/2026-12-08-auth-password-recovery.md)ではmuromiのpasswd変更と、
recovery-key unlockによる同じbootの強制password resetを確認した。
両方とも次bootで旧passwordを拒否し、新passwordのlogin・sudoを確認した。再設定promptは0回だった。
home所有者のtarget stat、開発imageの実build、実機全般は未確認として区別する。
