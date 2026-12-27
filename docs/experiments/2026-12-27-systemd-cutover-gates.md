# systemdを既定に変更する前のQEMU試験

- 日付: 2026-12-27
- 基点: `55544ca77419ea3bb8309992de4c05a7ee7f62b1`
- 関連: [電源断時のSysRq-U](2026-12-27-systemd-sysrq-powerfail.md)、[pstoreと起動時サマリー](2026-12-27-boot-health.md)

## 目的と判定基準

BusyBoxを既定のままにし、systemdを既定に変更する前に次の三点を確かめる。各試行は1回とし、機能の確認に使う。起動時間の比較や耐久性の評価には使わない。

1. Aスロットの初回起動でPID 1がsystemd、pstoreが読み取り専用、`/run` がtmpfsであること。`/run/msd-boot-health.log` は `slot=A init=systemd pstore_entries=0` で始まる1行で、`kernel.sysrq` は32とする。
2. 初期化済みのコピーをBスロットで起動する。GPIO6を操作する前後で `msd-powerfail.service` がマスクされ、一度も実行されていないことを確かめる。カーネル単独で緊急再マウントを完了し、`/data` が読み取り専用になり、rootでも書き込めず、`/boot` の同期警告が0件なら合格とする。
3. 初期化済みの別のコピーをAスロットで起動する。ゲストの通常の `poweroff` 前後で、QEMUのSD書き込みとdiscardが0、イメージの変更セクターが0であれば合格とする。flushは書き込みと分けて数える。

## 手順

```sh
docker/msd-dev bash -ec '
  make -C vendor/buildroot BR2_EXTERNAL="$PWD" O="$PWD/output-systemd" msd_cardputerzero_systemd_defconfig
  make -C output-systemd
'
BR2_DL_DIR="$PWD/dl" docker/msd-dev bash -ec '
  for out in output output-systemd; do
    make -C "$out" legal-info
    make -s -C "$out" show-info > "$out/images/buildroot-show-info.json"
    python3 vendor/buildroot/utils/generate-cyclonedx \
      --in-file "$out/images/buildroot-show-info.json" \
      --project-name msd-linux --project-version "$(git rev-parse HEAD)" \
      > "$out/images/sbom.cdx.json"
    python3 .github/scripts/set-kernel-version.py "$out/images/sbom.cdx.json" \
      --kernel-makefile "$out/build/linux-custom/Makefile" \
      --show-info "$out/images/buildroot-show-info.json" --project-version "$(git rev-parse HEAD)"
  done
'
docker/msd-dev python3 board/cardputerzero/tools/bench/systemd-cutover-gates.py \
  --build output-systemd --out output-systemd/cutover-gates --timeout 1800
```

書き込み試験では、`poweroff` の前にQMPでゲストを一時停止してSDのコピーと書き込みカウンターを取る。再開後にゲスト内から終了を要求する。`-no-shutdown` でゲストの電源オフ後もQEMUを残してカウンターを取得し、QMPで正常終了させてから512バイト単位の内容差とSHA-256を求める。

## ビルドと成果物

Ubuntu 22.04.5 LTSの2 vCPUホストで、`docker/msd-dev`（Debian 13）とBuildroot `d315b345a1b68487e7ebac9fb7be0949d57ec327` を使った。systemd版を既存のビルドツリーから増分ビルドした。比較元は同じ製品カーネル6.18.70を使う既存のBusyBox成果物で、再ビルドしていない。ターゲット用GCCはsystemd版が16.2.0、BusyBox版が15.3.0。ビルド時間の比較は行わない。

| 項目 | BusyBox版 | systemd版 |
| --- | ---: | ---: |
| CycloneDX 1.6のコンポーネント数（host / target） | 113 (58 / 55) | 118 (62 / 56) |
| `rootfs.squashfs`（バイト） | 45,916,160 | 59,138,048 |
| `sdcard.img`（バイト） | 1,241,513,984 | 1,241,513,984 |

systemd版のルートファイルシステムは13,221,888バイト（28.8%）増えた。SBOMにはsystemd 262.2、D-Bus、`util-linux-libs`、systemd用のskeletonとホスト部品4点が加わり、SysV用skeleton、`initscripts`、`urandom-scripts` がなくなった。両版にBusyBox 1.38.0が残る。systemd版はmerged-usrとBootlinのbleeding-edge構成を使い、比較元はBootlinのstable構成を使う。容量差はsystemd本体だけの差ではない。

`legal-info` のマニフェストは、見出しを除くとBusyBox版がhost 56件・target 50件、systemd版がhost 60件・target 53件だった。両版の警告は同じ2件だった。

```text
WARNING: the Buildroot source code has not been saved
WARNING: toolchain-external-bootlin-2026.08-1: cannot save license (TOOLCHAIN_EXTERNAL_BOOTLIN_LICENSE_FILES not defined)
```

最初のsystemd版の `legal-info` は既存のダウンロードと異なる場所で `ccache-4.14.3.tar.xz` を探して終了コード2で停止した。`BR2_DL_DIR="$PWD/dl"` を指定して再実行し、終了コード0を確認した。警告が残っているため、この出力だけでは配布資料はそろわない。

| 成果物 | SHA-256 |
| --- | --- |
| BusyBox版SD | `b29b976e261141cdbb44e3e2079843b977e1f9a552c2fb54a68e722d9cfa3371` |
| systemd版SD | `d2f9b33defe753d40ace987a419dd3ce5e4efcd40bdb00c247e73f46524f2bc3` |
| systemd版カーネル | `c8f5118dea36d41d3096cdd9c7a470d804a0b6f2410a5d5d99053b983368dbae` |
| QEMU 11.1.3 | `622c4b43e03ff872697be5fbde494420d0e088746281daa3d326107abe07bed4` |

## QEMUの結果

QEMUは `raspi3ap`、メモリー512 MiB、`icount=off` で実行した。配布用イメージは変えず、2 GiBに拡張した試験用コピーを使った。数値は[CSV](2026-12-27-systemd-cutover-gates.csv)に記録した。

**試験1（合格、452秒）:** Aの初回起動でPID 1がsystemdであることを調べた。`/run` はtmpfs、`/sys/fs/pstore` は読み取り専用、失敗したunitは0件だった。起動時サマリーは次の1行で、`kernel.sysrq` は32だった。

```text
slot=A init=systemd pstore_entries=0 kernel_tainted=0 mem_avail_kb=351532 uptime_s=432
```

**試験2（不合格、103秒）:** Bの通常起動で `msd-powerfail.service` を停止し、RAM上でマスクした。GPIO6変更の前後で `LoadState=masked`、`ActiveState=inactive`、`ExecMainStartTimestampMonotonic=0` だった。ゲストは電源断通知を受け、起動から95.622124秒で `sysrq: Emergency Remount R/O`、95.622790秒で `Emergency Remount complete` を出した。`/boot` の同期警告は0件だったが、`/data` は `/dev/dm-0` 上のBtrfsで読み書き可能なままで、rootによる試験ファイルの作成に成功した。試験ファイルは直後に削除した。

このカーネルの `fs/super.c` にある `do_emergency_remount_callback()` は `sb->s_bdev` のあるスーパーブロックだけを対象とする。一方、`fs/btrfs/super.c` の `btrfs_get_tree_super()` は `set_anon_super_fc` を使う。この違いは、SysRq-Uが完了してもBtrfsが再マウントされなかった結果と整合する。完了メッセージを `/data` の再マウント成功として扱わない。試験実行時には端末制御文字が付いて自動集計でマウント行を抽出できなかった。生ログで `rw` と書き込み成功を確かめ、抽出処理の修正後に同じログを再解析して `rw` を得た。

**試験3（書き込み基準に合格、115秒）:** 初期化済みのAで通常終了を要求した。ファイルシステムのアンマウント、スワップの停止、DMデバイスの切り離しを経て `reboot: Power down` に到達した。終了途中にjournaldがwatchdog通知への `Connection refused` を記録したが、終了処理は続き、QEMUはQMP quitで終了コード0を返した。起動後のアイドル試験とは別の測定である。

- QMP: 書き込み回数、書き込みバイト数、discard回数、discardバイト数、flush回数は前後ともすべて0。
- 変更セクター: 2,147,483,648バイトのイメージで0（512バイト単位）。前後ともSHA-256は `c0521bb81fdd669c0f91efd5c6726f47c8769f26b83007afe8482aa39803ad64`。
- 終了要求前のゲスト側 `/sys/block/mmcblk0/stat`: `1674 1 57788 25708 0 0 0 0 0 16268 25708 0 0 0 0 0 0`。電源オフ後にゲスト側の値は読めないため、終了後はQMPとイメージ内容で判定した。

| シリアルログ | SHA-256 |
| --- | --- |
| 試験1 | `8548c1d0ce4cbf942ca8cb36c7ba280030a2385b6d05813d7c2b9c954ce0477b` |
| 試験2 | `74787298612b3723528a7f8bb5c439f1f6fd9f8cae3d5838acb01a834dd7a9a4` |
| 試験3 | `69df9092f9084705dbbefb6b9bf0fba2591e6ce795b1c8763a38c38d492d4521` |

## 移行の条件

今回の結果ではsystemdを既定にしない。まずユーザー空間の電源断サービスが動かない場合にもBtrfsを保護する設計を決め、試験2をやり直す。既定を変える前に、実機のLCD・キーボード・I2C、ハードウェアwatchdog、RAUCの更新とファームウェアの試し起動・確定・ロールバック、物理電源断時の保持時間とファイルシステムの回復も確認する。ramoopsの再起動後の保持やSD内部のFTLはQEMUでは判定できない。

BusyBoxを削除する場合は、systemdのPID 1を確認するだけでは足りない。ビルド時のBusyBox設定検査、`/bin/sh` や各コマンドの提供元、認証・復旧時のコマンドまで一覧にする。代替を入れた別のイメージでパッケージとアプレットが残っていないことを確認し、初回起動、通常起動、更新、復旧、書き込みの試験をやり直す。完了日ではなく、この確認結果で削除を判断する。
