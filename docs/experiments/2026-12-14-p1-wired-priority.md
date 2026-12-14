# P1の有線優先とWi-Fi待機

## 計画と採否

基準は`08220ee483af2ef589622620e55c9293cec9000b`。
既存monitorへNETLINK_ROUTEの別socketを足し、有線のcarrierと使用可能なaddressを監視する。
有線readyではWi-Fi側だけを計画停止し、共通dhcpcdを保つ。
有線喪失後のfirewall検査、RAM profileからの再接続、手動disconnectの尊重を確認する。
上流patch、永続の資格情報保存、kernel変更は行わない。

hostはready条件、通知欠落、ifindex再利用、計画停止と異常停止、接続拒否、復帰と表示を検査する。
QEMUはUSB NICとhwsimを併用し、接続中の有線取得と喪失を5回繰り返す。
検出からsupplicant停止までを単調時計のmsで記録し、中央値・最小・最大を出す。
遅延の上限は合否に使わず、実機の性能保証にも使わない。
機能の合否は、有線の維持、Wi-Fiの停止・復帰、手動停止後の非接続、
firewall不成立とmonitor killでの全停止、product write sectorの増分0とする。
rootfsはwarmの既存出力を再構築し、公開test-only accountのA再起動seedを使う。
既存の既知writeによる計測器の校正とidleの増分0を維持する。
失敗した試行と入力hashは別run IDへ保存し、成功に混ぜない。

## 完了した結果（試行08）

修正後のimageで、407秒、終了0で完了した。
5回の有線取得・Wi-Fi停止・USB論理切断・Wi-Fi readyへの復帰がすべて成功した。
有線中はsupplicantだけが停止し、dhcpcd PIDと有線address・metric 100を維持した。
Wi-Fiのaddress消去とwired中のretry拒否も確認した。
手動disconnect後の切断ではofflineのままで、自動再接続しなかった。
復帰時のfirewall check失敗とmonitor killでは、supplicantとdhcpcdの停止を確認した。
失敗したfirewall checkはRAMの固定markerにも記録し、復帰の前のgateで止まったことを確かめた。

切断には7回ともauthorizedを使った。USB driverのunbind/bindへのfallbackは使っていない。
set_linkとdevice_delは試行08では使わず、追加時のdevice_addだけをQMPで実行した。
QEMU本体の変更と上流への報告はしていない。

通常の切替5回の時間は123、138、136、135、98 msだった。
最小98 ms、中央値135 ms、最大138 msである。
これは有線readyをmonitorが検出してからguardの終了を確認するまでの単調時計の差で、
有線がaddressを取得した瞬間からの無線送信を測ったものではない。
後段の手動停止・故障注入を含む3回は153、132、147 msで、通常5回の集計には混ぜない。
失敗した試行05の151 msも混ぜていない。

既知writeによる計測器の校正とidle増分0に成功した。
校正後から全切替・故障停止・service停止まで、mmcblk0のwrite sectorは1344から1344、
/dataのp7も1344から1344で、他のpartitionは前後とも0だった。
永続storageへの操作全体の増分は0であり、校正用の明示writeはこの区間に含めない。
秘密の監査とserialのprivacy guardも通過した。

最後の製品修正後のcross-buildとimage生成は終了0。
network hostは62件、42.455秒、集計器と切断方法のhostは6件、0.015秒で成功した。
firewallの14件、0.451秒は対象に変更がないため以前の結果を再利用する。
ShellCheckは出力なし、終了0だった。

失敗した試行01〜07と成功した試行08のlog、入力hash、写し、
最後のbuild・host試験の証拠を[archive](2026-12-14-p1-wired-priority-evidence.tar.gz)へ保存した。
193ファイルをhashで照合した。巨大なdiskは含めず、各metadataのhashで識別する。
archiveのSHA-256は
`af082e179569d445d2644eae488facd485959312ee220667eacd761639fca19b`である。
試行08のmetadataは基準commit 42f5bf4と、未commitの入力ごとのhashを記録する。
scriptと製品codeの写しを同梱し、後からcommit SHAだけで取り違えないようにする。

## 試行04までの結果（履歴）

状態は中断。有線取得後の停止まで進んだが、QEMUの受入れは未完了である。
生の失敗記録は[CSV](2026-12-14-p1-wired-priority.csv)へ分ける。
hostは最後の境界修正後に58件が29.133秒で成功した。
firewallは14件が0.451秒、集計器の正負と空入力は5件が0.016秒で成功した。
新しいguest scriptのShellCheckとgit diff --checkは出力なし、終了0だった。
境界修正前の製品cross-buildとimage再生成は成功したが、修正後は未実施である。

実行したcommandを示す。以下は実行順ではない。

```sh
docker/msd-dev python3 tests/msd-network/run.py
docker/msd-dev tests/msd-firewall/run.sh
docker/msd-dev python3 tests/msd-network/hwsim_test.py
docker/msd-dev shellcheck tests/msd-network/wired-guest.sh
docker/msd-dev make -C output-kernel-hardening-product msd-network-reconfigure
docker/msd-dev make -C output-kernel-hardening-product -j2
docker/msd-dev python3 tests/msd-network/hwsim_qemu.py \
  --build output-kernel-hardening-product --prepared output/p1-dhcp-fixture-02 \
  --seed output/p1-tcp-qemu-02/disk.img --out output/p1-wired-qemu-04 --wired
```

warm出力のbuild後に最後の境界修正を加え、hostだけを再実行した。
再現時は最後の修正を含めてbuildし直し、そのimageを使う必要がある。
QEMU 11.1.3、AArch64 GCC 15.3.0、Buildroot 2026.11、
guest kernel 6.18.64-v8、Debian 13の固定開発containerを使った。
QEMUのSHA-256は`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。
Imageは`be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19`。
QMPによる切断は未到達で、set_linkとdevice_delのどちらが使えるかも未確認である。
文書の検査と証拠の最終収録、commit・pushは未完了である。

## 準備と失敗

試行01は既存fixtureのsource hashが一致せず、起動前に停止した。
Wi-Fi初期段階のfixtureではなく、DHCPの現行fixtureを指定し直した。hash検査は緩めていない。
試行02は157秒で有線取得後のdefault route検査に失敗した。
Wi-Fiのready、有線addressの取得、supplicant停止とdhcpcdの維持までは確認した。
packet captureのDHCPOFFER・DHCPACKにはrouter optionがなかった。
試験用のrestrict=onではgatewayを配らないため、default routeがない状態は要件どおりである。
閉じたfixtureは維持し、次の試行では直結prefixのrouteでmetric 100を照合する。
検出時点でdefault routeを要求しない製品の条件は変えていない。

試行03は86秒でlogin password disclosure detectedとなり、privacy guardがtranscriptの保存を拒否した。
有線切替の操作前で、原因を確定できるlogはない。検査は緩めず、理由と失敗を別記録に残す。
次の試行では秘密や周辺文字を出さず、boot・login・login後のどこで止まったかだけを追加記録する。

試行04も95秒で同じprivacy guardに止められた。診断の段階はloginで、
有線fixtureの操作前だった。同じ失敗が続いたため再試行を止めた。
実際のTTY echoとharnessの送信時機のどちらが原因かは未確定である。
試行03・04のtranscriptはguardが保存を拒否しており、理由名だけを記録する。
この段階ではQEMUの受入れ、5回の時間測定、故障注入、操作全体のwrite 0は未完了である。

codeの境界確認で、carrier downと同じcentisecondに更新された古いaddressを
新しい更新として数えないよう比較をstrictにした。
kernelのaddress timestampがjiffies由来であることも固定sourceで読み、
判定の時計をsuspend時間を含めないCLOCK_MONOTONICに合わせた。
これらはhostで検査する。最後の変更後の製品cross-buildとQEMUは未実施である。

版の採取ではcontainerにrgがなく、Buildroot版の補助検索だけが未実行となった。
固定の開発環境と必要なcompiler・QEMU・Pythonが使えることを確認し、
以後のrepository検索はrgのあるhostで行う。

## 試行05の失敗

試行05はBusyBoxをdircleanしてpatchを取り込んだimageで実行した。
全packageのlocal patch照合とlogin、Wi-Fi readyから有線取得、supplicant停止、
dhcpcd維持、metric 100、Wi-Fi address消去、wired priority拒否まで通過した。
検出から停止までのlogは151 msだった。これは失敗した1試行の値で、
5回の成功した切替の統計ではない。

set_linkは成功応答だったが、guestのusb0/carrierは1のままだった。
そこでdevice_delを送ると、QEMU自体が次のassertでabortした。

```text
qemu-system-aarch64: ../hw/usb/core.c:751: usb_ep_get: Assertion `dev != NULL' failed.
```

終了は172秒、returncode -6、supervisorのerrorはConnectionResetErrorだった。
QMP logではdevice_delへの応答がなく、直前のset_linkの応答とcarrier=1は保存されている。
このため、復帰、手動disconnect後の非再接続、復帰時のfirewall失敗、
monitor kill、操作全体のwrite 0には未到達である。
この試行ではguestから先にdriverをunbindする代替を使っていない。
QEMU本体の修正と上流への報告は行わない。

## 承認後の試験方法

利用者の承認により、試行06以降はUSB coreの論理切断に切り替える。
QEMUのdevice_delがabortしたための代替であり、QEMU自体は変更しない。
guestのusb0/deviceからUSB deviceをたどり、authorizedへ0を書いてnetdevの消滅を待つ。
戻すときは同じauthorizedへ1を書き、netdevの再出現を待つ。
authorizedが使えない場合だけ、USB driverのunbind/bindで代える。
使用した方法をguest.logとwired-methods.jsonへ記録する。
対象はUSB NICだけで、fixture用のUSB storageは切断しない。

これによりnetdevの消滅・再生成とkernelのnetlink通知を試す。
実際のUSB電源断や物理信号を再現したことにはしない。
usb-netのset_linkはcarrierに反映されないため、carrierだけの喪失はQEMUでは未確認とする。
hostのnetlink fixtureでIFLA_CARRIER=0と残存addressの除外を確かめ、
実USB adapterの抜線・再接続とcarrierだけの喪失を実機の確認項目に残す。

```sh
docker/msd-dev python3 tests/msd-network/hwsim_qemu.py \
  --build output-kernel-hardening-product --prepared output/p1-dhcp-fixture-02 \
  --seed output/p1-tcp-qemu-02/disk.img --out output/p1-wired-qemu-06 --wired
```

## 試行06・07と復帰待ちの修正

試行06・07ではauthorizedによるnetdevの消滅を確認し、QEMUはabortしなかった。
ただし、Wi-Fiの復帰が制御失敗となってready待ちが終了した。
経過は301秒・300秒で、成功した切替の集計には含めない。
07では秘密の監査後にRAM logを採取した。
再起動したsupplicantの初期化とcontrol socketは確認できたが、
policy照会の期限超過とsocket待ちの期限超過のどちらだったかは確定していない。

codeの照合で、policy照会の500 msがmonitorのfirewall check上限2秒より短く、
復帰時のsocket待ちにも独立した5秒上限があることが分かった。
前者を起動時IPCと同じ3秒にし、後者を既存の全体300秒制限へ統合した。
socketを待つ時間も300秒に含め、接続開始時に期限を延長しない。
hostではpolicy応答の650 ms遅延とsocket再生成の5.1秒遅延を追加して確認した。
この2つの境界の修正は実測の直接原因を特定したという意味ではない。
最後の製品変更後にmsd-network-reconfigureとimage生成を終了0で完了した。
hostはこの時点の61件が36.097秒で成功した。
さらにcontrol socketが戻らない場合の全体期限を確認し、最終的に62件へ増やした。

## PR #379のreview後の再検証（試行09）

reviewの3件は、`dec501d`の製品sourceを使ったhostの負の対照で再現した。
policy照会直後に有線をreadyにすると新しいprofileが元のprofileを置き換えた。
起動dumpを2回中断するとmonitorが終了した。
policy応答を無効にしたforgetとdisconnect、およびmonitor socketのないforgetは失敗した。
修正後はprofileの入れ替えをfirewall判定より後にし、起動dumpも3回まで再試行する。
forget/disconnectはpolicyを照会せずRAM profile全体をzeroizeする。
そのためdisconnect後のretryにも、connectで資格情報を入れ直す必要がある。
再試行してもdumpが失敗する場合、monitorは何も起動せずに終了する。

最終host試験は67件が44.141秒で成功した。
native試験ではprofile全体が0になることも確かめた。
修正途中には、disconnect後にprofileが残ると仮定した既存試験2件が失敗した。
この失敗ログも保存し、既存試験をzeroizeの要件に合わせた。
login診断の追加で証拠が10ファイルから15ファイルに増えるため、
QEMU bootの既存試験2件も失敗した。診断5件のJSONと既存証拠の保持を確認するよう直し、
38件が89.125秒で成功した。serialは33件、acceptanceは16件が成功した。

monitorの起動経路を変えたため、warm buildでmsd-network-reconfigureとimage生成を行い、
有線の受け入れ試験を1回完走した。試行09の基準は`114c0ef`に指摘3の修正を重ねたtreeである。
入力のhashと実行環境は証拠のmetadataに保存した。再実行のコマンドは次のとおり。

```sh
docker/msd-dev python3 tests/msd-network/hwsim_qemu.py \
  --build output-kernel-hardening-product --prepared output/p1-dhcp-fixture-02 \
  --seed output/p1-tcp-qemu-02/disk.img --out output/p1-wired-qemu-09-review --wired
```

5 cycleの復帰、手動disconnect後の非再接続、firewall故障、monitor killを通過した。
全体385秒、終了0で、secret監査成功、全partitionのwrite増分0だった。
切断7回はすべてauthorizedを使った。通常5回の停止時間は64、64、62、90、131 msで、
最小62 ms、中央値64 ms、最大131 msだった。試行08とは合算しない。

42ファイルのhashを照合して
[`2026-12-14-p1-wired-review-evidence.tar.gz`](2026-12-14-p1-wired-review-evidence.tar.gz)
に保存した。SHA-256は
`06ec15622589b4a37d00c87789fc6e24b71d1a32cb8832a4ca5b09728d202816`。
試行09、hostの正常・失敗ログ、負の対照のsourceと実行scriptを含む。

## 未確認

実USB adapter、carrierだけの喪失、実機の切替時間、LCD・keyboard、
実SD内部の書込みは未確認である。
