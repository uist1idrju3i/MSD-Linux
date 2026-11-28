# LUKS2起動の中断境界とcommand出力FD

[実験一覧](README.md) / [段2の起動接続と段3の初回計画](2026-11-28-data-boot-qemu.md) / [設計の正本](../design/data-unlock.md)

## 目的と判定

PR C段3の機能試験である。初期化中の停止・失敗で後続処理を実行せず、
次回の起動が実際のheader・labelに従うことを確かめる。
初回計画の64境界と追加12試験を、commandのFD修正後にすべて実行し直した。
修正前の27成功は最終結果へ流用しない。

後のReviewで、health負対照がmount失敗を見逃し得る検査だったと分かった。
mount成功とhealth拒否を分離した再実行は[Review確認](2026-11-28-data-boot-review.md)へ記録した。
以下の当時の生の値と元CSVは変更しない。

採否基準は初回計画から変えない。指定hookへの到達、注入後の後続操作なし、
S02からの後続initなし、再起動分類の一致、QMP quit、終了値0、reap、
fallbackなしをすべて要求する。分類の照合にはdiskの写しを使い、
hostのlibcryptsetupによるheaderの自動修復を元diskへ反映させない。
性能比較ではなく到達・停止・分類を調べるため、各組合せは1回である。

## 固定した条件

| 項目 | 条件 |
|---|---|
| sourceの基準 | 段2の`b06e5c0636255f97a3f43e808a16bc8131066636`。この記録と同じcommitの製品FD修正・試験sourceを適用 |
| host・container | Ubuntu 26.04.1 LTS、Linux 7.0.0-44-generic。開発containerはDebian 13 |
| 開発image | `msd-dev:work-pr-c`、ID `sha256:25d11254b14a76bfb459001d44ad7bba2351aaa9016268f8e4c29df2bcf72a79` |
| QEMU | 11.1.3、raspi3ap、512 MiB、icountなし。1本ずつ実行 |
| Buildroot | 2026.08.2、`bbbdab36565d4941b6b0449a0eedb5aac8a10c2e`、出力先`O=output` |
| target | GCC 14.3.0、Linux 6.18.64-v8、cryptsetup 2.8.9 |
| build状態 | 段2のwarmな`output`を再利用。`msd-data-unlock-rebuild`後にimageを再生成。reconfigureなし、`BR2_JLEVEL=2` |
| ccache | 有効、clone内の`.ccache`。開始前統計は未取得。build後はcacheable 16,934、hit 2,656、miss 14,278。build性能の比較には使わない |
| 変更する写し | hookと診断は試験rootfsだけ。試験rootfsからS10mdevを除去。製品rootfsのA/B一致・hook不在をbuild時に検査 |
| 秘密 | PIN・recoveryはRAMだけ。受信を全検査してから初回表示の値を除いて保存。値・鍵のhash・RAM snapshotを保存しない |
| 期限 | 各boot 1800秒、QMP終了5秒。個別commandの期限も保持。失敗を単純再試行しない |

実際のcompilerのversion文字列は
`aarch64-linux-gcc.br_real (Buildroot 2021.11-18033-g83947c7bb6) 14.3.0`。
Buildroot本体の版と区別する。cryptsetupはbuildの`PACKAGE_VERSION`、
target libraryの版文字列とhashを保存した。
rawの`fixed-scripts-01/environment.json`、`host-os.txt`、
`ccache-postbuild.txt`と各serial logに条件を残す。

### 入力のhash

| 入力 | SHA-256 |
|---|---|
| QEMU binary | `82248f8b0b31dcdc63d59c3f21b1f57a74e3f57346c582d740d33c0e8edcef04` |
| kernel Image | `d73272ae0abaa18fb384e82b74a1d6d5007905897d2c9b1dfd4a179f6a285d83` |
| 製品rootfs | `c75d063dcb5a46b419a50f3859950ee38884ad05c56de286b87f5fb9f4f06a9a` |
| 製品sdcard | `e6ec2e2742775752e9927562f482f2098ebc684e7d26401ac2d06ecd5712b818` |
| 試験rootfs | `0995c842476ffab6f339783ef446b9fb2e2ae5cd757785c7380fe42470523110` |
| 最終fixture | `7a1dd218f1d3312eb91afcc58a40d389c00be054ad94e6cde02bbc2cb1accdfb` |
| 製品boot-main.c | `e7a9649d20e404181712a52b7e5b0de3c986a299f09b4d88333045103712ea82` |

DTBの変更後hashは各serialの`run-qemu: sha256`にある。
最終fixtureの`build.json`は製品A/B一致、製品hook不在、試験だけのmdev除去が
すべてtrueである。製品のhashと試験用のhashを取り違えない。

## sfdiskの診断と局所修正

修正前のmatrixは`pin-slot.after.1.fail`の指定hookより前で停止した。
`grow.before.1`の後、実sfdiskが失敗し、formatへ進まなかった。
1800.433秒でhook待ちが期限超過になった。旧結果は失敗のまま保存する。

BLKRRPARTのEBUSYと、command全体の失敗は別である。
guestは同じmmc diskのp5をrootとしてmountし、coordinatorもp7を開いている。
使用したkernelの`disk_scan_partitions()`は開いたpartitionがあるとEBUSYを返す。
util-linuxの`sfdisk`はtable書込み後の再読込み失敗を警告し、その戻り値自体は
write処理の失敗にしない。一方、終了時にstderrのstdio errorがあると失敗する。
`--no-reread`は最初の使用中検査を省く指定で、書込み後の通知を省く指定ではない。
後続の`partx --update`が拡張したgeometryを個別にkernelへ反映する。
対応するkernel・util-linux sourceの抜粋もrawへ保存した。

試験専用interposerは実ioctl・実stdioを呼び、その結果とerrnoを記録する。
警告直前にTTYの出力を2秒止めてqueueを埋め、出力待ちを再現した。
ioctlやstdioの戻り値を置き換えない。helperのredirectによりsfdiskのstdoutは
blockingの`/dev/null`となり、比較するFDの差はstderrだけである。

最終診断06の生の値は次のとおり。`errno=16`はEBUSY、`11`はEAGAINである。

| 対照 | 秒 | stdout flags | stderr flags | BLKRRPART | 警告fputs | stderr ferror | native終了値 |
|---|---:|---:|---:|---|---|---:|---:|
| nonblocking継承 | 340.878 | 131073 | 133122 | -1、errno 16 | -1、errno 11 | 1 | 1 |
| 別openのblocking | 335.263 | 131073 | 131073 | -1、errno 16 | 1、errno 16のまま | 0 | 0 |

両側で同じEBUSYを観測し、blocking側だけで正常終了した。
これに基づき、製品の`boot-main.c::command()`は子processで固定端末を
別にblockingでopenし、stdout・stderrへ渡す。親の対話FDはnonblockingのまま。
dupしたFDのflag変更で親へ影響させず、open失敗・command失敗では停止する。
再試行や製品checkerのallowlist追加では直していない。
host回帰は通常出力、空出力、open失敗、子の失敗、nonblocking負対照を通した。

旧1回の失敗そのもののerrnoは採取していないため、旧失敗の原因を確定とはしない。
実sfdiskで同じ失敗の仕組みを再現し、欠陥を修正したことと、旧失敗caseが
修正後に365.259秒で指定hookまで進んで合格したことを区別して結論とする。

## 修正後の結果

[全試行CSV](2026-11-28-data-boot-interruption.csv)は111行で、最終76行だけを
`selected=True`とする。旧試行35行も削除せず、失敗・予備確認として残す。
case、合否、秒、観測・期待状態、boot数、終了状態、error、CI案、fixture hashを含む。
最終76件はすべて成功、152起動はすべてQMP quit・終了値0・reap・fallbackなし。
合計34,599.935秒、うち64境界は29,787.567秒であった。

### 64境界

各数値はcase全体の秒。各行は前stop・前fail・後stop・後failの4件を表す。
PINからformat前までは再起動でempty、format後からready前まではpending、
ready後とready-fsyncの前後はreadyだった。同じbootでは失敗後に再試行しない。

| 境界 | 前stop | 前fail | 後stop | 後fail | 合否 |
|---|---:|---:|---:|---:|---|
| pin | 664.565 | 662.667 | 665.872 | 660.636 | 4/4成功 |
| recovery | 667.38 | 667.281 | 667.979 | 663.064 | 4/4成功 |
| grow | 666.041 | 662.122 | 669.067 | 676.1 | 4/4成功 |
| format | 668.257 | 593.548 | 360.077 | 367.254 | 4/4成功 |
| pin-slot | 369.343 | 345.216 | 364.568 | 365.259 | 4/4成功 |
| slot-add | 374.041 | 369.32 | 377.182 | 380.393 | 4/4成功 |
| open | 379.508 | 381.033 | 434.739 | 419.266 | 4/4成功 |
| mkfs | 424.934 | 422.775 | 428.878 | 425.143 | 4/4成功 |
| mount | 432.975 | 433.396 | 424.915 | 426.851 | 4/4成功 |
| directory | 428.05 | 429.525 | 441.842 | 428.971 | 4/4成功 |
| sync | 424.013 | 425.569 | 423.021 | 425.947 | 4/4成功 |
| slot-check 1 | 397.168 | 394.465 | 402.229 | 400.314 | 4/4成功 |
| slot-check 2 | 423.798 | 416.28 | 415.348 | 422.156 | 4/4成功 |
| slot-check 3 | 430.126 | 426.052 | 430.01 | 425.821 | 4/4成功 |
| ready | 423.565 | 427.834 | 423.529 | 427.411 | 4/4成功 |
| ready-fsync | 427.391 | 429.28 | 427.092 | 429.115 | 4/4成功 |

### 追加12試験

| case | 秒 | boot数 | 確認したこと（すべて成功） |
|---|---:|---:|---|
| pending | 502.976 | 2 | 新PIN2回・新recovery、旧PINと旧recoveryの拒否 |
| recovery-only | 563.38 | 4 | slot 0なしから復旧。slot 1のfingerprintとdataを維持、新PINで再起動 |
| pin-ten | 552.891 | 3 | 空入力は数えず、9回ではslot 0維持、10回目だけ削除、recoveryから復旧 |
| grow-tail | 732.713 | 2 | grow後・header前で停止し、N以降のnonzeroを残して初期化できる |
| gate | 43.618 | 1 | 最終fixtureでPIN・format・mapperなし、対象diskのhash不変 |
| health-busy | 460.586 | 2 | mdevなしでmount。別Btrfs・ext4・ready markerなしを拒否、同一mapperのdm-N表記を受理 |
| unknown-tail-nonzero | 328.068 | 1 | N内後方のnonzeroをemptyとせず停止、formatなし |
| unknown-incomplete-header | 30.946 | 1 | 不完全headerをformatせず停止 |
| unknown-both-headers | 438.627 | 2 | 両header破損をformatせず停止 |
| unknown-unknown-label | 471.049 | 3 | 未知labelをformatせず停止 |
| unknown-read-eio | 26.886 | 1 | coordinatorのread境界にEIOを注入して停止、formatなし |
| grow-notify-failure | 660.628 | 2 | sysfsでなく実geometryの不一致でkernel通知を失敗させ、後続なし・再起動emptyを確認 |

healthのcommit・rebootは試験stubである。genuine notification failureは
tableを既存kernel partitionと競合する位置に変え、実partxとgeometry検査を通す。
helper自体を失敗stubへ置き換えた試験ではない。

## CIで回す範囲の案

段2で必須化したfresh・ready再起動・A/B・GPIO6は維持する。
追加する案はCSVの`per-pr-proposal`の6件で、gate、pending、recovery-only、
health-busy、sync後fail、ready-fsync前failである。実測合計2,425.787秒、13 boot。
初期化・認証・mountの実接続、無書込みgate、同期後停止を毎PRで確認する案とする。
これは独立fixtureを使った現runnerの約40.4分であり、共有して短縮した値ではない。
この段で重いmatrixをworkflowへ追加したわけではない。

残る70件はmanual・定期試験とし、helper・kernel・cryptsetup・layoutの変更時と
release前には全件を回す案とする。全76件は約9.61時間なので、単一の通常の
6時間CI jobへは入れない。境界ごとの4件などへ分割し、各hostはQEMU1〜2本を上限とする。
誤PIN10回と破損全組合せはhost回帰を毎回回し、実guestの網羅は定期側に残す。

bootの実測最大は413.901秒で、1800秒の期限に近いbootはなかった。
個別command・QMP終了の残余秒は記録しておらず、余裕を定量化したとはしない。
同じhostの別実験と容量回収の負荷を含むため、実機のArgon2時間や性能値へ転用しない。

## 失敗した試行と容量回収

- 旧matrix01：27成功の後、実grow失敗で停止。成功も最終件数へ混ぜない。
- pilotのprobe01/pin.before.1.failはValueError、functional01/pin-tenはTimeoutErrorで不合格。元の結果を残し、後の予備確認や最終結果で上書きしない。
- 診断01：停止marker待ちが合わず中断。QMPで終了・reapした記録を保持。
- 診断02：EAGAINを再現できず失敗。診断03：native失敗を再現したが、負対照の停止行をharnessが拒否。
- 診断04：Guestに未対応の引数を渡してlaunch前にTypeError。診断05で両対照が成功し、製品修正後の診断06でも取り直した。
- 旧host runner01/02：fake imageの長さ・zero入力位置が不適切で失敗。製品のlayout検査は迂回せずfakeを修正。最終runner04は16 suiteすべて成功。
- 容量回収01：変化中の全体CSVも保存対象にしたため、tar読戻しhashの不一致で安全停止。該当imageは未削除。停止後に確定caseの証拠だけを対象とし、回収02を完了。初版helper・失敗logも保持。

容量制約の追加後はstage3出力全体でも15 GBを下回るように監視した。
不要imageはserial・process等のtar読戻し照合とfull SHA-256保存の後にだけ削除する。
使用中caseと元fixtureは保持し、試行12のclone・image・出力には触れない。
回収03までに計227 image、11,885,461,504 allocated bytesを回収した。
各imageの元path・論理長・実block量・hash・保全capsuleはrawの
`pr-c-stage3-retained-evidence-01/image-retention.jsonl`にある。
削除済みのraw imageを公開証拠から取得できるとはしない。

## 再実行と証拠の取得

以下はrepo rootから実行する。出力先が存在したら別名へ変え、上書きしない。
製品を上記条件でbuildした後、試験専用fixtureを作る。

```sh
MSD_DEV_IMAGE=msd-dev:work-pr-c docker/msd-dev output/host/bin/fakeroot -- \
  python3 board/cardputerzero/tools/bench/data-boot-acceptance/build.py \
  --destination output/data-boot-fixture-new
MSD_DEV_IMAGE=msd-dev:work-pr-c docker/msd-dev \
  python3 board/cardputerzero/tools/bench/data-boot-acceptance/run.py \
  --fixture output/data-boot-fixture-new/sdcard.img \
  --destination output/data-boot-matrix-new --jobs 1
```

診断は別のdestinationで`build.py --sfdisk-diagnostic`を付け、同directoryの
`diagnose.py --fixture <fixture> --destination <new-directory>`を実行する。
公開のcase名だけを選び、PINやrecoveryをCLI・環境変数へ渡さない。
実行したsource一式とhashはrawの`pr-c-stage3-fixed-scripts-01`へ保存した。

証拠は同じrepoの`data/data-boot-experiments`へ保存する。
固定commitは`5b0d222735cc0c860889c60f42cff924e2dc21b5`、主archiveのSHA-256は
`6f4e9dde083b99d4829393011eb404040e038bbe989600cdcead6ae9cc7e71d8`。
manifestは全memberのhashを持ち、archive作成後に全memberを読み戻して照合した。
段2のarchiveも同じ場所に置く。最終文書検査の追加保存は同branchの
`SHA256SUMS`で照合する。

```sh
git fetch origin data/data-boot-experiments
mkdir -p output/data-boot-evidence
git show 5b0d222735cc0c860889c60f42cff924e2dc21b5:experiments/2026-11-28-data-boot-qemu/stage3-evidence.tar.gz \
  > output/data-boot-evidence/stage3-evidence.tar.gz
sha256sum output/data-boot-evidence/stage3-evidence.tar.gz
git show FETCH_HEAD:experiments/2026-11-28-data-boot-qemu/SHA256SUMS
```

rawはarchive内の`raw/output/pr-c-stage3-*`にあり、各caseのserial・process・result、
plan、fixture build metadata、診断全試行、全host runner、source、容量回収記録を含む。
段2のarchiveは同commitの同directoryにある`stage2-evidence.tar.gz`であり、
hashは段2記録の`936cf9385bdc9adf04b64027de635a375b5c8123f355015f1087faf1442dfd4d`。

## 未確認と結論の限界

この条件のQEMUでは停止・復旧・healthの接続が期待どおりだった。
LCDの目視、内蔵keyboard、実SD・FTL、実電源断、firmware tryboot、
実機のArgon2時間は未確認である。QMP停止は実SDの電断を再現するものではない。
製品TTY画面は視覚的に未検証。全storage optionや旧benchmark測定系の再設計、
idle時の実機書込み量、offline総当たり・rollback対策を達成したとはしない。
