# 製品QEMUのpassword変更・recovery reset

## 目的と採否

PR #355の追加確認。既存のboot-test.py・serial-session.pyと製品buildを使う。
性能測定ではないため、独立したfresh diskで各scenarioを1回実行する。
結果を見る前の採否は次のとおりとする。

- password変更: muromiで`/usr/bin/passwd`を実行し、現在passwordを照合して新passwordを2回入力する。
  終了0の後にQEMUを終了し、同じdiskを再起動する。旧passwordのloginを1回拒否し、
  新passwordでUID/GID 1000のloginと再認証付きsudoを成功させる。再設定promptは0回。
- recovery: 初回のrecovery keyでunlockし、PINを変更する。そのbootでpassword再設定promptを2回出す。
  同じdiskの次bootで旧passwordを1回拒否し、新passwordのlogin・sudoを成功させる。再設定promptは0回。
- 全processはQMP quit・終了0・reap済みで、秘密値のecho検出は0件。
  旧password・旧PINもcaptureの検査対象に残す。秘密値をargv・環境・記録へ出さない。
- S03はallowlist外のfileがないbootでは「other files ignored」を出さない。
  欠損・空directory・許可hashだけなら警告0件、隠しfile・nested file・dangling symlinkなら警告あり。

## 固定条件

mainをmergeした`a06771e87f2c8631d109ce269915f21064ccd99f`を基準とする。
入力は本PRの作業tree。Buildrootは`fdd5941e9753447802dc5fdcd67da3fc31f86659`（2026.11）。
`O=output-r02-r03/product-build`はwarmで、元のbuild-29のimageは
`output-r02-r03/baseline-29-artifacts`へ保存してから再構築する。
公開CAだけを指定し、署名bundleを作らない。CA・account policy・版下限は変更しない。
S03の条件付き警告と入力エラー表示を製品へ反映する。試験専用hookは製品へ入れない。

```sh
docker/msd-dev env MSD_RAUC_CA_CERT=/work/board/cardputerzero/keys/rauc-ca.pem \
  make -C output-r02-r03/product-build BR2_DL_DIR=/work/dl -j2 msd-data-unlock-rebuild all
docker/msd-dev env OUTPUT_DIR=output-r02-r03/product-build QEMU_BOOT_TIMEOUT=1800 \
  QEMU_LOG_DIR=output-r02-r03/qemu-password-50 \
  board/cardputerzero/qemu/test-boot.sh --password-change
docker/msd-dev env OUTPUT_DIR=output-r02-r03/product-build QEMU_BOOT_TIMEOUT=1800 \
  QEMU_LOG_DIR=output-r02-r03/qemu-recovery-50 \
  board/cardputerzero/qemu/test-boot.sh --recovery-reset
```

既存logへ上書きしないよう、再実行時は新しい出力名を指定する。
実QEMUの前にhostのfake guestで、保存しないpasswd、旧passwordを受け入れるlogin、
resetを省くrecovery、passwdの非0終了を与え、いずれも受入失敗となることを確認する。

## 結果

[CSV](2026-12-08-auth-password-recovery.csv)・[metadata](2026-12-08-auth-password-recovery.metadata.json)・
[生log archive](2026-12-08-auth-password-recovery-evidence.tar.gz)に結果・入力hash・sourceの写しを保存した。
QEMU 11.1.3、kernel 6.18.64-v8、Bootlin 2026.08-1、GCC 15.3.0、binutils 2.45.1を使った。
開発containerは`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
QEMU binaryのSHA-256は`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。
前回の[認証接続実験](2026-12-07-r02-r03-auth.md)と同じtoolchain・kernelを使い、targetをwarm再構築した。
入力エラー表示の修正は`21a1efccc9f4b88a85582aeec39b229d4e25d070`。
imageはこのcommitと作業treeのS03から作り、harnessの作業tree hashもmetadataに記録した。

| case | 段階 | 経過秒 | 結果 |
|---|---|---|---|
| password-50 | fresh・passwd変更 | 429 | real UID 1000で現在password照合・新password2回入力、終了0 |
| password-50 | restart | 64 | 旧password拒否、新passwordのlogin・sudo成功、再設定0回 |
| recovery-50 | fresh | 427 | 初回設定・recovery keyの表示と照合 |
| recovery-50 | recovery unlock | 85 | 空PIN・利用確認・key入力・新PIN2回、強制password reset2回、login・sudo成功 |
| recovery-50 | restart | 73 | 新PINでunlock、旧password拒否、新passwordのlogin・sudo成功、再設定0回 |

経過秒は固定probeとQMP終了までを含み、bootだけの所要時間ではない。
全5 processでQMP quit・終了0・reapを確認し、fallbackは空だった。
全5 serial logで秘密値の漏出検査が成功し、S03の「other files ignored」は0件だった。
実行中に記録した入力imageのhashは終了後も一致した。書込みは各scenario内のprivate diskだけである。

| artifact | SHA-256 |
|---|---|
| Image | baed14c5a96fb6994d8a6af8fbc23a95ae66d5ebbf418eb1b85ccdfa19ceda6e |
| rootfs.squashfs | 74a24ec241ec71917375cce34d324509f5d43f85d2e0ba80e6f7e187f1196ebc |
| sdcard.img | 6a5f39782cf54049c21f6eb4424451a0298308ed1c956d6244d3ee6e40a7cf48 |

## 計測器・失敗試行・review修正

- boot host 49は32件、serial host 49は27件成功した。保存しないpasswd、非0終了、
  旧passwordを受け入れる2 case、resetを省くrecoveryの負の対照5件はいずれも受入失敗になった。
  旧・新password/PINは全capture channelで漏出を検査する。
- S03 host 42は欠損、空directory、許可hashだけなら警告なし、通常・隠し・nested fileと
  dangling symlinkがある時だけ警告を確認した。BusyBoxのfindはPATH/QUIT機能を有効にしている。
- S03 host 41はtest内のpath書換え後の表示を元pathで照合して失敗した。照合対象を直した42が成功。
- host 46はfake guestのbytes literalに非ASCIIがあり起動失敗し、serial fixtureの新flagも不足した。
  修正後48はrecoveryの空PINをfixtureが拒否し、3段階目がない失敗時の記録選択も不適切だった。
  49で両方を直した。製品sourceの変更ではない。
  失敗したfixtureのsource全体の写しはなく、stderrと条件を保存した。archiveのsource写しは最終版である。
- native host 51はcontainerの既定userがbuilderで、setgroupsが許可されず失敗した。
  root指定の隔離containerで実行した52は14件成功した。非root UID 1001の51は14件中13件成功、native専用1件skip。
  CIの`msd-auth: operation refused`はhost fixtureが実効rootを模擬していなかったためで、
  driver内だけでeuid・fixture ownerを模擬した。native modeでは実euid・ownerを使う。
- 入力エラー表示のhost 44は14件中13件成功、native専用1件skip。
  65文字・非ASCIIを理由付きで再入力させ、bootはASCII英語のみ、passwdは英日併記を確認した。
- CodeQLはrelease-signingのdummy shadow欄を持つ変数passwordを平文秘密値として指摘した。
  値・判定を変えずhash_fieldへ改名し、49件の既存試験が成功した。再解析はPRのCIで行う。
- 中間build 43は警告の変更だけを含み、実QEMUには使わなかった。生成物は47で置換したためhash未記録。
  最終build 47はhelperをrsync・再compileして終了0。署名鍵生成やCA差替えは行っていない。

main merge時の競合はboot-test.py、serial-session.py、tests/qemu-serial/run.py、実験索引の4 file。
両方の実験行、固定管理probeと明示的な外部bundle用操作を保持した。
製品entryはuser既定でlegacy-rootを拒否し、旧measurement imageの互換経路はbenchの明示指定だけに残す。
merge時のboot 30件・serial 26件とRAUC update関連host試験が成功した。

## 証拠の上書き拒否（追加review）

測定50の後に、password-changeとrecovery-resetをserial log・process JSONの名前へ加えた。
この2つのscenarioでは、既存のlog・JSON・symlinkが一つでもあれば起動前に拒否する。
superviseに保存保護を明示した場合も検査し、最後のfile作成をexclusiveにする。
測定50の旧名称の証拠は変更していない。
host 56はboot 35件・serial 27件・streaming 59件・backend 82件が成功した（backendは1件skip）。
同一directoryで両scenarioの10 fileが共存し、同じscenarioの再実行が既存内容を変えずに拒否される。
serialだけ・JSONだけが既存の場合とdangling symlinkも、QEMUを起動せず拒否した。

## 追加CIの失敗と修正

HEAD 8b3c91aの[host CI](https://github.com/uist1idrju3i/MSD-Linux/actions/runs/47949714599)では、
auth-runtime 14件（native専用1件skip）は成功した。一方、submoduleを取得しないcheckoutで
`FileNotFoundError: /work/vendor/buildroot/support/scripts/mkusers`となった。
実mkusersの統合試験だけはsourceがない時に理由付きskipとし、静的policyの3試験は常に実行する。
初期化済みsubmoduleを持つhost 57では4件成功した。未取得の模擬でも、この1件だけのskipを確認した。

CodeQLの新たな指摘はfake guestのSHA-256 password照合だった。
fixtureだけをrandom salt付きscrypt（N=16384、r=8、p=1）とconstant-time比較へ変更した。
製品のyescrypt、image、測定50の入力・出力は変更しない。host boot 57は35件成功した。
このCIと追加reviewの[CSV](2026-12-08-auth-password-recovery-review.csv)・
[metadata](2026-12-08-auth-password-recovery-review.metadata.json)・
[生log archive](2026-12-08-auth-password-recovery-review-evidence.tar.gz)を別に保存し、測定50のarchiveは保持する。

## 保存保護の範囲の修正

dc35f2cのexclusive保存は既存のfs-compare supervisorが先に作ったlogも拒否していた。
通常bootの上書き拒否は同じQEMU_LOG_DIRで2つのQEMUを順に比較するcompare-icountも妨げた。
保存保護はauth scenarioが明示的に選ぶ方式に直した。
Session.saveの既定と通常bootの既存callerは従来どおりにし、caller側への回避策は加えていない。

host 58はserial 28件とfs-compare 207件が成功した。
compare-icountの新規試験だけは、fixtureのversion照会にも待機を入れ、4 boot全体を10秒に制限したためtimeoutした。
待機をguest起動だけへ移し、全体timeoutを20秒にしたhost 59はboot 37件が成功した。
fake QEMUを使って実compare-icountを実行し、同じlog directoryで両sideが起動してratioが出ることを確認した。
fs-compareの正常終了でも、事前作成されたlogの保存とQMP終了を確認した。

64d0d66のCodeQLは、scenario名の変数とfixtureのKDF出力にもclear-textの指摘を出した。
実際に保存するのはsaltとKDF出力で、平文passwordは保存しない。
CLIの種類を示す変数はscenarioへ改名した。fixtureのKDFはPBKDF2-HMAC-SHA256 600000回へ変更した。
host 60はboot 37件が成功した。製品のyescryptと実QEMU測定50のimageは変更していない。
これらの追加試験と失敗を[CSV](2026-12-08-auth-password-recovery-scope.csv)・
[metadata](2026-12-08-auth-password-recovery-scope.metadata.json)・
[生log archive](2026-12-08-auth-password-recovery-scope-evidence.tar.gz)に保存した。

## first-password cutの保存保護

追加reviewで、password-cutも独立したauth scenarioとして保護した。
中断・再設定・最後の再起動はすべてslot名とpassword-cutを含む別名にし、既存のlog・JSON・symlinkがあれば起動前に拒否する。
中断phaseも含む3 phaseでexclusive保存を選ぶ。password変更・recovery専用の認証動作は混ぜていない。
host 61はboot 38件が成功した。A/B各slotで同じcutの再実行を拒否し、その後の通常bootも6つのcut記録を変更しなかった。
compare-icountの共有directory試験も維持した。製品imageと実QEMU測定50の証拠は変更しない。
[CSV](2026-12-08-auth-password-recovery-cut.csv)・
[metadata](2026-12-08-auth-password-recovery-cut.metadata.json)・
[生log archive](2026-12-08-auth-password-recovery-cut-evidence.tar.gz)に追加試験を保存した。

## 限界

QEMUのserial経由の機能確認であり、LCD・実keyboard・I2C・firmware tryboot・実電源断の確認ではない。
全write境界での電断やidle時のblock書込み量、実機のrollbackは対象外。
