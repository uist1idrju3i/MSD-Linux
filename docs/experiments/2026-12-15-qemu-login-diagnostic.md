# QEMU login時のpassword検出の診断

## 計画

有線優先branchの未commit変更を保ち、製品の修正やrebuildはしない。
有線試行04のdiskを固定し、同じkernelとUSB fixtureで20回の起動・loginを行う。
各回は固定diskの独立したcopyを使い、4回ずつ並列に実行する。
並列実行の再現率はこの負荷条件に限った値として扱う。
採否の対象は機能変更ではなく、guardが完全なpasswordを検出したか、
prompt受信・送信・検出の時刻と位置が対応するかである。
password自体と印字可能な周辺文字は診断に記録しない。
周辺の制御文字は種別・長さ・位置だけを残し、guardの停止条件は変えない。
検出時のtranscriptは伏せ字と安全な診断だけで保存する。
成功後のecho bitは採取するが、失敗時点のguestのecho bitとは区別する。
空入力・部分一致・完全一致・分割受信・伏せ字のhost試験も行う。
結果は[CSV](2026-12-15-qemu-login-diagnostic.csv)に記録する。

## 過去の失敗との照合

TCP試行01は93秒のPrivacyErrorで、理由名とlogin中の位置は保存されていない。
有線試行03は86秒でpassword検出、有線試行04は95秒でlogin中のpassword検出だった。
すべてguardがtranscriptの保存を拒否している。
そのため、TCPの失敗が同じpassword検出だったとは確定できない。

一方、3つの失敗したdiskのrootfs AからBusyBoxを読み出すと、
3つともSHA-256が`237c654f6532eb6e9b24b2f4aea3c2d0b8c8e07bdb4f21691cf126d3999c1289`
で一致した。試験専用USB fixtureのBusyBoxとは別の、製品rootfs内のbinaryである。
kernelのSHA-256も3試行で同じだった。

## imageとsourceの対応

repositoryには[echoを先に止めるpatch](../../board/cardputerzero/patches/busybox/0001-askpass-disable-echo-before-prompt.patch)
がある。しかし、試験に使ったwarm出力のBusyBoxの適用済みpatch一覧には入っていない。
warm出力のsourceはpromptを出してflushした後にtcgetattrとtcsetattrを呼ぶ旧実装だった。
Buildrootのpatch directory設定は存在するが、古い部品を使い回している。
今回、BusyBoxのreconfigure・rebuildは行っていない。

sourceの古さだけを根拠にしないため、imageから取り出したbinaryの.textを
unstripped binaryと比較した。SHA-256は両方とも
`dd856d56dd436efe962b84e4535fab4c48fd814c4f5a3e66df949de793ec7a4f`
で一致した。実行codeの順序も逆assembleで確認した。

| bb_ask_noecho内の位置 | 呼出し |
|---|---|
| 0x9744c | fputs_stdout |
| 0x97450 | fflush_all |
| 0x9745c | tcgetattr |
| 0x97490 | tcsetattr |

実行経路はinittabのconsole getty、BusyBox login、非PAMの
ask_and_check_password、bb_ask_noechoの順である。
対象binaryはCONFIG_LOGIN=y、CONFIG_GETTY=y、CONFIG_PAM無効の構成で、
gettyは通常の入力状態でECHOを有効にする。
userのlogin promptとpassword送信は新しい診断でも観測する。

## 判定器の確認

guardはpassword全体のbytesが連続して含まれるかを検査している。
部分文字列だけを探す判定ではない。部分一致を含むhostname風の出力を
与えても停止しない負の対照と、完全一致を分割して受信すると停止する正の対照を追加した。
検出後もfailedは真のまま、saveはPrivacyErrorを返す。
診断には伏せ字、位置、時刻、周辺の非印字文字の種別と長さだけを残す。
PINやrecoveryに対する既存の検査も残している。

## 再現手順と条件

基準HEADは`08220ee483af2ef589622620e55c9293cec9000b`。
有線の未commit変更を保持し、diagnosticだけを追加した写しである。
製品側の新しい修正とbuildは行わず、有線試行04終了後のdiskを固定した。
kernelはLinux 6.18.64-v8、QEMUは11.1.3、hostはDebian 13、
固定containerを使う。Buildroot 2026.11、AArch64 GCC 15.3.0のwarm出力である。

```sh
docker/msd-dev python3 tests/qemu-serial/run.py
docker/msd-dev python3 tests/qemu-acceptance/run.py
docker/msd-dev python3 tests/qemu-serial/login-diagnostic.py \
  --out output/login-diagnostic-20-01 --seed output/p1-wired-qemu-04/disk.img \
  --build output-kernel-hardening-product \
  --fixture output/p1-dhcp-fixture-02/fixture.img --count 20 --jobs 4
docker/msd-dev python3 tests/qemu-serial/login-diagnostic-summary.py \
  output/login-diagnostic-20-01
```

各起動ではmuromiのlogin後、既存のsu・passwd・sudo検査も行う。
成功時のecho bitはharnessがstty -echoを送った後の値であり、
password入力時点の値の証拠にはしない。
prompt受信時刻はchunkのread完了時刻、送信時刻はsendallを呼ぶ直前、
検出時刻は完全なbytes列がそろったchunkの受信時刻である。
時刻はhostのmonotonic_nsで、guestのtcsetattrの実行時刻ではない。

## 原因候補と未確認

試験imageにecho修正が入っていないことと、旧順序の実行codeが使われることは確認できた。
その窓でpasswordが届きTTYにechoされた、という機構は現時点では推定である。
guestの失敗時点のECHO bitとtcsetattrの時刻は未採取である。
4並列の負荷と診断自体の処理は送信の時機を変え得る。
再現しない場合も、過去の漏洩がなかった証拠やpatchの安全性の確認とはしない。
実機のconsole、patch適用済みimageでの動作、古いTCP失敗の具体的なguard理由は未確認。
製品patch、getty、kernel、passwordの送信方法に対する修正は始めない。

## 結果

20回ともloginと後続の認証検査に成功し、password検出は0回、その他の失敗と欠損も0回だった。
この条件の再現率は0/20、0%である。初回も除外していない。
prompt受信から送信開始までの時間は最小60.699、中央値113.035、最大594.055 microsecondsだった。
並列の20回と元の単独実行では負荷が違い、診断の追加も時機を変えるため、
この値を元の試行や実機の再現率には転用しない。
検出がなかったので、実際の検出位置・周辺制御文字・失敗時のecho bitは得られていない。
診断の検出経路は合成した完全一致・分割受信で確認した。

hostのserial試験は33件が0.832秒、acceptance試験は16件が0.083秒で成功した。
後者のdevelopment image requiredという診断は拒否を確かめる負の試験の出力である。
新しい測定出力102ファイルを実際の試験passwordとPINで走査し、平文がないことも確認した。
これらの資格情報は走査の出力にも書いていない。

| 固定した入力 | SHA-256 |
|---|---|
| 試行04終了後のdisk | aa3e293096e94ff191ff7d4e0563d58b6c043b8b565a1b6c1159ab8c409fd7d2 |
| kernel Image | be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19 |
| USB fixture | 9a11d97b4f740f7e81f6ff89d07a817fdef42a0697fc3c06abe75c153401faf8 |
| serial-session.py | ff7f1a46a7c2b748c983e6eefc108bd70536585b12b15e4b773a378af9036a2a |
| login-diagnostic.py | ecdcf1438fd7673e11d4c56041b024eac8047530669c8165ababe367d86956f1 |
| QEMU binary | d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36 |

固定diskは20回の測定後もhashが変わっていない。
各回の書込みは独立したcopyに向けた。imageの生成も製品codeの修正もしていない。
結論は修正を含まない古いBusyBoxが試験に使われていたことは確定、
今回と過去の検出がそのecho raceだったかは推定、である。
次に判断するのは、patch適用済みの部品から試験imageを作り直すかどうかである。

生の診断、各回の終了状態、使ったscript、imageから取り出したBusyBox、
warm出力のsourceとpatch一覧は[証拠archive](2026-12-15-qemu-login-diagnostic-evidence.tar.gz)へ保存した。
130ファイルをarchive内のbytesとSHA-256で照合した。
archiveのSHA-256は`a82500a4c3c612978049054eb6a84adb59f000e16d4371eef93117ddde2547a6`。
巨大なdiskとkernelはhashだけを記録し、archiveには入れていない。

## 承認後のbuildと再発防止

利用者の承認後、同じwarm出力でbusybox-dircleanを行い、BusyBoxを作り直した。
続けてmsd-network-reconfigureとimage生成を行い、有線の最後の修正もcross-buildした。
新しい.applied_patches_listにはrepositoryのBusyBox patchが入り、
board/cardputerzero/patches以下の全package、全8 patchの照合に成功した。
BusyBox directoryにあるのは0001だけで、#375の変更もこのpatchに含まれる。

```sh
docker/msd-dev make -C output-kernel-hardening-product busybox-dirclean
docker/msd-dev make -C output-kernel-hardening-product -j2
docker/msd-dev make -C output-kernel-hardening-product msd-network-reconfigure
docker/msd-dev make -C output-kernel-hardening-product -j2
```

生成したrootfs.squashfsから取り出したBusyBoxのSHA-256は
`2491c8ba02482580476b75647250bd3eefbf28b6098d1f321233c88a1e879e96`で、
targetにinstallされたbinaryとも一致した。
bb_ask_noechoのtcsetattrは0x97644、promptを出すwriteは0x97694にあり、
古いbinaryとは逆の順序になった。

原因は、ローカルのwarm buildでBusyBoxのpatchを取り込めていなかったことである。
#378のTCP試行01と有線試行03・04が未適用binaryだったことはdiskから確認した。
個々のPrivacyErrorが発生した瞬間のTTY状態は残っていないため、
echo raceの実行時機まで確定した、という意味ではない。

CIのbuild.ymlはdownloadとccacheをcacheし、Releaseのrelease-sign.ymlも
新しいoutputをbuildする構成である。このwarm出力の使い回しの影響は
CIとRelease buildには及ばないと考えられる。ただしこれは構成からの推定で、
今回CIやReleaseの成果物を調べ直した結果ではない。

再発防止として、network用QEMUとhwsim・有線runnerの起動前に、
全packageのlocal patchを各build directoryの.applied_patches_listと照合する。
不足、manifestの欠落、同じbasenameだけの別path、packageのbuild directory欠落は失敗にする。
複数versionのdirectoryが残っている場合もすべて照合し、不明な古い出力を通さない。
manifestはpathの記録なので、同じpathのpatch内容を書き換えた履歴の証明にはならない。
その場合は今回と同様にdircleanとbinaryの照合が必要である。

追加したhost試験を含め、networkの59件は29.105秒で成功した。

修正imageによる有線試行05ではloginと既存の認証検査を通過した。
その後USB hot-unplugでQEMU本体がassert abortしており、
有線試験の完了を意味しない。詳細は有線側の作業記録へ分ける。

再buildのlog、修正後のbinaryと.text照合、関数の逆assemble、
適用済みpatch一覧は[修正imageの証拠](2026-12-15-qemu-login-fixed-evidence.tar.gz)に保存した。
120ファイルを照合した。SHA-256は
`59284b044e2295476eb31fe948b3947c1b3fbd3855e7a1905a8350de35d38e17`である。
