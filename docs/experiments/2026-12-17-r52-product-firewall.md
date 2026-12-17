# R52: 毎回取得するC版firewall検査の製品化

## 計画

基準は`e1829f15958684cdaead7fa945d57946c6c17643`。
[fixture試作](2026-12-17-r52-firewall-cost.md)を製品へ移す。
入口とcaller、構造判定、ready/blocked、直接呼出しの10秒制限を維持する。
monitorの稼働中2秒、起動時5秒を最大2回の期限は変更しない。

製品は毎回新しいlibnftables contextでrulesetを取得し、contextを破棄する。
cache、検査省略、fail-open、永続診断は追加しない。
loadも同じC入口にまとめ、blocked設定、読込み、再検査、ready発行の順序を保つ。
読込みと再検査にはそれぞれ10秒watchdogを適用する。

採否基準はfull host試験とfull製品buildの成功、逐次dualのflush/kill閉鎖、
6並行全件の接続成功・検査子の2秒killなし、測定区間の書込み増分0。
通常bootはfreshと再起動を1組行う。
製品checkは逐次1 guestと6並行で各6回測定し、round 0をwarm-upとして保存する。
主分布は各guestの残り5回。2秒を超える標本があれば採用前に再評価する。
monitorはfixtureの写しだけにRAM時刻診断を加える。
firewall実行fileは製品image内のものをそのまま使い、SHA-256で照合する。

## build出力先

要求された`output/Makefile`は存在しないため、既存の実Buildroot出力先
`output-kernel-hardening-product`で`msd-network-rebuild`と全体`make`を実行する。
最初のrebuildは終了0だが`.files-list*.before`欠落を通知した。
開発containerとconfigの読込みを確認した上で、Buildrootのconfigure段階だけが
before統計を作成し、install後に削除する実装を確認した。
製品やvendorを変更せず`msd-network-reconfigure`で統計の基準を再作成し、
その後の全体buildでimageを作る。初回logも保存する。

## 実装とcaller

`package/msd-network/firewall.c`を`-lnftables`でlinkし、従来の
`/usr/libexec/msd/msd-firewall load|check`へ0755で置く。
引数の個数・名前が違えば終了1、検査成功だけ終了0。
`nftables`をpackage依存へ明記し、Kconfigのwcharとkernel header条件も合わせる。
defconfigのnftablesは既に有効で、JSON/Python追加は不要である。
libraryとCLIの固定版は1.1.7のままで、依存の版は更新しない。
代替品・build option・24 flags・26公開関数の採否は
[部品の調査](../research/component-options/nftables.md)に記録する。

loadは0700のRAM directoryでreadyを消してblockedを作る。
設定読込みとfreshな再取得が成功してからreadyをrenameし、blockedを消す。
checkはreadyが通常fileでblockedが存在しない場合だけfresh取得する。
context・buffer・実行・allocation・判定の失敗を拒否する。
watchdogはcontext作成前からfree後までを覆い、継承したSIGALRM blockも解除する。
loadと再取得は旧timeoutと同じく別の10秒で、合計10秒へ短縮した意味ではない。
signal中断は終了1、marker書込みでsymlinkを辿るopenは拒否する。
出力bufferとmarkerはRAMだけで、snapshot一時fileも不要になる。
新しい常駐processや永続診断は追加しない。

述語はtable・chain・hook・priority・policyだけを旧AWKから移す。
rule本文だけの変更は従来も今回も完全比較しない。
旧AWKとshell原本はtestsへ保存し、製品imageにはAWK判定fileを残さない。
`rg`でpackage・board・testsのcallerを確認した。
monitor、network/time/DNS launcher、S35・S40・S45・S47・S48・S99は
同じ絶対pathを呼び、msd-wifiはmonitorの接続gateを経由する。
callerコードとmonitor本体の差分は0。
稼働中2秒、起動時5秒を最大2回、startup clientの25秒も維持する。
setuid・file capabilityは追加しない。S35/S45のprogressと停止処理も変えない。

216入力のAWK対Cの差分試験をfull host suiteから実行する。
偽libnftablesでcontext・buffer・取得・NULL/空出力・load再検査の失敗を調べ、
load失敗のreadyなし・blockedありを確かめる。
初期化・list・load・freeの停止、既定10秒の実時間、継承したsignal mask、
signal中断、marker失敗も試験する。短縮watchdogだけの確認ではない。
旧計測器にはAWK参照をRAM fixtureへ同梱し、製品AWK pathへの依存を除く。

## 条件と再現手順

sourceは上記baseに製品化差分を加えたもの。
GCCはBootlin 2026.08-1の15.3.0、製品はBuildrootの`-Os`を使う。
QEMUは11.1.3、kernelは製品buildの`images/Image`。
入口は14,112 bytesで、`libnftables.so.1`依存とpackage一覧も照合した。
RSSは未計測。inputのhashとtool情報は証拠の`r52-product-inputs.json`に置く。

```sh
docker/msd-dev make -C output-kernel-hardening-product msd-network-rebuild
docker/msd-dev make -C output-kernel-hardening-product msd-network-reconfigure
docker/msd-dev make -C output-kernel-hardening-product
docker/msd-dev python3 tests/msd-network/run.py
docker/msd-dev python3 tests/msd-network/dual_qemu.py \
  --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim \
  --seed output/wpa-2.12.2-hwsim/disk.img --auth wpa2 \
  --out output/r52-product-dual-01
OUTPUT_DIR=output-kernel-hardening-product \
QEMU_LOG_DIR=output/r52-product-boot-01 \
  docker/msd-dev board/cardputerzero/qemu/test-boot.sh
```

load対照は次を逐次1回、続いて6 process同時に実行する。
逐次subnetは172.30.190.0/24、6並行は197〜202の第3 octetを使う。
並行出力名は`r52-product-parallel-07`〜`12`。
各runのDocker network、server群、disk、outputは別にする。
5秒ごとのhost観測で同時QEMU数とCPU ticksも保存する。

```sh
python3 tests/msd-network/dual_nts_qemu.py \
  --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim \
  --seed output/wpa-2.12.2-hwsim/disk.img \
  --ntpd output/nts-work/host-tools/sbin/ntpd --auth wpa2 \
  --holdover-config baseline --holdover-startup-only \
  --holdover-monitor-diagnostics --holdover-product-checks \
  --subnet 172.30.190.0/24 --out output/r52-product-sequential-01
```

fixtureのmonitor写しだけにcheck開始・終了・期限のRAM診断を加える。
native firewallはbindで置換せず、製品rootfs・targetとのhash一致を確認する。
monitorの写しとbenchmarkはfixture既存の`-O2`で、製品monitorとの
bit単位の一致は主張しない。逐次dualとbootは製品monitorのままである。
round 0と失敗も保存し、主分布からは事前指定のround 0だけを外す。
故障のpolicyはinput chainをacceptへ変える条件で、rule本文の全変更ではない。

## 逐次回帰と通常boot

full dualは931秒で終了0、flushとmonitor killの双方でnetworkを停止した。
有線・Wi-Fi切替、誤password、保存復元、lease更新を含む全stepが成功した。
明示保存の窓でcounterは1344から2224 sectorsへ進む。
通常区間の`DUAL_WRITE`は各窓の基準から増分0で、保存を含む全区間が0とはしない。
公開DNS/NTSへの接続成功をこの回帰試験から保証しない。
通常bootはfreshが409秒、同じdiskのready restartが72秒でreadyとloginへ到達した。
両processのreturncodeは0で、強制停止fallbackはない。
freshの初期化を通常運用のwrite 0と扱わない。
raw logは`output/r52-product-dual-01/`と`output/r52-product-boot-01/`に保存する。

## 失敗と採取器

初回rebuildの統計欠落は上記のとおりで、最終package一覧にはC入口を含む。
集計器初版はT75用の`stage=2 passed=1`を要求し、
guest終了0でも`missing successful connects`で拒否した。
実helperの`HWSIM_CASE ... status=PASS`を3件要求する形へ直した。
逐次logのcase fieldが`ca`と欠けた箇所もあるため、field名だけの一致は要求しない。
helperのPASSと各admin stepの終了0を根拠とし、欠けた文字は復元しない。

最初の6並行commandは`--holdover-startup-only`を落とし、
argument guardが6件とも終了2で拒否した。QEMUは1台も起動していない。
log 01〜06とprocess結果を保存し、必要なflagを加えた07〜12を実測対象にする。
実行中のfixture scriptは編集しない。

07〜12は全て終了0だったが、集計初版は12のmonitor budgetで再び拒否した。
raw logの2543行は`48_MONITOR`と先頭のRだけが欠け、
pid・uptime・call・budget値は残る。直後のdoneは1208ms、正常終了である。
採取済みlogは変更せず、この観測済みのtagも認識する回帰試験を加える。
欠けたbudget値を補ったり、対応のないdoneを受け付けたりはしない。

## 測定結果

[CSV](2026-12-17-r52-product-firewall.csv)にwarm-up・負の対照も含む全161行、
[JSON](2026-12-17-r52-product-firewall.json)に7 guestの結果とinput/logのhashを置く。
argument guardで起動しなかった01〜06はCSVのguest数には含めず、logを証拠へ保存する。
6 QEMUが同時に存在した観測は110回、最初から最後の間隔は548.889秒である。
guestが逐次になっていた、という説明への対照とする。

各guestの主分布は5回。時間はms、counterはbenchmark前 / 故障試験後のsectors。

| run | 全体秒 | 最小 | 中央値 | 最大 | counter |
|---|---:|---:|---:|---:|---|
| sequential-01 | 267 | 142.388 | 163.919 | 212.376 | 1344 / 1344 |
| parallel-07 | 565 | 861.298 | 891.991 | 1022.853 | 1344 / 1344 |
| parallel-08 | 564 | 830.061 | 983.092 | 1125.805 | 1344 / 1344 |
| parallel-09 | 565 | 851.725 | 989.993 | 1227.983 | 1344 / 1344 |
| parallel-10 | 567 | 971.429 | 1096.606 | 1129.046 | 1344 / 1344 |
| parallel-11 | 567 | 751.369 | 853.679 | 909.825 | 1344 / 1344 |
| parallel-12 | 561 | 867.713 | 1048.586 | 1188.012 | 1344 / 1344 |

### 前後比較

各欄は中央値 / 最大、単位ms。原本と試作は前回R52の履歴値で、
今回とimage全体が同じA/Bではない。今回の2秒への余裕は独立に判定する。

| 条件 | 原本shell | fixtureのC試作 | 製品C |
|---|---:|---:|---:|
| 逐次・各5標本 | 800.734 / 820.555 | 241.808 / 287.276 | 163.919 / 212.376 |
| 6並行・各30標本 | 3817.256 / 4333.196 | 1083.458 / 1327.634 | 980.824 / 1227.983 |

製品checkの6並行分布は最小751.369、P95 1161.477、最大1227.983ms。
P95は並べた標本の両端を含む線形補間で、実機の確率分布を推定した値ではない。
7件のwarm-upの最大も962.470msで、全42標本が2秒未満だった。
主標本最大から2秒までは772.017msの余裕がある。

monitor経由の正常検査は逐次9件、並行54件で、後者の最大は1218ms。
そのうち稼働中の2秒検査だけでは並行18件、最小622、中央値873、
P95 1062.9、最大1102msだった。残りは起動時検査である。
負の対照による失敗はCSVへ残し、正常時間の分布へ混ぜない。
7 guestで期限切れの`call=SIGKILL`は0件。
各guestで最初の接続と2回の故障復帰接続が成功し、合計21回だった。
input policy変更・flush・monitor killは各7件ともnetwork停止を確認した。
before counterをbenchmark前へ置いたので、この42回も含む区間で増分0である。

### 検査出力

```text
Ran 123 tests in 97.303s
OK
R52_PRODUCT_DATA runs=7 failures=0 rows=161
R52_PRODUCT_VERIFY=PASS runs=7 closed_faults=21 connects=21 write_delta=0 deadline_kills=0 hashes=matched
R52_LOAD_OVERLAP samples=110 min_seconds=548.889 qemu_count=6
R52_BUILD_VERIFY=PASS native_link=libnftables.so.1 file_inventory=contains_firewall final_package_warnings=none
R52_LIBNFTABLES_API flags=24 functions=26 missing=0
```

full suiteに216入力のclassを明示登録し、旧fixtureのAWK同梱も回帰試験へ加えた。
補助照合の初版はCSVのkindをfaultと誤記して停止したが、
実際のgateへ修正して21件を照合した。初版logも保存する。
dual hostは28件、R48 hostは14件が成功した。
製品とimage内の入口はSHA-256が一致し、次の値だった。

```text
msd-firewall: 32a93d7d5a3af9a5257ca55b087d50eb237adf80000056daa78a4b1c7a92cc3a
rootfs: bad65c00602857a430a2da121519de7a32774b35767b7a959c5abc44d46dfe20
```

採用条件を今回のQEMU条件で満たしたので製品へ移す。
R52は製品化済み・実機未確認とし、monitor期限延長は不要と判断する。

文書のlinksはerrors 0、sizeは505 files、変更31 filesのJISはerrors/warnings 0。
各検査器の試験とexperiment-index試験も成功した。
indexの2本は実行属性がないためbashで実行し、modeは変更しない。
yomiyasuは編集9文書で実行した。新規本文の候補は用語「版」の1件で、
固定versionの意味として維持した。索引のリスト比率と既存の用語も残す。
意味・読みやすさの自動合格とはしない。sizeの既存警告も残る。

証拠は`output/r52-product-firewall-evidence-01.tar.gz`、243 files、474,747 bytes。
private keyとdisk imageは含めず、source、生成した診断source、log、
host同時数、configとinputのhashを収める。
SHA-256は次のとおり。

```text
52fc56b23b08557e8fd1c305a4293e5225bdf87c0f1f7a80ab51ea20206cb0f4
```

## 未確認

実機・SD/FTL・電断・LCD・keyboard・I2C・trybootは未確認。
旧task 68には内部traceがなく、同じ内部原因だったとは判定しない。
rule本文の完全性強化と実機負荷の受入れは別に残す。
