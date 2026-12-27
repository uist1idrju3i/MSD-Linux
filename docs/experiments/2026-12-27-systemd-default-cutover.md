# CardputerZero の既定 init を systemd に切り替える

## 目的と判定基準

実験用 defconfig で確認した systemd の設定を製品の既定値に移し、BusyBox を PID 1 としては使わない。BusyBox のシェルとコマンド、製品の認証、ストレージの書き込み方針は維持する。比較元は [BusyBox 版と systemd 実験版の測定](2026-12-27-systemd-cutover-gates.md) とする。

既定の defconfig からビルドし、rootfs と RAUC バンドルの生成で存在しない sort list 項目への警告が 0 件、区画が既定の境界に整列することを確かめる。SBOM と legal-info は件数・サイズ・警告を比較する。

QEMU では A の初回起動と再起動、カーネルの保護設定、既定構成での三つの切り替え試験を順番に一度ずつ実施する。起動健全性のサマリーは RAM に置き、`init=systemd` とする。電源断通知ではユーザー空間のサービスを止めても `/data` が読み取り専用になり、通常終了では QMP の書き込みと変更セクターがいずれも 0 であることを合格条件とする。機能の回帰確認を目的とし、起動時間は性能比較には使わない。

## ビルドと成果物

基点は `e74f09685e4254bac64e95516c4f2e24eba0b3ae`。この変更の製品設定で、実験版の既存ビルドツリーを再利用した。BusyBox は `busybox-dirclean` 後に作り直した。独立したクリーンビルドとの一致は未確認。

```sh
BR2_DL_DIR="$PWD/dl" docker/msd-dev bash -ec '
  make -C vendor/buildroot BR2_EXTERNAL="$PWD" O="$PWD/output" msd_cardputerzero_defconfig
  make -C output
  make -C output legal-info
  make -s -C output show-info > output/images/buildroot-show-info.json
  python3 vendor/buildroot/utils/generate-cyclonedx \
    --in-file output/images/buildroot-show-info.json --project-name msd-linux \
    > output/images/sbom.cdx.json
'
```

| 指標 | BusyBox 既定版 | systemd 既定版 |
|---|---:|---:|
| CycloneDX コンポーネント数 | 113 | 118 |
| Image（B） | 26,401,280 | 26,405,376 |
| rootfs.squashfs（B） | 45,916,160 | 59,138,048 |
| msd-update.raucb（B） | 58,426,066 | 71,856,850 |
| sdcard.img（B） | 1,241,513,984 | 1,241,513,984 |

ビルドは成功し、区画の開始位置は全7件が8192セクター境界に整列した。rootfs と RAUC バンドルを含む同一ビルドログで `Cannot stat sortlist entry` は0件だった。sort list の371件を rootfs に適用し、RAUC バンドルの圧縮には適用していない。legal-info は成功したが、両版とも Buildroot 自体のソースと Bootlin のライセンスが収録されない警告が残った。BusyBox の再構築には `ASH_SLEEP` が存在しないことなど、sort list と別の警告があった。

Buildroot 2026.11、Linux 6.18.70、systemd 262.2、BusyBox 1.38.0、Bootlin 2026.08-1 を使用した。旧 stable 系列の Linux 5.10 ヘッダーでは systemd を選択できないため、以前の実験と同じ GCC 16 と Linux 6.12 ヘッダーを使った。BusyBox のコマンドは残し、`CONFIG_INIT` と旧 initrd 用の `CONFIG_LINUXRC` は無効にした。systemd は udev、RAM 上の journald、sysctl、tmpfiles と15秒の watchdog 設定を使う。networkd・resolved・timesyncd は無効のままとした。

## QEMU の条件

QEMU 11.1.3 のバイナリーは SHA-256 `622c4b43e03ff872697be5fbde494420d0e088746281daa3d326107abe07bed4`。最終版の SD イメージは `81bef2a34d9eb24267307105a1848750b351a3e1988db9836573b131ff05003c`、カーネルは `ca99ce569c9394eb06c18f10f0e992841c6ebef7857c44a7b9ab1191394689e0`。各試験は元の SD イメージのコピーを使った。

```sh
QEMU_BOOT_TIMEOUT=1800 docker/msd-dev board/cardputerzero/qemu/test-boot.sh output/images/sdcard.img
docker/msd-dev python3 tests/kernel-hardening/qemu.py --build output --out output/hardening --slot A
docker/msd-dev python3 board/cardputerzero/tools/bench/systemd-cutover-gates.py \
  --build output --out output/cutover-gates
```

## QEMU の結果

| 試験 | スロット | 結果 | 所要時間（秒） |
|---|---|---|---:|
| 初回起動 | A | ready に到達 | 340 |
| 再起動 | A | ready に到達 | 102 |
| カーネル保護 | A | `init=systemd` のサマリー、30秒間の SD 書き込み0、電源断通知による緊急再マウントを確認 | 360 |
| ゲート1: 起動健全性 | A | pstore は読み取り専用、サマリーは tmpfs に1行、`kernel.sysrq=32`、失敗 unit は0件 | 355 |
| ゲート2: カーネル単独の電源断処理 | B | サービスをマスク・停止した状態で SysRq-U が完了。`/data` は読み取り専用、root の書き込みを拒否。`/boot` の同期警告は0件 | 130 |
| ゲート3: 通常終了 | A | カーネルの停止通知を確認。QMP の書き込み・discard・flush の増分と変更セクターはすべて0 | 139 |

通常終了の試験は初期化済みのイメージで実施した。終了前後の試験用イメージの SHA-256 はともに `8b257ec02a1cb92afed5cc70185905163696432e16917512ff5136799e92a7e3`。

初期版では `CONFIG_INIT` を無効にしても同じ実装を呼ぶ `linuxrc` が残っていた。初期版の SD イメージ（SHA-256 `acb3b1e634289220bded8068a7f48bc0e6e0e5a8a5f5ddc3705b0b831e820764`）と最終版は分けて[結果 CSV](2026-12-27-systemd-default-cutover.csv)に記録した。

カーネル保護試験の初回は、測定スクリプトが `/boot` のパスが存在しないことまで要求したため終了コード1で停止した。Buildroot の systemd パッケージは空の `/boot` を作る。製品イメージを変更せず、試験でブート区画がマウントされていないことを確かめるようにした。

LCD、キーボード、I2C、実機 watchdog、ファームウェアの試し起動、物理電源断、SD 内部の FTL は対象外。
