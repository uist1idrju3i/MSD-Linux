# systemd Stage 1の実験構成

- 状態: 測定完了、採否は保留
- 日付: 2026-12-26

## 目的と判定基準

BusyBox版を残したまま、PID 1とデバイス管理をsystemdに切り替えられるかを確かめる。Aスロットの初回と再起動で、ready表示がログインに先行し、製品の認証を通り、失敗unitが0件であることを条件とした。journalはRAMに置き、上限設定は16 MiB。全体と各SD区画のアイドル中30秒間の書き込み・discard・flushカウンタの増分は0とする。firewallの検査と指定sysctlの読み戻しも必須とした。性能の採否閾値は設けていない。

## 条件と再現手順

| 項目 | 値 |
|---|---|
| 基準 | `fb4a0c68abae3a26010de66e4423bd0087191562`、実験版は未コミット差分を追加 |
| 環境 | Ubuntu 22.04.5 LTS、開発コンテナ Debian 13、QEMU 11.1.3、raspi3ap、512 MiB、Aスロット、シリアル |
| Buildroot | `d315b345a1b68487e7ebac9fb7be0949d57ec327` |
| 実験版 | systemd 262.2、Linux 6.18.70-v8、Bootlin 2026.08-1 GCC 16.2.0、ヘッダー6.12 |
| 比較元 | 既存のBusyBoxイメージ、Bootlin stable系列（GCC 15、ヘッダー5.10）。実験版と同じツールチェーンではない |
| 出力 | 比較元 `output/`、実験版 `output-systemd/`。既存イメージとwarmな再ビルドを比較。ccache統計は未採取 |
| 回数 | 最終構成ごとに未初期化SDからの初回と、その写しを再利用した再起動を各1回。中央値や速度の優劣は評価しない |

```sh
docker/msd-dev bash -c '
    set -euo pipefail
    export BR2_DL_DIR=/work/dl BR2_CCACHE_DIR=/work/.ccache CCACHE_MAXSIZE=3G
    make -C vendor/buildroot BR2_EXTERNAL=/work O=/work/output-systemd msd_cardputerzero_systemd_defconfig
    grep -Fx BR2_INIT_SYSTEMD=y output-systemd/.config
    make -C output-systemd -j"$(nproc)"
    board/cardputerzero/check-image-layout.sh output-systemd/images/sdcard.img
    stat -c "%n %s bytes" output-systemd/images/{rootfs.squashfs,Image}
'
docker/msd-dev python3 board/cardputerzero/tools/bench/systemd-stage1.py \
    --build output --busybox --out output/stage1-busybox-evidence
docker/msd-dev python3 board/cardputerzero/tools/bench/systemd-stage1.py \
    --build output-systemd --out output/stage1-systemd-evidence
```

出力先は未作成のディレクトリを指定する。runnerはSDの写しだけを書き換える。初回にはSD全体の書き込み回数が0でなく、後続のアイドル区間では同じカウンタが増えなかった。専用の負荷注入試験と同一条件の反復は行っていない。

## 結果

| 指標 | BusyBox 初回 / 再起動 | systemd 初回 / 再起動 |
|---|---:|---:|
| ホスト経過時間（認証、30秒のアイドル測定、QEMU終了を含む） | 398 / 91 秒 | 343 / 114 秒 |
| ゲスト内で認証後に読んだuptime | 358.60 / 53.86 秒 | 300.63 / 70.42 秒 |
| systemdのready unitの単調時刻 | 対象外 | 290.438044 / 60.826981 秒 |
| `systemd-analyze time` 合計 | 対象外 | 293.416 / 63.210 秒 |
| 使用中RAM (`free -m`) | 77 / 66 MiB | 83 / 80 MiB |
| 利用可能RAM | 317 / 336 MiB | 317 / 320 MiB |
| アイドル中のSDカウンタ増分 | 0 / 0 | 0 / 0 |

シリアルでは両構成ともreadyの後にログインした。比較元にはready単体の時刻がないため、認証後のuptimeをready時刻とは扱わない。systemd版は両回ともPID 1が`/usr/lib/systemd/systemd`、失敗unitは0、追加unitの構文検査は成功。journalは2 MiBで、`Storage=volatile`、`RuntimeMaxUse=16M`、保存先はtmpfs上の`/run/log/journal`だった。firewall検査は成功した。sysctlの読み戻し値は `fs.protected_hardlinks=1`、`fs.protected_symlinks=1`、`fs.protected_fifos=2`、`fs.protected_regular=2`、`kernel.hardlockup_panic=1`。

| 成果物 | BusyBox (B) | systemd (B) | 差 (B) |
|---|---:|---:|---:|
| rootfs.squashfs | 45,916,160 | 59,133,952 | +13,217,792 |
| Image | 26,401,280 | 26,405,376 | +4,096 |

最終の増分ビルドと配置検査は115秒で終了コード0。7区画の配置とp7のゼロ領域を確認した。

| `systemd-analyze security` | unit名（`msd-`、`.service`を省略） |
|---|---|
| UNSAFE | auth 9.1、data 9.1、health 9.1 |
| MEDIUM | etc 7.2、early-io 6.9、zram 6.9、powerfail 6.8、network 5.2、time 5.0 |
| OK | dns 4.9、ready 4.7、firewall 4.2、history 4.2、hwinfo 4.1 |

## 失敗した試行

- stableのヘッダー5.10ではsystemdの選択が成立せず、BusyBoxに戻った。実験版だけをヘッダー6.12に変更した。
- 最初のビルドは6370秒で失敗。共通overlayの実ディレクトリ`/usr/sbin`がmerged-usrの検査に通らず、実験版専用overlayと共通ファイルの選択コピーに分けた。
- 後続のビルドでは、merged-usrで同じlibgompを二重に削除する処理、kbd参照検査、RAUC開発鍵の出力先の無視設定、BusyBox向けのモジュール索引削除が順に停止要因になった。比較元のkbdと索引の削除は維持した。
- 最初のsystemdゲストはログインして全測定を出したが、ページャーの端末制御文字が構文検査の目印の先頭に付いたため、runnerは370秒で終了コード1と判定した。ページャーと配色を無効にし、別の出力先で再測定した。最終イメージでは定期discardを行わないよう`fstrim.timer`もマスクした。

## 結論と未確認の点

Stage 1のAスロットはQEMUで起動条件を満たした。容量差にはツールチェーンとrootfsのファイル順の違いも含まれる。上流のjournald unitはBPF/cgroupのIP制限が使えないと警告した。製品firewallの検査成功をその制限の代替証明とはしない。特にauth、data、healthの権限削減は、正常系に加えて回復・試し起動の失敗経路を測ってから判断する。

DoTとNTSの障害・回復、Bスロット、RAUC試し起動、長時間アイドル、通常のシャットダウンは未検証。物理watchdog、LCD、キーボード、I2C、実機の電源断、SDカード内部の挙動にQEMUの結果は適用しない。

## 証拠の照合

| 対象 | SHA-256 |
|---|---|
| QEMU binary | `622c4b43e03ff872697be5fbde494420d0e088746281daa3d326107abe07bed4` |
| 実験版 Image | `0e95872712f031c7b861e5794a0d582f8b6df37eead905a9ebfa5f8c2c7d4d54` |
| 実験版 rootfs.squashfs | `64e0a15623c56a5b05b99626072e7d484b958f5f91ee7d1baf7b379598ba1c52` |
| 実験版 sdcard.img（元イメージ） | `d9392a3603593060eed6cf2771cce0b02bce890188b3d3e9b1ded343ecfcd8b2` |
| 実験版シリアル、初回 | `e28a5bd1e796a8772546459cf759f23f55f2cf13b11ede5d2e9ed77ae0450dc8` |
| 実験版シリアル、再起動 | `13464949e97d047900b31f2671d63bd697600459ae2c6c1994776aea1c8cb61a` |
| BusyBoxシリアル、初回 | `fe24714c1597f96a381bcdde2dd7e622216c00a92a92ded0c3f4e373d5c465d8` |
| BusyBoxシリアル、再起動 | `0421b623fce5cee52c536124ee5e5c1b6c4582e7741008acba60969d4de0f406` |

各回の数値は[CSV](2026-12-26-systemd-stage1.csv)に記録した。上の手順でシリアルと測定のログを再採取できる。初回の暗号化と生成時の署名鍵などにより、再採取のハッシュは一致するとは限らない。
