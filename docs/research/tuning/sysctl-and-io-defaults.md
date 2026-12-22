# sysctlの適用判断とQEMUの既定値

[元の文書](cpu-irq-and-sysctl.md)へ戻る。

VPS向けの調整案を製品にそのまま適用できるか検討し、QEMUの既定値と区別しています。関連する一次資料は[元の文書の出典](cpu-irq-and-sysctl.md#出典)にあります。

## VPS 運用記事との照合

照合した記事は「さくらのAI Engine(基盤モデル無償プラン)×さくらのVPSで、HermesAgentを無人運用してみる」（Qiita、2026-07-24 投稿）です。記事の対象は RAM 2 GB の x86 VPS で、SSH で入る常時接続のサーバーです。MSD/Linux は RAM 512 MB の端末で、SSH を実装せず、rootfs は読み取り専用の SquashFS、init は BusyBox です。

### sysctl を置く場所

Buildroot の BusyBox パッケージは、`CONFIG_BB_SYSCTL=y` で procps-ng を選んでいない場合に `S02sysctl` をインストールします。`S02sysctl` は `/etc/sysctl.d/` などの `*.conf` を読みます。本リポジトリの defconfig はこの条件に当てはまります。CI の成果物の rootfs に `/etc/init.d/S02sysctl` があり、QEMU の起動ログに `Running sysctl: OK` が出ることを確かめました。rootfs に `/etc/sysctl.d/` の設定はありません。rootfs-overlay に drop-in を置けば、起動時に反映されます。【一次】【QEMU】

### `kernel.sysrq = 0` は電源断対策を止める

記事は `kernel.sysrq = 0` で SysRq を全部止めます。MSD/Linux でこれを使うと、電源断対策が動かなくなります。

- `powerfail_suo.c` は GPIO6 の割り込みを受けると `handle_sysrq('u')`（緊急の読み取り専用 remount）を呼びます。【一次】
- `handle_sysrq()` は、まず `sysrq_on()` で `kernel.sysrq` が 0 でないことを確かめ、次に `__handle_sysrq(key, true)` の中の `sysrq_on_mask()` で、remount のビットが立っているかを確かめます。値が 0 だと remount は実行されません。【一次】
- 基底の defconfig は `MAGIC_SYSRQ_DEFAULT_ENABLE=0x1f6` で、remount のビット `SYSRQ_ENABLE_REMOUNT`（0x20）を含みます。QEMU で起動したイメージでも `kernel.sysrq` は 502（`0x1f6`）でした。現在は remount が動きます。【一次】【QEMU】
- 絞る場合は `kernel.sysrq = 32` が候補です。remount だけを残し、キーボードからの他の SysRq を止めます。root が `/proc/sysrq-trigger` に書く経路は `__handle_sysrq(c, false)` なので、値に関係なく動きます。【一次】（ソース）、【推測】（採用の判断）

### 項目ごとの判断

| 記事の項目 | MSD/Linux での判断 | 理由 |
|---|---|---|
| `kptr_restrict = 2`、`dmesg_restrict = 1`、`yama.ptrace_scope = 1` | 候補 | 低コストで、[セキュリティ・ハードニング](../security/threat-model.md)の A 段の sysctl と重なります。Yama は `CONFIG_LSM` で有効です。 |
| `unprivileged_bpf_disabled = 1`、`io_uring_disabled = 2`、`kexec_load_disabled = 1` | 候補（S1 と合わせて判断） | 現在は `BPF_UNPRIV_DEFAULT_OFF=y`（実行時の値は 2）です。BPF と io_uring を Kconfig で外す案は S1 の削減候補と重なるので、外すか sysctl で止めるかを一緒に決めます。基底の defconfig に kexec の設定は見つかっていません。 |
| `kernel.sysrq = 0` | 不採用 | 上記のとおり電源断時の remount が止まります。絞るなら 32 です。 |
| `kernel.panic = 60`、`panic_on_oops = 1` | 候補 | 無人で動く端末に合います。tryboot の試し起動中に panic すると、再起動で元のスロットに戻るので、A/B 更新の失敗検知にも使えます。秒数は watchdog（`S01msd-watchdog` の `-T 15`）と合わせて決めます。現在の cmdline に `panic=` はありません。 |
| `rp_filter`、redirect と source route の拒否、`icmp_echo_ignore_broadcasts` など | 候補 | Wi-Fi や USB ネットワークのクライアントとして使う場合に、送信元を偽った packet、経路の書き換え、broadcast 宛ての ping への応答を防げます。値を書くだけで済みます。 |
| 既定値と同じ値も明示して固定する方針 | 候補 | カーネルの更新で既定値が変わっても設定が変わらないようにする考え方で、固定版の更新確認と同じ発想です。 |
| BBR + fq、TCP バッファー 8 MB、backlog 系、keepalive | 不採用 | サーバー向けの値で、512 MB の端末には大きすぎます。基底の defconfig では `TCP_CONG_BBR=m`、`NET_SCH_FQ=m` です。 |
| zswap | 不採用 | SD 上の swap が前提で、電源断への耐性と書き込み寿命に反します。使うなら zram にします（[電源断耐性・A/B 更新](../storage/README.md)）。 |
| I/O スケジューラーを `none` にする | 実機で測る | 記事の対象は SSD 上の virtio-blk です。カーネルは単一キューのデバイスに `mq-deadline` を選びます（`elevator.c`）。SD 上の rootfs はほぼ読むだけなので、差は小さいと見ています。【推測】SquashFS の読み込みには `read_ahead_kb` のほうが効く可能性があります。【推測】 |
| `noatime`、`compress=zstd:1`（Btrfs） | 対応済み・対象外 | `/data` はすでに `noatime` で、rootfs は SquashFS です。Btrfs は使いません。 |
| マウントオプションの強化（`nodev`、`nosuid`、`noexec`） | 一部対応済み | `fstab` の `/data` は `noatime,nodev,nosuid,data=ordered,errors=remount-ro`、`/tmp` と `/run` は `nosuid,nodev` です。`/data` の `noexec` は互換性の確認が要るため未採用で、[セキュリティ・ハードニング](../security/threat-model.md)の研究項目に残っています。QEMU での確認結果は [2026-10-21-qemu-data-noexec](../../experiments/2026-10-21-qemu-data-noexec.md) にあります。 |
| SSH 強化（tcp_wrappers、鍵認証のみ、ed25519 のホスト鍵、待受アドレスの限定、レート制限） | 対象外 | SSH を実装しない方針です（[SSH・VPN・鍵保管の調査](../security/ssh-vpn-and-keys.md)）。将来、開発用イメージに SSH を入れる場合の確認項目として残します。 |
| unattended-upgrades とサービスの自動再起動 | 対象外 | 更新は `msd-update` による A/B 方式です。 |
| ufw、DNS over TLS、chrony | 対象外（今は） | 待ち受けるサービスがなく、ネットワーク機能を起動時に使っていません。Wi-Fi を使う段階で改めて検討します。 |
| Falco、Suricata | 不採用 | 512 MB の端末には重すぎます。 |
| Lynis | 候補 | QEMU 上で生成イメージを監査する用途に使えます。kernel-hardening-checker の結果と合わせて読みます。 |

## QEMU で取得した既定値

[2026-10-19-tunables-dump](../../experiments/2026-10-19-tunables-dump.md) で、CI の成果物を QEMU（`raspi3b`）で起動し、通常の起動が終わった後の値を取得しました。sysctl 606 項目、ブロックデバイス 1,385 項目、モジュールパラメーター 395 項目などの全一覧は [調整項目の全一覧](tunables-defaults.md) にあります。QEMU の値は実機の値ではありません。

### sysctl の主な値

rootfs に sysctl の設定はないので、すべてカーネルの既定値です。記事の値と違うものを中心に挙げます。

| 項目 | 現在の値 | 記事の値 | MSD/Linux での判断 |
|---|---|---|---|
| `kernel.sysrq` | 502（`0x1f6`） | 0 | 0 は不可。絞るなら 32 |
| `kernel.panic` / `kernel.panic_on_oops` | 0 / 0 | 60 / 1 | 候補。watchdog と合わせて秒数を決める |
| `kernel.hung_task_timeout_secs` / `kernel.hung_task_panic` | 120 / 0 | なし | panic の方針と合わせて検討 |
| `kernel.kptr_restrict` / `kernel.dmesg_restrict` | 0 / 0 | 2 / 1 | 候補 |
| `kernel.yama.ptrace_scope` | 1 | 1 | 同じ。明示して固定する候補 |
| `kernel.unprivileged_bpf_disabled` | 2 | 1 | 2 は「無効だが root が 0 に戻せる」。1 は戻せない |
| `kernel.io_uring_disabled` | 0 | 2 | 候補 |
| `kernel.kexec_load_disabled` | 項目なし | 1 | kexec がカーネルにないため不要 |
| `kernel.perf_event_paranoid` | 2 | なし | 現状維持 |
| `kernel.randomize_va_space` | 2 | なし | 現状維持 |
| `kernel.printk` | `7 4 1 7` | なし | QEMU の cmdline の値。実機は `quiet` があるので異なる【未確認】 |
| `fs.protected_symlinks` / `protected_hardlinks` / `protected_fifos` / `protected_regular` | 0 / 0 / 0 / 0 | なし | 候補（1、1、1、2）。カーネルの既定は 0 で、一般のディストリビューションでは init が設定します。BusyBox の init は設定しません |
| `fs.suid_dumpable` / `kernel.core_pattern` | 0 / `core` | なし | 現状維持 |
| `dev.tty.ldisc_autoload` | 1 | なし | 候補（0） |
| `net.core.bpf_jit_harden` | 0 | なし | 候補（2）。BPF を Kconfig で外すなら不要 |
| `vm.swappiness` | 60 | 60 | swap がないので効果なし。zram を入れるときに決める |
| `vm.dirty_ratio` / `vm.dirty_background_ratio` | 20 / 10 | なし | `/data` の書き込みと電源断の観点で、実機で測る |
| `vm.dirty_expire_centisecs` / `vm.dirty_writeback_centisecs` | 3000 / 500 | なし | 同上 |
| `vm.page-cluster` | 3 | なし | zram を入れるなら 0 が候補 |
| `vm.min_free_kbytes` | 3,869（`mem=512M` で 2,791） | なし | 実機の RAM で決まる |
| `vm.overcommit_memory` / `vm.panic_on_oom` | 0 / 0 | なし | 現状維持 |
| `net.ipv4.conf.all.rp_filter` | 0 | 1 | 候補 |
| `net.ipv4.conf.all.accept_redirects` / `secure_redirects` / `send_redirects` | 1 / 1 / 1 | 0 / 0 / 0 | 候補 |
| `net.ipv4.conf.all.accept_source_route` | 0 | 0 | 同じ |
| `net.ipv4.conf.all.log_martians` | 0 | なし | 現状維持（ログが SD に増えるため） |
| `net.ipv4.tcp_syncookies` | 1 | 1 | 同じ |
| `net.ipv4.icmp_echo_ignore_broadcasts` / `icmp_ignore_bogus_error_responses` | 1 / 1 | 1 / 1 | 同じ |
| `net.ipv4.tcp_congestion_control` / `net.core.default_qdisc` | `cubic` / `pfifo_fast` | `bbr` / `fq` | 現状維持 |
| `net.core.rmem_max` / `wmem_max` | 4,194,304 / 4,194,304 | 8,388,608 / 8,388,608 | 現状維持 |
| `net.ipv4.tcp_max_syn_backlog` / `net.core.somaxconn` | 128 / 4,096 | 1,024 / 4,096 | 待ち受けがないので現状維持 |
| `net.ipv6.*` | 項目なし | 0 など | IPv6 はモジュール（`CONFIG_IPV6=m`）で、読み込まれていない |

`mem=512M` で起動すると、メモリー量から計算される 24 項目が小さくなりました（`fs.file-max` 86,624 → 41,792、`kernel.threads-max` 7,007 → 3,500、`net.ipv4.tcp_mem` の 3 値がほぼ半分など）。実機ではファームウェアの取り分を引いた RAM で決まるので、実機で取り直します。

### I/O スケジューラーとブロックデバイス

| 項目 | `mmcblk0` の値（QEMU） | 備考 |
|---|---|---|
| `queue/scheduler` | `none [mq-deadline] kyber bfq` | 4 方式が組み込み済み（`MQ_IOSCHED_DEADLINE`、`MQ_IOSCHED_KYBER`、`IOSCHED_BFQ` がすべて `=y`）。単一キューなので `mq-deadline` |
| `queue/iosched/*`（mq-deadline） | `read_expire` 500、`write_expire` 5000、`fifo_batch` 16、`writes_starved` 2、`front_merges` 1、`async_depth` 128、`prio_aging_expire` 10000 | |
| `queue/read_ahead_kb`、`bdi/read_ahead_kb` | 128 | SquashFS の読み込みで比べる候補 |
| `queue/nr_requests` | 128 | |
| `queue/max_sectors_kb` / `max_hw_sectors_kb` | 512 / 512 | |
| `queue/rotational` | 0 | 記事が明示している値。SD では既に 0 |
| `queue/add_random` | 0 | |
| `queue/rq_affinity` | 1 | |
| `queue/nomerges` | 0 | |
| `queue/write_cache` | `write through` | QEMU の SD の値。実機のカードでは確かめていない |
| `queue/discard_granularity` / `discard_max_bytes` | 4,194,304 / 4,194,304 | QEMU の SD の値 |
| `queue/io_timeout` | 60,000 | |
| `queue/iostats` | 1 | 0 にすると統計の負荷が減るが、測定に使うので現状維持 |

ブロックデバイスは `mmcblk0` のほかに `loop0`〜`loop7`（`max_loop` 8）と `ram0`〜`ram15`（`brd` の `rd_nr` 16、`rd_size` 4096）がありました。MSD/Linux の用途で `ram*` は使っていません【推測】。

SD 上の rootfs はほぼ読むだけなので、スケジューラーの差は小さいと見ています【推測】。比べるなら、起動時間と `/data` への書き込み中の読み込み遅延を、`mq-deadline`、`none`、`bfq` と `read_ahead_kb`（128、256、512）の組み合わせで実機で測ります。
