# systemd の電源断時 SysRq-U 確認

- 日付: 2026-12-27
- 基準: `beaea1527c702441c030b366c801671c4757c814`
- 関連: [systemd Stage 1 の権限と A/B 起動](2026-12-27-systemd-stage1-hardening.md)

## 目的と採用条件

電源断ドライバーは対象ファイルシステムを直接同期してから SysRq-U を呼ぶ。systemd の既定値 16 は SysRq-S だけを許可するため、BusyBox が使うカーネル既定値 32 と同じ値を systemd のイメージでも使う。

QEMU の A 初回・再起動と B の GPIO6 通知を各 1 回試す。機能確認のための試行であり、所要時間の比較には使わない。次をすべて満たせば採用する。

- A・B ともゲストの `kernel.sysrq` が 32、失敗 unit が 0、30 秒のアイドル中の SD 書き込み・discard・flush カウンタ増分が 0。
- A 再起動後は通常の `poweroff` で QEMU が正常終了する。
- B は GPIO6 通知後にカーネルが `Emergency Remount R/O` と `Emergency Remount complete` を出す。SysRq 拒否と `/boot` の同期警告は 0 件で、`/data` が読み取り専用になり書き込みは拒否される。

前回の B 試行では SysRq 拒否が出ても、ユーザー空間の経路で `/data` は読み取り専用になった。今回は読み取り専用化だけをカーネル経路成功の根拠にしない。

## 条件と再実行手順

ホストは Ubuntu 22.04.5 LTS、開発コンテナは Debian 13.8。Buildroot は `d315b345a1b68487e7ebac9fb7be0949d57ec327`、GCC は 16.2.0、ゲストは Linux 6.18.70-v8 と systemd 262.2。既存の `output-systemd/` を使い、defconfig の再適用なしで増分ビルドした。ビルド前の ccache は 83,311 件中 29,518 件のヒットを累計で記録していた。新規の出力先で SD イメージの写しを作り、A 初回、A 再起動、B 起動の順に同じ写しを使う。

```sh
set -e
docker/msd-dev make -C output-systemd -j2
QEMU_LOG_DIR="$PWD/output-systemd" docker/msd-dev python3 -c '
import os, runpy, sys
bench = "board/cardputerzero/tools/bench/systemd-stage1.py"
main = runpy.run_path(bench)["main"]
main.__globals__["WAVE3C"] += """
value=$(sysctl -n kernel.sysrq)
printf "MSD_KERNEL_SYSRQ=%s\n" "$value"
test "$value" = 32
"""
sys.argv = [bench, "--build", "output-systemd",
            "--out", os.path.join(os.environ["QEMU_LOG_DIR"], "sysrq-powerfail-evidence"),
            "--wave3c"]
main()
'
log=output-systemd/sysrq-powerfail-evidence/slot-b-powerfail.log
rg 'sysrq: Emergency Remount R/O' "$log"
rg 'Emergency Remount complete' "$log"
if rg 'This sysrq operation is disabled|cannot resolve /boot for sync|sync of /boot failed' "$log"; then
    exit 1
fi
```

QEMU 11.1.3 は raspi3ap、512 MiB、icount 無効で起動した。イメージの増分ビルドは 173 秒で終了コード 0。SquashFS から設定を読み出し、`kernel.sysrq = 32` を確認した。

| 入力 | SHA-256 |
|---|---|
| QEMU バイナリー | `622c4b43e03ff872697be5fbde494420d0e088746281daa3d326107abe07bed4` |
| `Image` | `0e95872712f031c7b861e5794a0d582f8b6df37eead905a9ebfa5f8c2c7d4d54` |
| `rootfs.squashfs` | `c2f35a6844bf9f43ca6784e740855d74c92db1d30ed8978add7ce0440eea4bec` |
| 複製前の SD イメージ | `11131acc7994d502c37c0d78c8d3358e8ae369c8744f6ef6c50002011b5ee7dc` |

## 結果

| 試行 | 試験全体（秒） | `kernel.sysrq` | 失敗 unit | アイドル中の SD 書き込み・discard・flush 増分 |
|---|---:|---:|---:|---:|
| A 初回 | 505 | 32 | 0 | 0 |
| A 再起動 | 224 | 32 | 0 | 0 |
| B GPIO6 | 246 | 32 | 0 | 0 |

A 再起動後はゲストの `poweroff` で `reboot: Power down` が出て、QMP quit や強制終了なしで QEMU が終了コード 0 で終了した。

B では GPIO6 通知に続き、カーネルがゲスト起動後 235.119051 秒に `sysrq: Emergency Remount R/O`、235.124446 秒に `Emergency Remount complete` を記録した。SysRq 拒否と `/boot` 同期警告は 0 件。ユーザー空間のサービスによる読み取り専用化の記録は 238.432450 秒だった。`/data` が読み取り専用になり、root の書き込みも拒否された。

すべての採用条件を満たした。生の値は [CSV](2026-12-27-systemd-sysrq-powerfail.csv) に記録した。失敗・中止した試行はない。

## 未確認の点

カーネルはユーザー空間の成功ログより先に緊急処理を完了したが、ユーザー空間のサービスを停止した状態でカーネル単独の効果は分離していない。実機の電源保持時間、SD の内部書き込み、終了中の SD 書き込み量は未確認。

## ログの照合

上記の手順で生成した直列ログの SHA-256 は以下のとおり。

| ログ | SHA-256 |
|---|---|
| `fresh.log` | `a1f21d4941524912f6bace67a380b8837b46fb3225c19deccc08148bab44340f` |
| `restart.log` | `57f0228e4c4d125317f53f6b5dc4fd66b643bc0aff156638f4a68d914927e0e2` |
| `slot-b-powerfail.log` | `74a39fdc2c6a296f2724c80134568fcdccfd23a0b6aa713bdb39194e63431770` |
