# P1のfirewall常時監視

## 計画と採否

baselineは`788d4684514a4ad006816c7385ec28777bf2e125`。
rootの監視process、固定IPC、親終了時にdaemonを止めるlauncherを追加する。
wpa_supplicant・dhcpcdの上流codeと設定、kernel、firewall規則は変えない。
dhcpcdは既存の`--nobackground`を維持し、privsepの子も同じprocess groupで停止する。

hostではnetfilter通知をsocketpairへ置換し、規則不成立、checkerの失敗とtimeout、通知欠損、監視SIGKILLを注入する。
daemonの子processを作り、group全体の停止も確認する。
固定IPCの長さ・enum・ifindex・generationとWi-Fi側の拒否応答を検査する。
`docker/msd-dev`はcapabilityを全て除くため、hostのsocket groupだけをUID/GID 0に置換する。
製品のUID/GID 202と実netlinkはQEMUで検証する。

QEMUは既存hwsimの公開test-only account付きA再起動seedとRAM fixtureを使う。
接続中に`nft flush ruleset`と監視SIGKILLを各1回行い、両daemonが5秒以内に止まることを必要とする。
これは機能の成立確認であり、性能の統計や実機の停止時間の保証には使わない。
各故障後はserviceとfirewallを明示的に起動し直し、再接続を確認する。
既存の6接続条件、forget、秘密非露出の検査も維持する。
write計測器はdata上の既知writeで校正し、idleと全操作のproduct write sector増分を0とする。

## 再現手順

warm出力のmsd-networkだけを再configureし、rootfsとimageを再生成する。
Buildroot 2026.11、kernel 6.18.64、AArch64 GCC 15.3.0を使う。
実行binaryの表示でQEMU 11.1.3とGCC 15.3.0を確認した。
開発containerはDebian 13.8、host kernelは7.0.0-48-genericのx86_64。
QEMU binaryのSHA-256は`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。
kernel Imageは`dcb28b4c794fb7a239153049935197a71360ae406bb1356db1b4c2bb2e4bf32c`。
再生成した製品image、seed、fixtureと各binaryのhashはarchive内のresult.jsonに記録する。
試験専用hostapd 2.12、BusyBox 1.38.0、helperは前段のfixtureをhash照合して再利用する。
fixtureのbuild方法は[管理commandの記録](2026-12-14-p1-msd-wifi.md)に従う。

```sh
docker/msd-dev python3 tests/msd-network/run.py
docker/msd-dev python3 tests/msd-network/hwsim_test.py
docker/msd-dev make -C output-rauc-tls-product msd-network-reconfigure
docker/msd-dev make -C output-rauc-tls-product -j2
docker/msd-dev python3 tests/msd-network/hwsim_qemu.py \
  --build output-rauc-tls-product --prepared output/p1-wifi-fixture-02 \
  --seed output/p1-wifi-qemu-03/disk.img --out output/p1-monitor-qemu-02
```

## 準備中の失敗

hostの最初の2試行は監視試験5件が起動待ちで失敗した。
実行環境のcapabilityが0のため、UID/GID 202へのchownがEPERMとなることを別の小さい操作で確認した。
hostだけのcompile定義をUID/GID 0に変更し、製品の既定202とDocker設定は変えていない。
初回fixtureのcheckerをnoexecの`/dev/shm`へ置いた点も修正し、実行fileは通常の一時directoryへ移した。
いずれも成功結果には混ぜない。

QEMU準備01は容量を使い切り、guest起動前に失敗した。
error logは空で未採取であり、生成されたdiskと処理順からrootfs転写中の失敗と推定する。
同じ時点の文書patchもENOSPCとなり、空になったnetwork設計文書をHEADの内容から復元した。
失敗diskはzero領域のhole化の前後でSHA-256が一致した。
gzipで保存し、展開した全内容も同じhashであることを確認してから元diskを削除した。
SHA-256は`05aac75a62a542ae510c483d7093644235ef5057847dced0019fb125b0891f80`。
準備02からはrootfs転写16 MiBごとにzero領域をhole化し、内容を変えずに一時的な割当てを抑える。

## 結果

hostは42件、hwsimの集計器は3件が成功した。
製品のcross-buildは`-Wall -Wextra -Werror`で成功し、imageも再生成した。
採用QEMUはA再起動1回、全体549秒。初回設定は0段階であり、fresh/Bの受入れではない。

```text
FIREWALL_MONITOR case=flush status=PASS wait_seconds=1
FIREWALL_MONITOR case=monitor-kill status=PASS wait_seconds=0
HWSIM_IDLE_WRITES=0
HWSIM_PRODUCT_WRITES=0
HWSIM_ALL_PASS=1
HWSIM_GUEST_EXIT=0
HWSIM_QEMU status=0 seconds=549
```

停止確認は既存のstart-stop-daemonで両実行fileのprocess不在を検査する。
wait_secondsは1秒sleepの回数であり、0は初回検査で停止済みという意味で、遅延0の測定ではない。
故障後の明示再起動ではWPA2で2回とも6秒でreadyとなった。
ほかの6接続条件も成功し、各条件のforgetと秘密非露出を確認した。
生の値は[CSV](2026-12-14-p1-firewall-monitor.csv)、log・実行source・hashは
[証拠archive](2026-12-14-p1-firewall-monitor-evidence.tar.gz)へ保存する。
archive内57 fileのSHA-256を元fileと照合し、実行sourceの写しとbuild入力の一致も確認した。
archiveのSHA-256は`e3476c8a1b311f3ece12d868c9f4c928250ba28ced0d8d8eab3c7c87a4faa617`。
大きなdiskは収録せず、失敗diskのgzipは`output/p1-monitor-qemu-01/disk.img.gz`へ保全する。
UARTの8250 port登録とregulatory.db欠損のwarningは、前段の採用serial logにも同じものがある。
今回のkernel変更によるものではなく、無線の実機確認は引き続き必要である。

## PR #377のreview対応

基準HEADは`2668efb0cd27e2cb535e8f6b87ab289d991c60a1`。
hostで残存addressを初期dumpへ注入し、新しいlinkがCOMPLETEDとなっても
addressを追加しない条件を1回実行した。修正前は終了値0となり、次の検査で失敗した。

```text
AssertionError: 0 == 0
Ran 1 test in 2.005s
FAILED (failures=1)
```

rootのdhcpcd guardianに、対象interfaceのdownとIPv4/IPv6のaddress・経路flushを追加した。
再接続時はCONNECTED後にaddress socketを開き直し、dumpだけの残存addressをreadyの根拠から外す。
hostの成功fixtureはdumpとは別のRTM_NEWADDRも注入し、残存addressだけの負の対照と区別する。
flushの失敗を注入しても、両daemonを止め、対象の両familyで消去を試みることを検査する。
実interfaceへのflushはhostのcapability制限のため模擬commandで検査した。
初回は44件が21.592秒で成功した。link接続前の追加通知もreadyに使わない回帰検査を加えた。

`docker/msd-dev python3 tests/msd-network/run.py`は次の結果だった。

```text
Ran 45 tests in 24.951s
OK
```

これは機能の回帰検査1回であり、性能比較には使わない。
容量制約と依頼に従いQEMUは再実行していない。
前節のQEMU結果は修正前のものとして保存する。
特に故障後2回のreadyは、残存addressを除外していなかったため、新しいlease取得の証明には使わない。
修正後の実interfaceでのflush・再取得とwrite計測は未確認である。

### 通知の取りこぼしの再修正

前回の修正commitは`e3a66fe604344728099afbe0167c596921aa9303`。
socketの開き直しが、認証完了直後の取得通知を捨てる回帰を作っていた。
hostで、試行前のdumpよりcache stampが新しいaddressを認証完了時のdumpへ注入し、
その後に追加通知が来ない条件を1回実行した。前回の実装は成功を返せず、次の検査で失敗した。

```text
AssertionError: 1 != 0
Ran 1 test in 5.153s
FAILED (failures=1)
```

最初のfixtureはcache member名の誤りでcompileに失敗したため、再現結果には使っていない。
修正ではsocketを開き直す処理を除き、試行前と認証完了時のdumpを比較する方法へ置き換えた。
基準にないaddress、又はIFA_CACHEINFOの作成・更新stampが基準より新しいaddressを採用する。
既存addressのstampが同じか古い場合と、stampを比較できない場合は採用しない。
受信した時刻を取得時刻とみなさず、追加通知を待たなくても新しい取得をdumpで確認できる。
root側の停止時flushとlockは前回の修正を維持する。

`docker/msd-dev python3 tests/msd-network/run.py`は、残存addressを拒否する前回の試験を含めて成功した。

```text
Ran 46 tests in 25.270s
OK
```

QEMUは今回も再実行していない。これまでのQEMU結果を修正後の検証結果には読み替えない。

## 未確認

実機の無線、LCD、keyboard、物理SDと電源断は未確認。
QEMUの結果を実機の防御や遅延の証明とはしない。
