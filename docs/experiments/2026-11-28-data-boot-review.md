# LUKS2起動のReviewで見つかった確認漏れ

[実験一覧](README.md) / [中断境界](2026-11-28-data-boot-interruption.md)

## 目的と試験前の条件

PR #316の起点は`be0fb127e0018638375c956d72e330b8b6b6988d`。
GPIO6のsmokeがSysRq-U要求だけで成功していた点と、health負対照のmount失敗を
誤って成功扱いにできる点を別々に調べる。各対照は到達・停止の機能確認を1回行い、
性能の比較には使わない。元の76件の証拠は上書きしない。

開発imageは`msd-dev:work-pr-c`、Buildroot出力は既存のwarmな`output/`を使う。
版・kernel・compilerは[中断境界の固定条件](2026-11-28-data-boot-interruption.md#固定した条件)と同じ。
製品のpowerfail通知scriptだけを変更した後にimageを再生成する。
試行12のclone・image・出力には触れず、QEMUは直列に実行する。

採否基準は、GPIO6を認証後に注入し、`/data`のBtrfs mountが`ro`となり、
書込みも失敗すること。SysRq-Uや`Emergency Remount complete`だけでは合格にしない。
旧製品では追加した検査が失敗し、修正後では成功することを確認する。
healthは別Btrfs・ext4それぞれのmount成功後に、独立したhealth commandが失敗することを要求する。

## GPIO6で残ったread-write mountと修正

固定kernelの`fs/super.c`にある`do_emergency_remount_callback()`は
`sb->s_bdev && !sb_rdonly(sb)`の場合だけread-onlyへ切り替える。
Btrfsの`btrfs_get_tree_super()`は`set_anon_super_fc`でsuperblockを作る。
初回mountでは`s_bdev`を設定せず、Btrfs内のdevice交換時の更新も既存の非NULL値が条件である。
下層がdm-cryptでもBtrfsのこの経路は変わらない。

製品driverはPOWERFAIL uevent、各mountpointのsync、SysRq-Uの順に処理する。
旧smokeはeventとSysRq-Uの要求を待つだけだった。
旧imageを新しい検査で起動すると、`Emergency Remount complete`の後にも
`/dev/mapper/msd-data /data btrfs rw,...`が残り、15秒待ってもSTATUSは1だった。
通知未到達やSysRq-Uの未完了を、今回のread-write残留の理由にはできない。

修正は既存のmdev通知先`powerfail-notify`に限定した。
backgroundの`sync`の後、通常の`mount -o remount,ro /data`を呼ぶ。
失敗は成功のlogと分ける。vendorやkernel patchは変更しない。
smokeではBtrfsの`ro`を待ち、その後の書込み失敗を要求する。
host側もmount表を再検査し、SysRqの文言だけ、空結果、失敗status、rw、別filesystem、重複mountを拒否する。

| 対照 | fresh | ready再起動・注入 | GPIO6後の`/data` | 結果 |
|---|---:|---:|---|---|
| 旧製品＋新検査 | 415秒 | 所要時間は未記録 | Btrfs `rw`、STATUS=1 | 意図した負の対照。終了値1 |
| 修正後の製品＋新検査 | 406秒 | 43秒 | Btrfs `ro`、書込み失敗、STATUS=0 | 成功、終了値0 |

修正後の2起動はQMP quit・reap・終了値0・fallbackなし。
負の対照のfreshは同じ終了条件を満たしたが、再起動側は検査失敗後にSIGTERMで回収した。
負の対照を正常終了の試験へ混ぜない。PIN・recoveryの漏洩検査は両対照とも成功した。
製品rootfsから取り出した通知scriptも、修正したsourceと一致した。

入力のSHA-256は次のとおりである。kernelとQEMU binaryは前段の固定条件から変わらない。

| 入力 | SHA-256 |
|---|---|
| 修正後の製品sdcard | `c6a00cd63df7eafb2464500cdacbc94ae4c27af2f6cb94741e9ca3f9c40084d4` |
| 修正後の製品rootfs | `d5700faf8602b93d314d27395649a6177c5fe0a34baf8693748ae6aad0df60f3` |

```sh
MSD_DEV_IMAGE=msd-dev:work-pr-c docker/msd-dev make -C output
MSD_DEV_IMAGE=msd-dev:work-pr-c QEMU_LOG_DIR=output/pr-c-review-01/positive-gpio \
  docker/msd-dev board/cardputerzero/qemu/test-powerfail.sh --smoke
```

出力先は未使用の名前にする。旧製品の負の対照は、image再生成前に同じ新検査を実行した。
旧imageのhash照合後に再生成を始めた。warm出力を再利用した機能確認であり、build時間の比較はしない。

関連host検査は`tests/qemu-boot/run.sh`の24試験が成功。
通知scriptのtestはsyncとremountの順、mount終了値0・1・32の成功／失敗logを検査する。
初回host検査はtest専用PATHから`sh`を見つけられず失敗したため、testの起動先を`/bin/sh`へ直した。
失敗logも保持する。ShellCheckは終了値0だった。

## health負対照のsetupと判定の分離

旧runnerは`umount && mount && health`の全体に終了値1を要求していた。
mountの終了値が1でもhealthを呼ばずに成功扱いにできる。
新host対照を旧runnerで動かすと、別Btrfs・ext4のmount失敗を見逃す2件と、
healthの独立した呼出しがない1件の計3件が失敗した。
setupには終了値0、独立したhealthには終了値1を要求するよう分離した後は、10試験が成功した。

新runnerで`health-busy`だけを再実行し、455.363秒で成功した。
初期化は404.473秒、health側は50.845秒だった。2起動ともQMP quit・reap・終了値0・fallbackなし。
serialのcommand 9は別Btrfsのmount成功0、10はhealth拒否1、
11は別ext4のmount成功0、12はhealth拒否1を示した。
正しいdm-N mapper、ready marker欠損の拒否、S10mdevなしの条件も同じcaseで確認した。

fixtureは段3の`7a1dd218f1d3312eb91afcc58a40d389c00be054ad94e6cde02bbc2cb1accdfb`を再利用し、
runnerだけを変更した。powerfail通知先の変更は、このhealth試験では使わない。
旧logにもloop0のBtrfsとext4のmount成功があるため、旧試行が実際にmount失敗を誤判定したとは主張しない。
元の76件・111行CSVを変更せず、今回の値を本記録の[CSV](2026-11-28-data-boot-review.csv)へ追加した。

```sh
MSD_DEV_IMAGE=msd-dev:work-pr-c docker/msd-dev python3 \
  board/cardputerzero/tools/bench/data-boot-acceptance/run.py \
  --fixture output/pr-c-stage3-fixed-fixture-01/sdcard.img \
  --destination output/pr-c-review-01/health-busy --case health-busy --jobs 1
```

## 証拠の取得

同repoの`data/data-boot-experiments`に、固定commit
`f3c06175169ba9636311568808250bc246d843dc`で公開できる55 memberを保存した。
旧・新GPIO6のserial/process、healthのserial/process、hostの成功・失敗、
source snapshot、kernelの該当source、imageのhashを含む。
全memberを2箇所で読み戻し、SHA-256を照合した。raw diskとPIN・recoveryの値は含まない。
最終文書検査は同data branchに別archiveで追加する。

```sh
git fetch origin data/data-boot-experiments
git show f3c06175169ba9636311568808250bc246d843dc:experiments/2026-11-28-data-boot-qemu/review-evidence-01.tar.gz \
  > output/pr-c-review-evidence-retrieved.tar.gz
printf '%s  %s\n' f0601668f9bd6839c2046255979877610bcf5014c2075e61605c2def530d0092 \
  output/pr-c-review-evidence-retrieved.tar.gz | sha256sum -c -
mkdir output/pr-c-review-evidence-retrieved
tar -xzf output/pr-c-review-evidence-retrieved.tar.gz -C output/pr-c-review-evidence-retrieved
```

出力先は未使用の名前にする。manifestは同じdata commitの`review-evidence-01.manifest.json`にある。
raw imageを破棄した後は再取得できない。代わりにfull hash、serialとprocessの記録を保持する。

## 確認できないこと

実SD・FTL・実電源断・LCD・keyboard・firmware trybootや電源保持時間は確認しない。
既存のuserspace通知はmdev起動後に届く経路であり、起動前の通知や処理完了までの電源保持を保証しない。
