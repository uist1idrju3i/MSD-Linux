# 電源断通知でBtrfsを読み取り専用にする試験

## 目的と合格条件

[従来の移行試験](2026-12-27-systemd-cutover-gates.md)では、ユーザー空間の電源断サービスを止めると、SysRq-Uの処理完了後もBtrfsの `/data` に書き込めた。SysRq-Uが `s_bdev` を持つファイルシステムだけを対象にしていたため、匿名superblockのBtrfsを対象に加える。

- systemdのBスロット: `msd-powerfail.service` が停止・マスクされたまま、GPIO6の操作後にSysRq-Uが完了する。`/data` が読み取り専用になり、rootの書き込みを拒否する。`/boot` の同期警告は0件。
- BusyBoxのAスロット: 通常の通知を止めずに試験する。ユーザー空間の通知、SysRq-U、`/data` の読み取り専用化と書き込み拒否を確認する。
- 各条件1回。機能の再現を目的とし、電源保持時間や成功率は評価しない。

## 条件と手順

基点: `cf61aa29ed6a555f17279412b6743ab074718187`。ホストはUbuntu 22.04.5 LTS（2 CPU）。ビルドはLinux 6.18.70、Buildroot 2026.11（`d315b345a1b6`）、GCC 16.2.0。試験は `docker/msd-dev` のQEMU 11.1.3（SHA-256: `622c4b43e03ff872697be5fbde494420d0e088746281daa3d326107abe07bed4`）を使用した。既存の `output-systemd` と `output` を増分更新し、試験には製品イメージのコピーを使う。

| 構成 | `Image` のSHA-256 | `sdcard.img` のSHA-256 |
|---|---|---|
| systemd | `ca99ce569c9394eb06c18f10f0e992841c6ebef7857c44a7b9ab1191394689e0` | `d341fbfc5e62ecf0352232c30966cb967431c370341fde879d5154d7bb6bc8be` |
| BusyBox | `ef63bd57e55e2edf869a7fe89bddab783fca24452cea73c38a34af85ddb53801` | `a29ddda3bafd4c8cc7e84fd16bf0e8ac11e78b4531a4db702d7e9440d8dfffca` |

```sh
docker/msd-dev make -C output-systemd
docker/msd-dev make -C output
docker/msd-dev python3 board/cardputerzero/tools/bench/systemd-cutover-gates.py \
    --build output-systemd --out output-systemd/powerfail-btrfs-test --timeout 1800
docker/msd-dev python3 tests/kernel-hardening/qemu.py \
    --build output --out output/powerfail-btrfs-test --slot A
```

既に展開済みのLinuxツリーから増分ビルドする場合は、未適用の[VFSパッチ](../../board/cardputerzero/patches/linux/0002-vfs-sysrq-u-remount-btrfs-read-only.patch)を先に各出力先の `build/linux-custom` へ `patch -p1` で適用する。各出力先で `docker/msd-dev make -C <出力先> linux-rebuild m5stack-cardputerzero-rebuild` を実行してから、上記のイメージ生成へ進む。新規ビルドではBuildrootがパッチを適用する。

## 中止した試行

- ホスト標準のQEMU 6.2.0では `bcm2835_power_probe` 内で同期外部アボートが発生した。16秒で中止し、判定対象には含めなかった。
- QEMU 11.1.3の初回試行はBusyBoxイメージの再ビルドと重なった。`msd-early-io.service` が失敗し、データ準備とログインに進まなかった。553秒で中止した。カーネルの電源断処理には到達していない。ビルドとの同時実行が失敗の原因かは未確認。

## 結果

| 試験 | 結果 | 所要秒 |
|---|---|---:|
| systemd A、起動健全性 | 合格 | 363 |
| systemd B、カーネル単独の電源断処理 | 合格 | 114 |
| systemd A、通常終了 | 合格。変更セクター、QMPの書き込み、discard、flushの増分はいずれも0 | 145 |
| BusyBox A、通常の電源断処理 | 合格。ユーザー空間の通知、読み取り専用化、rootの書き込み拒否を確認 | 391 |

systemd BではGPIO6の操作前後ともサービスはマスク・停止され、最終起動時刻は `0` だった。操作前はBtrfsの `/data` が `rw`。カーネルが `Emergency Remount complete` を出した後は `ro` になり、rootのファイル作成は `Read-only file system` で失敗した。`/boot` の同期警告は0件だった。

BusyBox Aでは30秒のアイドル中にSDへの書き込み増分はなく、カーネル堅牢性試験も通過した。SysRq-Uの完了後、ユーザー空間は同じ通知を受け取り、通常の再マウントにも成功した。`/data` のマウントは `ro` で、rootの書き込みを拒否した。

[測定値のCSV](2026-12-27-powerfail-btrfs-sysrq.csv)に中止分も含めて記録した。

## 結論と未確認事項

このQEMU試験では、カーネル単独でBtrfsを読み取り専用にでき、BusyBoxの通常経路も維持できた。既定のinitは変更しない。実機のGPIO6、電源保持時間、書き込み中の電源断、次回起動時の復旧とSD内部の動作は未確認。

## ログ

| ログ | SHA-256 |
|---|---|
| BusyBoxのシリアル | `192079f3c391dc0008b6757800aa9ec7dbc900960b62a6b595215c61d9802537` |
| systemd、QEMU 6.2.0で中止 | `de05a98c39c969027472e06f91b0a2ea119ab5cbf047923ee2b3b65e4a92f09` |
| systemd、QEMU 11.1.3の初回試行で中止 | `526f8d7693d8bc6adb13c20291f8df3de03c9e416aef108c9774befe4a7b0175` |
| systemd、起動のシリアル | `36e6d9cd1373d8b5c04dc7232ce4acb3ad69d275376d4985aa39b0f7025177c7` |
| systemd、電源断処理のシリアル | `9bb0e1f0e0505ac595fd0bbe616d4e8fc0a010fe9190445841c92f5bf89811da` |
| systemd、電源断処理の前後の計測 | `368e8218e9fb88fcb6bd2052cce1b7b126ee13c6938edcb3751d39790db2f566` |
| systemd、通常終了のシリアル | `4675c852e1b5fd75bfae0a44b862a8a0e43f4b78d216bfd43689e5c760359bd8` |
