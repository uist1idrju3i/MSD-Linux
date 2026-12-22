# CPU・割り込み・sysctl の調整余地

2026-11 の追記: 現行 [linux.fragment](../../../board/cardputerzero/linux.fragment) は `CONFIG_BCM2835_WDT=y`、`CONFIG_PSTORE=y`、`CONFIG_PSTORE_RAM=y` を設定し、[S01msd-watchdog](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S01msd-watchdog) が watchdog を起動します。Buildroot の `vendor/buildroot/package/busybox/S02sysctl` は一般設定を読み込みますが、製品 overlay に sysctl drop-in はありません。[S11 watchdog 試験](../../experiments/2026-10-20-s11-qemu-watchdog.md)は QEMU のみ、[S21 sysctl/ramoops 試験](../../experiments/2026-10-21-s21-qemu-sysctl-ramoops.md)の drop-in と ramoops DTB は試験専用で、製品への採否は未決定です。現行 `linux.fragment` に `IKCONFIG` と `workqueue.power_efficient` の明示設定はありません。実機の動作と RAM 保持は未確認です。

## 調査範囲

確認基準日は 2026 年 10 月 19 日です。対象カーネルは本リポジトリが指定する Raspberry Pi Linux commit `234188315037848e5b07d65b85d38edc64095caa`、Buildroot は gitlink commit `d6061d653d7fb215c2409c59e4bfad1b9d677215`、M5 ドライバーは gitlink commit `75518549a2640486f5d13ea72ca4935b198d7c20` です。Raspberry Pi の設定資料は documentation commit `ddea98e98dafe9419feb4fd82710c2fbdef7dc44` を読みました。

調べた問いは次の 3 つです。

1. RP3A0（BCM2837）の 4 コアを使い切れているか。irqbalance は効くか。
2. あえて 1 コアだけを動かし、電力と熱の余裕を 1 コアに集めると速くなるか。
3. VPS 向けの運用記事（sysctl、I/O スケジューラー、SSH 強化など）のうち、MSD/Linux に当てはまるものはどれか。

ソースと公式資料を読んだ結果です。CM0 実機と QEMU のどちらでも測っていません。効果の見込みは【推測】と記します。

## 割り込みの分散と irqbalance

| 確認したこと | 内容 | 確認度 |
|---|---|---|
| 担当コアを指定できるか | 周辺機器の割り込みを扱う `armctrl_chip`（`irq-bcm2835.c`）と、その上位の `bcm2836_arm_irqchip_gpu`（`irq-bcm2836.c`）は `irq_set_affinity` を持ちません。そのため `/proc/irq/*/smp_affinity` を書き換えても担当コアは変わらず、irqbalance は何もできません。 | 【一次】 |
| カーネルがすでに分散しているか | SMP 構成では `armctrl_chip` の `.irq_ack` が `bcm2836_arm_irqchip_spin_gpu_irq()` を呼びます。この関数は `LOCAL_GPU_ROUTING` を書き換え、周辺機器の割り込みの送り先を、動作中の次のコアへ順に回します。4 コアへの分散は、irqbalance なしで行われています。 | 【一次】 |
| 結論 | irqbalance を入れても分散は変わらず、常駐プロセスが 1 つ増えるだけなので採用しません。割り込みが多い処理（Wi-Fi など）で 1 コアに偏る問題が実機で見つかった場合は、RPS/XPS などソフトウェア側の分散を別に検討します。 | 【推測】 |

## コア数・周波数・熱

| 確認したこと | 内容 | 確認度 |
|---|---|---|
| 周波数はコアごとか | DT の `__overrides__` は `arm_freq` を cpu0〜cpu3 の `clock-frequency` に同じ値で渡します。cpufreq は `raspberrypi-cpufreq` がファームウェアのクロックから上限と下限を求め、`cpufreq-dt` に渡します。周波数は 4 コアで 1 系統です。1 コアだけを速くする仕組みはありません。 | 【一次】 |
| 上限 | 公式資料の既定値表では、Pi Zero 2 W（CM0 と同じ RP3A0）は `arm_freq` が 1000 MHz、`arm_freq_min` が 600 MHz です。CM0 の値は資料の表にありません。 | 【一次】（Zero 2 W）、【未確認】（CM0） |
| `arm_boost=1` の効果 | 公式資料は「ボードとファームウェアが対応する最高周波数に上げる」と説明します。既定値表で `arm_boost` によって値が変わるのは Pi 4B R1.4（1500 → 1800 MHz）だけです。CM0 で値が変わるかは分かりません。`board/cardputerzero/config.txt` のコメント「Enable the Raspberry Pi 3 CPU boost mode」は、資料の説明と一致しません。 | 【一次】（資料）、【未確認】（CM0 の実効値） |
| 使わないコアを止められるか | `bcm2837.dtsi` の 4 コアは `enable-method = "spin-table"` です。arm64 の `smp_spin_table_ops` には `cpu_init`、`cpu_prepare`、`cpu_boot` しかなく、`cpu_disable` と `cpu_die` がありません。実行中に `/sys/devices/system/cpu/cpuN/online` へ 0 を書いてコアを止めることはできません。 | 【一次】 |
| `maxcpus=1` | 起動オプションで 3 コアを起こさず、ファームウェアの待機ループに残すことはできます。待機中のコアがどれだけ電力を使うかは資料がなく、OS が使っていないコアは普段から待機命令で止まっているため、節電効果は小さいと見ています。 | 【推測】 |
| 熱による減速 | 公式資料によると、80〜85°C で Arm コアが、85°C を超えると Arm コアと GPU が減速します。`temp_soft_limit` は 3A+/3B+ 専用です。電圧が 4.63 V（±5%）を下回った場合も減速します。 | 【一次】 |
| 1 コアに集める効果 | 周波数の上限は上がらないので、短い処理は 4 コアのほうが速いはずです。効果がありうるのは、長い高負荷で 4 コアだと 80°C に達して減速し、1 コアなら達しない場合だけです。筐体内の温度上昇を測るまで判断できません。 | 【推測】 |
| 現在の制御方針 | 基底の `bcm2711_defconfig` は `CPU_FREQ_DEFAULT_GOV_ONDEMAND=y` で、`schedutil`、`conservative`、`powersave`、`userspace` の各 governor も組み込みます。`linux.fragment` はこれを変えていません。`CPU_IDLE=y` ですが、`bcm2837.dtsi` に `idle-states` はありません。 | 【一次】 |
| ユーザー空間のビルド | `BR2_cortex_a53=y` で、最適化は Buildroot の既定 `BR2_OPTIMIZE_2`（`-O2`）です。 | 【一次】 |

### 実機で比べる候補

どれも実機でしか測れません。QEMU では温度、電力、実際の周波数、ファームウェアによる減速を再現できません。

| 候補 | 測る値 |
|---|---|
| `ondemand`（現状）、`schedutil`、`performance`、起動中だけ `performance` にして起動後に戻す案 | 起動時間、`scaling_cur_freq` と `vcgencmd measure_clock arm` の差、温度、消費電流 |
| `maxcpus=1` と 4 コア | 長時間の負荷での処理量、温度の推移、`get_throttled` の減速ビット |
| `arm_boost=1` の有無 | `vcgencmd get_config arm_freq` と実クロック |
| `/proc/interrupts` の各コアの数 | 割り込みが本当に 4 コアへ回っているか |

## VPS 運用記事との照合

[この節の本文](sysctl-and-io-defaults.md#vps-運用記事との照合)へ移しました。

- <a name="sysctl-を置く場所"></a>[sysctl を置く場所](sysctl-and-io-defaults.md#sysctl-を置く場所)
- <a name="kernelsysrq--0-は電源断対策を止める"></a>[`kernel.sysrq = 0` は電源断対策を止める](sysctl-and-io-defaults.md#kernelsysrq--0-は電源断対策を止める)
- <a name="項目ごとの判断"></a>[項目ごとの判断](sysctl-and-io-defaults.md#項目ごとの判断)

## QEMU で取得した既定値

[この節の本文](sysctl-and-io-defaults.md#qemu-で取得した既定値)へ移しました。

- <a name="sysctl-の主な値"></a>[sysctl の主な値](sysctl-and-io-defaults.md#sysctl-の主な値)
- <a name="io-スケジューラーとブロックデバイス"></a>[I/O スケジューラーとブロックデバイス](sysctl-and-io-defaults.md#io-スケジューラーとブロックデバイス)

## その他のチューニング要素

取得した値と Kconfig から、sysctl と I/O スケジューラー以外の要素を洗い出しました。どれも未実施で、効果は実機で測っていません。

| 分類 | 現状（QEMU で確認した値または Kconfig） | 検討の余地 | 検証 |
|---|---|---|---|
| CPU 周波数 | `cpufreq/parameters/default_governor` は `ondemand`。QEMU では `raspberrypi-cpufreq` の probe が失敗し、policy がない | `schedutil`、`performance`、起動中だけ `performance` | 実機のみ |
| CPU idle | `cpuidle/current_driver` は `none`、governor は `menu`。DT に `idle-states` がない | 待機時は WFI だけと見ています【推測】 | 実機で電流 |
| タイマー・プリエンプション | `CONFIG_HZ=250`、`NO_HZ_IDLE=y`、`PREEMPT=y` | `HZ=100` や `PREEMPT_VOLUNTARY` は起動時間と応答性の比較が必要 | QEMU：命令数 / 実機：時間 |
| workqueue | `workqueue/parameters/power_efficient` は `N` | `workqueue.power_efficient=1`（cmdline）で、待機中のコアを起こしにくくする | 実機で電流 |
| メモリー管理 | `lru_gen/enabled` は `0x0001`（MGLRU 有効）、swap なし、zswap は組み込みで `enabled=N`（compressor `lzo`） | zram を使うなら zswap は無効のまま。MGLRU の `min_ttl_ms` は 0 | QEMU・実機 |
| pstore / ramoops | `PSTORE_RAM=y` だが `ramoops/parameters/mem_size` は 0 で、領域がない | DT か cmdline で ramoops の領域を予約すると、panic の記録を再起動後に読める | QEMU：一部 / 実機 |
| watchdog | `watchdog/parameters/handle_boot_enabled` は `Y`、`open_timeout` 0 | `S01msd-watchdog`（`-T 15`）と panic の秒数を合わせる | 実機 |
| 温度 | thermal zone は `step_wise`、`trip_point_0` は 110°C（critical）。値は QEMU の DT と模擬値 | ファームウェアの減速（80〜85°C）とは別の仕組み。実機で両方を記録 | 実機のみ |
| USB | `usbcore/parameters/autosuspend` は 2 秒、`dwc_otg` の FIQ は有効 | 電力と USB 機器の応答の比較 | 実機 |
| カーネルの機能 | `bcm2711_defconfig` 由来で、CM0 にない機能が組み込みのまま：NVMe、PCIe（`PCIE_BRCMSTB`）、RP1、MACB、KVM、Android binder、NFS、`brd`、DRM、xHCI | S1（カーネルの削減）で外す候補。起動時間と RAM が減る可能性 | QEMU：サイズ・起動 / 実機：全周辺 |
| Kconfig の参照 | `IKCONFIG=m`（`/proc/config.gz` は `configs.ko` を読み込んだときだけ） | 実機での確認用に、`=y` にするか、ビルドの `.config` を成果物に含める（CI の成果物に `.config` が入っていなかった） | CI |
| ulimit | `core file size` 0、`max locked memory` 8,192 kB、`pending signals` 3,503 | 現状維持 | - |
| コンソール | 実機の cmdline に `quiet`、`console=tty1 console=serial0,115200` | `loglevel=` と printk の遅延が起動時間に与える影響（既存の PREEMPT / printk 比較と同じ） | QEMU・実機 |

## 出典

| 項目 | URL | 抜粋・該当箇所 | 確認度 |
|---|---|---|---|
| armctrl の ack と routing | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/drivers/irqchip/irq-bcm2835.c#L156-L173 | `.irq_ack = armctrl_ack_irq` → `bcm2836_arm_irqchip_spin_gpu_irq()` | 【一次】 |
| GPU 割り込みの送り先の切り替え | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/drivers/irqchip/irq-bcm2836.c#L92-L115 | `LOCAL_GPU_ROUTING` を `cpu_active()` の次のコアへ書き換え | 【一次】 |
| spin-table | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/arch/arm/boot/dts/broadcom/bcm2837.dtsi#L49-L99 | `enable-method = "spin-table";` | 【一次】 |
| spin-table の操作 | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/arch/arm64/kernel/smp_spin_table.c#L122-L127 | `cpu_init`、`cpu_prepare`、`cpu_boot` のみ | 【一次】 |
| `arm_freq` の上書き | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/arch/arm/boot/dts/broadcom/bcm2710.dtsi#L18-L23 | `arm_freq = <&cpu0>, "clock-frequency:0", ... <&cpu3>` | 【一次】 |
| cpufreq ドライバー | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/drivers/cpufreq/raspberrypi-cpufreq.c#L40-L53 | ファームウェアのクロックから min/max を求め `cpufreq-dt` を登録 | 【一次】 |
| 基底の defconfig | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/arch/arm64/configs/bcm2711_defconfig#L64-L73 | `CPU_IDLE=y`、`CPU_FREQ_DEFAULT_GOV_ONDEMAND=y`、`ARM_RASPBERRYPI_CPUFREQ=y` | 【一次】 |
| SysRq の既定マスク | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/arch/arm64/configs/bcm2711_defconfig#L1780 | `CONFIG_MAGIC_SYSRQ_DEFAULT_ENABLE=0x1f6` | 【一次】 |
| SysRq のマスク判定 | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/drivers/tty/sysrq.c#L83-L88 | `sysrq_enabled == 1 \|\| (sysrq_enabled & mask)` | 【一次】 |
| remount の有効ビット | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/drivers/tty/sysrq.c#L200-L209 | `.enable_mask = SYSRQ_ENABLE_REMOUNT` | 【一次】 |
| `sysrq_on()` と `handle_sysrq()`、trigger | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/drivers/tty/sysrq.c#L640-L644<br>https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/drivers/tty/sysrq.c#L1212-L1222 | `if (sysrq_on()) __handle_sysrq(key, true);` / `__handle_sysrq(c, false)` | 【一次】 |
| `SYSRQ_ENABLE_REMOUNT` | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/include/linux/sysrq.h#L27 | `0x0020` | 【一次】 |
| 電源断ドライバー | https://github.com/m5stack/m5stack-linux-dtoverlays/blob/75518549a2640486f5d13ea72ca4935b198d7c20/modules/CardputerZero/powerfail_suo.c#L92-L93 | `handle_sysrq('u');` | 【一次】 |
| 既定の I/O スケジューラー | https://github.com/raspberrypi/linux/blob/234188315037848e5b07d65b85d38edc64095caa/block/elevator.c#L743-L751 | “For single queue devices, default to using mq-deadline.” | 【一次】 |
| Buildroot の S02sysctl | https://github.com/buildroot/buildroot/blob/d6061d653d7fb215c2409c59e4bfad1b9d677215/package/busybox/busybox.mk#L348-L354<br>https://github.com/buildroot/buildroot/blob/d6061d653d7fb215c2409c59e4bfad1b9d677215/package/busybox/S02sysctl#L26 | procps-ng なしで `CONFIG_BB_SYSCTL=y` なら導入 / `SYSCTL_SOURCES="/etc/sysctl.d/ ..."` | 【一次】 |
| 周波数・減速の公式資料 | https://github.com/raspberrypi/documentation/blob/ddea98e98dafe9419feb4fd82710c2fbdef7dc44/documentation/asciidoc/computers/config_txt/overclocking.adoc | `arm_boost` の説明、既定値表（Pi Zero 2 W は `arm_freq` 1000、`arm_freq_min` 600）、80〜85°C の減速、4.63 V の低電圧 | 【一次】 |
| sysctl の説明（kernel、vm、fs、net） | https://docs.kernel.org/admin-guide/sysctl/index.html | 各項目の意味と既定値の説明 | 【一次】 |
| `fs.protected_*` | https://docs.kernel.org/admin-guide/sysctl/fs.html | `protected_fifos`、`protected_hardlinks`、`protected_regular`、`protected_symlinks` | 【一次】 |
| mq-deadline の調整項目 | https://docs.kernel.org/block/deadline-iosched.html | `read_expire`、`write_expire`、`fifo_batch`、`writes_starved`、`front_merges` | 【一次】 |
| QEMU で取得した値 | [2026-10-19-tunables-dump](../../experiments/2026-10-19-tunables-dump.md) | CI 成果物（commit `ed426862`）を QEMU 6.2.0 で起動 | 【QEMU】 |
| VPS 運用記事 | https://qiita.com/uist1idrju3i/items/d45408d02e8c39526f5d | 「4. カーネルチューニング」の sysctl と ioscheduler、「3. SSH強化」、zswap、Btrfs のマウントオプション | 【一次】（記事の記述） |
