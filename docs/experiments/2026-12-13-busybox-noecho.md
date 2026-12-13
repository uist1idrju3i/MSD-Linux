# BusyBoxのpassword promptとecho解除

- 状態: 最新の修正はhost 19試験・製品build・fresh 1回と再起動5回でecho 0件を確認。過去のbinaryの結果は別節に保持。実機は未確認
- 基準: mainの`c2d874278ed4113495c9c8600b460ef6636ede43`
- 対象: BusyBox 1.38.0の`bb_ask_noecho`
- 関連: [認証設計](../design/r02-login.md)、[権限](../research/security/privileges.md)

## 目的と条件

DNSとは別に製品のpassword echoを修正する。DNS branchでは同じ製品imageの再起動4回目に
正規のPassword prompt後の入力がechoされた。秘密を伏せた行は`Password: <PW>`だった。
初回用の設定入力の再送ではなく、送信はprompt観測後の1回だけだった。
DNS側の診断はbranch `devin/1796814075-dns-trust-anchor`の`b9f0cea`へ保存した。

`BR2_GLOBAL_PATCH_DIR`の既存の仕組みでBusyBoxだけへpatchを当て、vendorは変更しない。
依存の版は変えない。製品buildはwarmな`output-rauc-tls-product`を使い、
BusyBoxとDNS packageをdircleanしてmainのsourceから再構築する。
DNS作業branchで追加していた生成物のanchor helperはtargetから除く。

## 試験の計画と採否

PTYのhost試験では、prompt観測直後に48文字の使い捨て値を送り、echoが0件であることを求める。
修正前sourceにも同じ試験を行い、tcgetattrを150 ms遅らせる負の対照でechoを検出する。
修正後は同じ遅延でもechoが0件で、入力を受け取れることを求める。
tcgetattr/tcsetattr失敗はpromptもreadも0回とし、通常・timeout・signal後のTTY復元を検査する。

製品QEMUはfreshを1回、その同じdiskで最低20回の再起動・loginを行う。
初回だけpasswordを2回入力し、再起動ではPIN解錠・通常loginを行う。
監視は有効なまま、1回でも失敗したら停止する。password echoは0件を採用条件とする。
各回でguest BusyBoxのhashを照合し、su・sudo・root lock・read-only policyの既存検査も行う。
hostとQEMUは機能確認であり、性能や実機の受入れとは区別する。

```sh
python3 tests/busybox-noecho/run.py
docker/msd-dev make -C output-rauc-tls-product busybox-dirclean msd-dns-dirclean
docker/msd-dev make -C output-rauc-tls-product all
docker/msd-dev python3 tests/busybox-noecho/qemu.py \
  --build output-rauc-tls-product --out output/noecho-qemu-01 --restarts 20
```

上流への報告は行わない。SIGKILL・SIGSTOPや電源断でのTTY復元は保証できない。
TTY復元のioctl自体が失敗した場合も、passwordを返さず失敗させる。

## 実行環境とhash

hostはLinux 7.0.0-48-generic x86_64、Buildrootは2026.11、
kernelは`6.18.64-v8`。QEMU 11.1.3のraspi3ap・512 MiB・CM0 DTBを用いる。
hostのccはUbuntu GCC 15.2.0、targetはBootlin 2026.08-1のGCC 15.3.0とglibcを使う。
targetのcompiler名はBuildrootの設定にある`aarch64-linux-gcc`で確認した。
実際のQEMU binaryのSHA-256は
`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。
build内のBusyBox sourceはpatch適用後のsourceと一致した。

| 対象 | SHA-256 |
|---|---|
| 修正前のBusyBox 1.38.0の対象source | `9c94a211f65e7daf3fd17429b705b09e0db65a4389a202be9b5e9cd089db2d33` |
| patch適用後の対象source | `8ae57dfad71fac016dabbeb6fe246a1924782547bf0ee1bed1868bf95ec2a6d3` |
| targetとSquashFS内のBusyBox binary | `ba242dff8ec6306f92b3a20feac0ac6430741a8e99a90cb5c55c11cd34163318` |
| SquashFS | `e23eb0560e8070f56ca8440cd32d830cd025de55645cea7bdbbea6dfb4ece27b` |
| 再起動用の写しを作る前のSD image | `9e867cac5f4c67b0aa3546b7e5f0d26f33f8b062a3bb2e9112447de8f1e75b06` |

SD imageのrootfs A/Bの内容もSquashFSと一致した。起動するのはAであり、Bの起動試験ではない。
QEMUのdisk写しはsparse copy後に2の累乗へpaddingする。freshで初期化した同じdataを
再起動へ引き継ぎ、元の製品imageや過去の失敗のdiskは上書きしない。

## host試験と負の対照

最終のhost試験は11件で成功した。内訳はPTY 7件とQEMU runnerのstub試験4件。
修正前は実際のBusyBox関数をshimへ組み込んだhost binaryであり、
完全なBusyBox applet全体のnative buildではない。同じ150 ms遅延の条件で
修正前はechoを検出し、修正後は検出しなかった。遅延は製品patchには含めない。
設定失敗時はread 0回、promptなし。空入力・EOF・timeout・6 signalと復元失敗も検査した。
signal handlerとmaskが呼出し前に戻ることも検査した。

追加中の6件・7件の成功もCSVへ残す。これらは異なる試験内容の開発段階であり、
同じ条件の反復による性能測定とは扱わない。既存のmsd-data-unlock host試験も成功した。
sudo・cryptsetupの静的な監査結果と未修正事項は
[security文書](../research/security/terminal-input.md)へ記録する。

## 証拠の保存先

大きいlogはcommitせず、`output/dns-stage3/noecho-*`へ保存する。
実QEMUの各回のlog・process状態・disk・集計は`output/noecho-qemu-01/`に残す。
privacy監視が失敗した場合は全文を保存せず、既存の秘密を含まないdiagnosticだけを残す。
CSVには全phaseの終了statusと秒数を記録する。QEMUの秒数は機能確認の所要時間であり、
実機の起動時間の評価には用いない。

## 製品QEMUの結果

fresh 1回と再起動20回が全て成功し、password echoは0件だった。
全21回でguest BusyBoxのhashがtargetと一致した。
freshのpassword設定は2入力、再起動側は全回0入力であり、初回の設定を繰り返していない。
再起動では正規prompt後のlogin・suの拒否条件・sudo再認証・root lock・RO policyを検査した。
全回でerrorなし、QMP quit成功、終了status 0、child回収済み、強制停止へのfallbackなし。

```text
NOECHO_QEMU phase=fresh status=0 seconds=559
NOECHO_QEMU restarts=20 password_echo=0 status=0
NOECHO_QEMU_EXIT=0
```

再起動の所要時間は最小104秒、中央値108秒、最大112秒。全回の生値は同名CSVにある。
追加の既存serial host試験も29件成功した。失敗した試行や無効なQEMU試行は今回なかった。
ただし修正前のhost負の対照は意図的なechoを検出した試行としてCSVへ残す。
過去のDNS branchの失敗を今回の成功へ読み替えず、DNS段階3の受入れは再開していない。

生log等のhashを列挙した`output/dns-stage3/noecho-final-evidence.json`のSHA-256は
`8a5f3f57412f8f7ccdb6c9443c494726388e48c2a419121b729e05a3d447a93c`。
実機、LCD、keyboard、I2C、電源断、sudoとcryptsetupの故障注入は未確認である。

提出前の検査で、patchのcontext行をgitが余分な空白と判定したため、
既存patchと同じcontextなしの形式へ整形した。適用後のC sourceは変わらず、
host 11試験を再実行して成功した。製品build時の元のpatchは
`output/dns-stage3/noecho-patch-build-01.patch`へ保全した。
文書検査ではsubmodule内のrecipeへのlinkが親repoの追跡外として拒否されたため、
実在するrepo内pathのcode表記へ変えた。これらは製品やQEMUの失敗ではない。

## PR 372のreview後の再検査

基準は`37c388ac9c3ff7324acf855c9691cfa3f2db4c17`。
POLLINの後、readの前にISIGが入力を捨てると、signalをblockしたreadが停止し得る。
入力fdを一時的にO_NONBLOCKとし、EAGAINならppollへ戻り、終了時に元のflagへ戻す。
PTY試験では同じ位置で入力をflushしSIGINTを発生させる。
負の対照はread直前にO_NONBLOCKを外す故障注入とし、5秒で停止しないことを検出する。
設定flagの取得・変更失敗はpromptとreadより先に失敗することも求める。

加えて、IXONで出力を止めた場合のtimeout・signalと終了時の改行を調べる。
host試験、warmな同じproduct出力でのBusyBox再build、fresh 1回と再起動login 5回以上を行う。
受入れは全起動成功、各回のguest binary hash一致、password-echo検出0件とする。
元の20回の記録は変更せず、新しい出力先へ保存する。環境と監視は前節と同じである。

最初のread競合の負の対照は、runnerがtimeout試験では入力を送らない分岐に入り、
readへ到達せず失敗した。`output/dns-stage3/noecho-review-read-host.log`へ保全し、
競合試験に限って入力を送るよう計測器を直した。製品の失敗とは扱わない。

修正後のread競合試験は13件成功した。続く出力側の修正ではstdoutも一時的に非blockingとし、
promptを出せない場合は入力をせず、失敗・中断では改行を省く。
正常終了の改行も非blockingのwriteだけとし、flag復元後のstdio出力をなくした。
これにより、外部SIGALRMの再送より前に改行で停止する経路をなくす。
PTYのIXONを確認し、Ctrl+Sを送りTCOOFFでも停止状態を固定する。
再開を指示しないままtimeout・SIGINT・外部SIGALRM・SIGTERMで終わり、TTYが復元されることを求める。
正常入力後とprompt前の出力停止、stdoutが別のopen file descriptionの場合も含む。
上流binaryのtimeout後の改行は5秒で停止せず、負の対照として検出された。
最終host試験は17件成功した。logは`output/dns-stage3/noecho-review-flow-host.log`にある。

製品imageの入力は出力修正のcommit `8330162962a1309caba4423fa2f46edc08d7d1f6`。
readの修正は`dd96d695cc79eb51f68831677224f7bcea8d9d7a`である。
BusyBoxだけをdircleanして再buildし、適用後source、targetとSquashFSのbinary、
SD imageのA/B両方のrootfsを照合した。buildの終了statusは0。
前のSD imageとSquashFSは`output/dns-stage3/noecho-review-baseline-image.img`と
`noecho-review-baseline.squashfs`へ保全し、前節の記録とhashが一致した。

| 入力・成果物 | SHA-256 |
|---|---|
| 適用後の`libbb/bb_askpass.c` | `b5e0d4cbf718416d1fd04788c261881711b4faecf0ca799077dcf34bced1c6fb` |
| targetとSquashFS内のBusyBox | `014b667ca3f32e32e198ad02c5ee1e16406bd6e0f508cfb6dbf3dcdee45570b1` |
| SquashFS・SDのA/B rootfs | `8478f3218538f39051f0674af49d716f46439436e324d4d13e2be80a7824033c` |
| SD image | `80f7361c4859b45bed0d66acc184626336e9da8869ad17eaa046ccacc3bc63ee` |

```sh
docker/msd-dev make -C output-rauc-tls-product busybox-dirclean
docker/msd-dev make -C output-rauc-tls-product all
docker/msd-dev python3 tests/busybox-noecho/qemu.py \
  --build output-rauc-tls-product --out output/noecho-qemu-review-01 --restarts 5
```

照合の記録は`output/dns-stage3/noecho-review-image-hashes.json`に分ける。
runnerは起動前にSD imageの写しを2 GiBへzero拡張する。

```text
NOECHO_QEMU phase=fresh status=0 seconds=538
NOECHO_QEMU phase=restart-01 status=0 seconds=105
NOECHO_QEMU phase=restart-02 status=0 seconds=112
NOECHO_QEMU phase=restart-03 status=0 seconds=111
NOECHO_QEMU phase=restart-04 status=0 seconds=109
NOECHO_QEMU phase=restart-05 status=0 seconds=107
NOECHO_QEMU restarts=5 password_echo=0 status=0
NOECHO_REVIEW_QEMU_EXIT=0
```

fresh後の再起動5回は最小105秒、中央値109秒、最大112秒。全6回でguestのBusyBox hashが一致し、
privacy監視は有効のままpassword-echo検出0件だった。QEMUの失敗・無効試行はなかった。
前の20回は別binaryの記録であり、今回の修正後の再起動は5回として分ける。
生値は同名CSV、起動logとprocess情報は`output/noecho-qemu-review-01/`、
生logのhash一覧は`output/dns-stage3/noecho-review-final-evidence.json`にある。
そのSHA-256は`65d85588a765d8460500bd25c7c4095a6df5aacb9003b47d7dff1f4bc97fbbc3`。

## TCSAFLUSHの送信待ちの再検査

最新mainの19f69c0を基準とし、DNS branchには取り込まない別branchで行う。
設定と復元のTCSAFLUSHは送信完了を待つため、serialの出力停止中に進めなくなり得る。
その間はsignalをblockしており、setupではtimeout timerもまだ開始していない。

まずLinux PTYで12,032 bytesをqueueに残し、TCOOFF後のTCSAFLUSHを調べた。
このhostでは直ちに戻った。このPTYで送信待ちを再現しなかったため、
PTY harnessのtcsetattrに、TCSAFLUSHだけを再開通知まで待たせる故障注入を加える。
その間にSIGINTとSIGALRMがpendingになること、5秒では終了せず、
送信再開を模した通知後に戻ることを負の対照として検査する。
これは実シリアルでの再現ではない。

設定・復元ともtcflush(TCIFLUSH)とtcsetattr(TCSANOW)へ変える。
promptより前にechoを切り、入力flushやtermios設定が失敗したらpasswordを読まない。
復元側ではflush失敗でもtermios復元を試みる。旧flag・handler・maskの復元を維持する。
故障注入のsetupとrestoreを新しい2試験としてhost試験へ加える。
既存の通常・空入力・EOF・timeout・signal・fail closedの試験も全件通ることを求める。

warmなoutput-rauc-tls-productでBusyBoxとDNSをdircleanし、
DNS branchだけのanchor helperをtargetから除いて最新mainの構成で製品を再buildする。
source・target・SquashFS・SD両rootfsとBusyBox hashを照合する。
新しいoutput/noecho-qemu-tcsaflush-01でfresh 1回、同一diskの再起動login 5回を行う。
privacy監視を有効に保ち、全回status 0、guest binary hash一致、
password-echo 0件を採用条件とする。失敗したらその場で止めて診断を残す。
前節までの記録を上書きせず、実機・UART停止・物理電源断の検証とは区別する。

最初の追加host試験では、setupの負の対照の停止をprompt loopで拾い、
意図したcommunicateのtimeoutに届かなかった。これは計測器の誤りとして
output/noecho-tcsaflush-before.logを保全した。restore側では旧実装が
送信待ちの故障注入から戻らないことを同時に検出した。
setupの停止もcommunicateで扱うよう直した後のhost試験は19件成功した。
復元時のinput flush失敗でもTTY復元を試み、passwordを返さないことも検査する。

製品buildは終了0。適用後のsource、mainのDNS・time sourceとbuild source、
targetとSquashFS内のbinary、SD imageのA/B両rootfsが一致した。
旧DNS imageはtcsaflush-baseline.img.xzへ保存し、展開後のhashを元と照合した。
各入力と成果物のhashはoutput/dns-stage3/tcsaflush-image-hashes.json、
buildと照合のlogはoutput/noecho-tcsaflush-build.logと
output/noecho-tcsaflush-image.logへ保存した。

最終host試験は19件成功（25.104秒）。復元時のflush失敗も含む。
製品codeの入力は19f69c0に今回のBusyBox patchを適用した作業treeであり、
以下のhashで識別する。記録を追記した後もpatchとbinaryは変えていない。

| 入力・成果物 | SHA-256 |
|---|---|
| 適用後のbb_askpass.c | `ea5478e95330374566947065541b4c2173ddcb7fc9656b77b0049d3ef7325869` |
| target・SquashFS内のBusyBox | `c39c3fa9f84e4fd80ebf5275b96ff2f265a32ba426a53a455c6c3185b0b3b4fd` |
| SquashFS・SD A/B rootfs | `eb2c155feffe4b6d4194d025982cefda8a25ee7d03cd3bf63b35eeb159cdd6be` |
| SD image | `766c4d6f65a34f107124057c35c29a5f6fbaea30ec6de097d68923fd8761613a` |

```text
NOECHO_QEMU phase=fresh status=0 seconds=572
NOECHO_QEMU phase=restart-01 status=0 seconds=108
NOECHO_QEMU phase=restart-02 status=0 seconds=104
NOECHO_QEMU phase=restart-03 status=0 seconds=108
NOECHO_QEMU phase=restart-04 status=0 seconds=110
NOECHO_QEMU phase=restart-05 status=0 seconds=107
NOECHO_QEMU restarts=5 password_echo=0 status=0
TCSAFLUSH_QEMU_EXIT=0
```

freshと再起動5回すべてでguest BusyBox hashが一致し、秘密漏出の検査が成功した。
各回ともQMP quit成功・終了0・回収済みで、強制終了やerrorはない。
再起動5回は最小104秒・中央値108秒・最大110秒。今回の起動の失敗は0件だった。
6個のprocess結果、6個のlog、集計と入力など22 fileのhashを
output/dns-stage3/tcsaflush-final-evidence.jsonへ保存した。
そのSHA-256は`d81e5415e0081568946c619e13a876eb009cac35a490b0a98499c17e10625d1a`。
起動中のlogと同一diskはoutput/noecho-qemu-tcsaflush-01に保持する。
このQEMUでは、停止中の実UARTの送信待ちそのものは検査していない。
