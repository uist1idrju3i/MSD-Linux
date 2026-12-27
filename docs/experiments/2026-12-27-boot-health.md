# pstoreコンソールとRAM上の起動時サマリー

[実験記録の入口](README.md)

## 目的と判定条件

製品カーネルのfragmentに `CONFIG_PSTORE_CONSOLE=y` を明記し、既存のready処理で起動情報を `/run/msd-boot-health.log` に1行残す。BusyBoxとsystemdのfstabでpstoreを読み取り専用にする。実験版systemdでは `ENABLE_PSTORE=0` のため、PID 1による暗黙のマウントはない。サマリーはpstoreの記録を削除しない。予約RAMなどの記録先がない構成では、pstoreファイルが0件でも正常とする。

生成設定がfragmentと一致し、BusyBoxのAスロットが初回と再起動の両方でログインまで進むこと。別の初回起動で `/run` がtmpfs、サマリーが指定の6項目を含む1行、pstoreが読み取り専用であることを確かめる。30秒間にSD全体と各検査対象区画の書き込み回数・セクター数が増えず、GPIO6の通知でSysRq-Uが実行され、`/boot` の同期警告が出なければ合格とする。回帰の有無を確認する試験なので各条件を1回ずつ実行し、性能比較には使わない。

## 条件と再実行

基点は `beaea1527c702441c030b366c801671c4757c814`。この変更を適用し、既存のBusyBox用 `O=output` を再利用してカーネルを再設定した。ホストはUbuntu 22.04.5、開発用コンテナーはDebian 13、Buildrootは `d315b345a1b68487e7ebac9fb7be0949d57ec327`、GCCは15.3.0、Linuxは6.18.70-v8、QEMUは11.1.3。

```sh
docker/msd-dev bash -ec '
    make -C output -j2 linux-reconfigure
    make -C output -j2
    board/cardputerzero/tools/check-kernel-fragment.sh \
        board/cardputerzero/linux.fragment output/build/linux-custom/.config
'
export QEMU_LOG_DIR="$PWD/output/wave4b-evidence"
export QEMU_BOOT_TIMEOUT=1200
docker/msd-dev board/cardputerzero/qemu/test-boot.sh
docker/msd-dev bash -ec '
    python3 tests/kernel-hardening/qemu.py --build output \
        --out "$QEMU_LOG_DIR/hardening" --slot A
'
```

ホスト試験 `python3 tests/msd-ready/run.py` では、サマリーの出力先をext4と判定させ、ファイルを作らないことを確かめる。pstoreファイルが複数ある場合、空の場合、procの値を読めない場合も試す。

## 結果と未確認の範囲

生成設定には `CONFIG_PSTORE=y`、`CONFIG_PSTORE_CONSOLE=y`、`CONFIG_PSTORE_RAM=y` があり、fragment検査に合格した。ビルドとイメージ生成は完了したが、同じコマンドの末尾でコンテナーにない `rg` を呼び、終了値1になった。ビルドをやり直さず、`grep` とfragment検査で生成済みの設定を確認した。

Aスロットの初回起動と再起動で、ready表示とログインを確認した。別の初回起動では `/run` がtmpfsで、pstoreは読み取り専用だった。サマリーは次の1行だった。

```text
slot=A init=busybox pstore_entries=0 kernel_tainted=4 mem_avail_kb=356572 uptime_s=598
```

30秒間の測定で、SD全体と検査した全区画の書き込み回数・セクター数に増分はなかった。GPIO6の通知で `sysrq: Emergency Remount R/O` と `Emergency Remount complete` が出た。`/boot` の同期警告はなかった。起動や初回設定の全期間を測った試験ではない。生の値は[CSV](2026-12-27-boot-health.csv)に示す。

systemdではreadyサービスが同じスクリプトを呼ぶことをソースで確認し、systemdとpstoreファイルのある条件をホスト試験で確認した。今回のQEMUはBusyBoxのみ。実機の予約RAM、再起動後のramoops記録の保持、物理電源断、SD内部のFTLは未確認。

| 入力・ログ | SHA-256 |
|---|---|
| `output/images/Image` | `fa9e4a1b79de2bbe95f87e8665ecd57599f860249833cd8970458a05582d6f1e` |
| `output/images/rootfs.squashfs` | `3e33ad216a6c96e9a71151984c64142be5cabab0bd4d174169f361116ccccaa9` |
| `output/images/sdcard.img` | `b29b976e261141cdbb44e3e2079843b977e1f9a552c2fb54a68e722d9cfa3371` |
| QEMU実行ファイル | `622c4b43e03ff872697be5fbde494420d0e088746281daa3d326107abe07bed4` |
| `serial-mmcblk0p5-fresh.log` | `628799866d0589551048e394342c284d68c8332011f18f794b491c7017c9c440` |
| `serial-mmcblk0p5.log` | `83cdbf89cee873c151b14e91bcf4acbf9e466df7ae06a81cae83803e7818662a` |
| `hardening/fresh.log` | `9e73e7857e74307e8ee7b37f0c80bad4b7a09ba70f57bdf6e8201685d42e81ce` |
