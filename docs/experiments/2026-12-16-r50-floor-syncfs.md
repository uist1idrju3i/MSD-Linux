# R50: 版下限保存のfilesystem同期をprogress内で待つ

- 日付: 2026-12-16
- 基準HEAD: `66bca74be952d3aec716aa1c035e2f5dae712741`
- branch: `devin/1797430410-boot-write-272`
- 前の観測: [task 73](2026-12-16-t73-boot-write-272.md)

## 目的と基準

利用者が選んだ案2に従い、`save_floor`の全callerで/dataの同期完了を待つ。
directory fsyncの後に既存の`msd-syncfs /data`を実行し、失敗を既存の`die`へ渡す。
同値の版下限、読取り、回復不要の起動には同期を加えない。
新しい保存先、権限、常駐処理、周期的な同期は追加しない。

採否の基準は次のとおりとした。

- hostでinit・raise・reconcileの同期順序、同期失敗のexit 2、同値時の非実行を確認する。
- S99の同期失敗で100%を表示せず、回復時の失敗とtrial時のrebootを区別する。
- 同じ旧seed・R47 rootfsで、回復progress後から40回の1秒pollと診断用syncfs後まで増分0。
- 同じdiskの通常再起動は全partitionのcounterが0。
- 既存test-ab.shのfresh・通常再起動を確認する。
  実RAUCのmark-goodと版下限引上げは、別のtrial fixtureで実行する。
- 状態遷移の確認として各条件1回。時間の分布や性能の改善量は主張しない。

## 全callerのprogress

製品の呼出し元を`board/`と`package/`で検索した。保存する入口は次の3経路だった。
更新入口の`check`と通常起動の`reconcile --check`は保存しない。
単体helperを手動で直接使うことは製品の操作入口ではなく、従来どおり案内しない。

| caller | progressの範囲 | 同期が失敗した場合 |
|---|---|---|
| `package/msd-data-unlock/boot-main.c:filesystem` → `init` | `command`が`Initializing version floor`のprogressを開始し、子の終了を待ってから終了表示する | 子の非0を負のerrorへ変換し、既存の初期化失敗へ戻す |
| `S99msd-health` → `raise` | `run_stage "Raising version floor"`が開始表示とtimerを作り、helper終了後に止める | stageを失敗にし、trialの既存reboot処理へ進む |
| `S99msd-health` → `reconcile` | `run_stage "Recovering version floor"`の開始からhelper終了まで | stageを失敗にし、RAM health.logを案内して非0で終了する |

`save_floor`はrename済みfileのdirectory fsyncに続けてforegroundで同期する。
同期失敗時にrenameを巻き戻すことや、古い下限が残ることは保証しない。
初期化側の既存の`Synchronizing data filesystem`も残す。
通常再起動でこの初期化経路は動かない。

## 入力と計測の範囲

kernel・seed・元rootfs・QEMU binary・開発imageはtask 73と同じhashを使った。
Buildroot 2026.11、Bootlin 2026.08-1 GCC 15.3.0、kernel 6.18.64-v8、
QEMU 11.1.3、Linux 7.0.0-48-genericである。
実行時のserial logにあるQEMU binaryの照合値は次のとおりだった。

```text
run-qemu: sha256 d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36  /usr/local/bin/qemu-system-aarch64
```

`output-kernel-hardening-product`を再利用し、reconfigure・製品全体の再buildはしない。
R47 diskから抽出・hash照合したrootfsの写しに、変更したrauc-versionだけを上書きして再packする。
計測用rootfsには従来のRAM snapshotとxtraceがある。製品のoverlayには入れない。

seedは初期化済みtest-only accountを持つ旧seedの新しいcopyで、
版下限1797332912に対してimage版は1797391217である。
新たなLUKS formatや明示Wi-Fi保存を回復測定へ混ぜない。
SDの親counterは512-byte guest sectorsで、SD/FTLの物理書込み量ではない。
QMP quitで止め、guest shutdownや実電断の確認とは扱わない。

```sh
docker/msd-dev tests/rauc-backend/run.sh
docker/msd-dev tests/rauc-update/run.sh
docker/msd-dev python3 tests/msd-network/boot_write_test.py
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- python3 tests/msd-network/boot_write_qemu.py --build output-kernel-hardening-product --seed output/wpa-2.12.2-hwsim/disk.img --reference output/r47-dual-product-02 --out output/r50-boot-write-01 --version-helper board/cardputerzero/rootfs-overlay/usr/libexec/msd/rauc-version
```

## 回復と通常起動の対照

変更前は`output/t73-boot-write-04/stale-seed/guest.log`を基準とする。
同じ旧seed・元rootfsで、変更後は`output/r50-boot-write-01`を測った。
変更前はcommit回数0のままfileの同期が終わり、後から1へ進んだ。
変更後はfloor-afterで既に1だった。

| 条件 | floor-before | floor-after | after-health | idle | 診断用syncfs後 | progress後の増分 |
|---|--:|--:|--:|--:|--:|--:|
| 変更前の回復 | 0 | 272 | 272 | 672 | 672 | 400 |
| 変更後の回復 | 0 | 672 | 672 | 672 | 672 | 0 |
| 変更後の同じdiskの通常再起動 | 保存なし | 保存なし | 0 | 0 | 0 | 0 |

変更後のguest.logで、floor-beforeは176〜177行、uptime 61.70秒で0、
floor-afterは204〜205行、65.60秒で672だった。
after-healthは38〜39行、68.82秒で672、
idleは278〜279行、140.27秒で672、
診断用syncfs後は291〜292行、143.02秒で672だった。
RAMの起動logを先に出し、その後health.logを出すため、行順は時系列ではない。

通常再起動はafter-health 64.99秒、idle 137.07秒、syncfs後140.00秒まで0だった。
全partitionとdm-0も0で、同期の追加による通常bootのwriteは観測しなかった。
以前の回復総量608・608・672のばらつきは残る観測であり、
今回の672を全条件で一定の書込み量とは扱わない。

## 実RAUCの確定とBの通常起動

```sh
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- python3 tests/msd-network/boot_write_qemu.py --build output-kernel-hardening-product --seed output/wpa-2.12.2-hwsim/disk.img --reference output/r47-dual-product-02 --out output/r50-boot-write-trial-01 --version-helper board/cardputerzero/rootfs-overlay/usr/libexec/msd/rauc-version --trial
```

この追加runはA回復・A通常再起動・B trial・B通常再起動の4 bootである。
Aの通常再起動の最終snapshotまでは測定窓とし、その後に
`T73_TRIAL_SETUP=begin`から`done`までの明示的なfixture設定を行う。
ここでbootstateをtrying=B、下限を1にし、同期して次のbootへ渡す。
fixture設定のwriteは通常起動の測定窓へ含めない。
B trialだけDTのtryboot=1を設定し、B通常起動は0に戻す。
S99・RAUC binary・backendは置換せず、製品のmark-goodとraiseを動かす。
署名bundleのinstall・readbackは行わず、pendingの状態をfixtureで作った試験である。

| boot | floor-before | floor-after | after-health | idle | syncfs後 |
|---|--:|--:|--:|--:|--:|
| Aの回復 | 0 | 672 | 672 | 672 | 672 |
| Aの通常再起動 | 保存なし | 保存なし | 0 | 0 | 0 |
| B trial | 282 | 954 | 954 | 954 | 954 |
| Bの通常再起動 | 保存なし | 保存なし | 0 | 0 | 0 |

B trialのserial 54〜60行で`Finalizing trial slot`、
61〜67行で`Raising version floor`の開始・経過・100%を確認した。
guest 95〜96行のfloor-beforeは61.98秒で282、
123〜124行のfloor-afterは65.28秒で954だった。
helperの`msd-syncfs /data`は121行にあり、下限は1から1797391217へ進んだ。
after-health 68.06秒からidle 135.16秒、syncfs後136.46秒まで954のままだった。

trialの総量954はp1の10とp7/dm-0の944だった。
mark-goodと版下限保存を含む値で、全量を版下限fileだけの書込みとは扱わない。
後続のB通常起動はafter-health 50.68秒からidle 117.14秒、
syncfs後120.04秒まで全partitionで0だった。

## 既存B-slot起動試験

`output-kernel-hardening-product/images/sdcard.img`を新しい
`output/r50-ab-image-01/disk.img`へcopyする。
既存の`rauc-writer-external.py:partitions`でstart/sizeを読み、
slot 5と6の容量を検査してから、同じ計測rootfs
`output/r50-boot-write-01/instrumented.squashfs`を両slotへ書き込んだ。
元のsdcardと製品build treeは変更しない。
旧account seedとは違い、元の未初期化dataからfreshの初期設定を行う。

```sh
OUTPUT_DIR=output-kernel-hardening-product QEMU_LOG_DIR=output/r50-ab-image-01/logs docker/msd-dev board/cardputerzero/qemu/test-ab.sh output/r50-ab-image-01/disk.img
```

```text
QEMU fresh reached ready after 448 seconds.
QEMU boot marker and login prompt found for root /dev/mmcblk0p6.
QEMU ready restart reached ready after 70 seconds.
QEMU boot marker and login prompt found for root /dev/mmcblk0p6.
```

freshの初期化でinitの経路を通り、login・sudo・/data health・slotを検査した。
rootfsに計測hookがある試験であり、計測hookのない製品全体の再build試験とは区別する。
QEMU同士を並行したため、ready時間を変更前後の性能比較には使わない。

## hostと採取の確認

`tests/rauc-backend/run.sh`はprocess scope 11件、health stress 7件、
image recipe 4件と、次の本体86件だった。

```text
Ran 86 tests in 14.702s
OK (skipped=1)
```

追加試験は3 commandの同期順序・正常終了・同期失敗と、同値・読取り時の非実行を確認する。
失敗時もrename後の新しい下限が読めることを確認し、巻戻しとは扱わない。
S99では回復・trialの両方でprogress開始を確認し、100%の不表示と既存の失敗処理を検査した。

```text
Ran 4 tests in 0.117s
OK
```

計測器は新旧のhelper末尾、同期後のsnapshot配置、空・不正入力と、
`--trial --boots 1`が入力を使う前に拒否されることを確認した。

`tests/rauc-update/run.sh`の7 groupは4・8・54・2・59・16・10件で全て終了0だった。
skipは計9件で、未設定のpatch済みhost RAUC等の既存条件による。
skipしたTLS/transport試験を今回の成功とは扱わない。
ShellCheck初回は`-x`なしでSC1091となり、sourceを追跡する`-x`で確認した。

```text
T73_QEMU phase=stale-seed status=0 seconds=153
T73_QEMU phase=same-disk-restart status=0 seconds=150
T73_QEMU phase=stale-seed status=0 seconds=142
T73_QEMU phase=same-disk-restart status=0 seconds=133
T73_QEMU phase=B-tryboot status=0 seconds=145
T73_QEMU phase=B-normal status=0 seconds=130
R50_DATA=PASS rows=337 runs=7 ticks=280 post_progress_delta=0 regular_boots=3 all_partitions=0 trial_mark_good=1
```

CSVは[全337観測](2026-12-16-r50-floor-syncfs.csv)をLFで保存した。
QEMUのstatusは採取完了を示す。増分0とtrialの完了は別に集計で照合した。
初回の集計はearly時点で未生成のdm-0を必須として停止した。
earlyだけ未生成を許容し、mount後は全partitionとdm-0を必須として再照合した。
rawを変更せず、tick 280行にsector・commit回数の欠損がないことも確認した。
計測器の正の対照は前の272→672、負の対照は通常再起動0を使った。

[JSON](2026-12-16-r50-floor-syncfs.json)に入力とlog hash、各runのmetadataを記録した。
初回採取後にcollectorへtrialを加えたため、最初のcollectorは保存したmetadataのhashへ
一致する写しを復元して保管した。同期を含む製品helperのhashは両runで一致する。
raw、計測script、基準HEAD上で使った集計scriptは59 fileのarchiveにも保管した。
全memberを読み直し、元fileのSHA-256と照合した。

```text
output/r50-floor-syncfs-evidence-01.tar.gz
sha256 bcb9fe8c0304226381b52480a07ccadaca27f0e483df373b8ab929ed2d560e9d
```

R50の同期窓は対応済みとする。通常bootの不要な同期は追加しない。
実SD・FTL・電断、実機LCDでの表示、kernel request単位の内訳は未確認である。
他の保存経路全体の遅延transactionが解消したとは扱わない。
push後のCIはこの記録に含めない。
