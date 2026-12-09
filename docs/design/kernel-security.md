# kernelの診断入口と実行可能mount

## 承認した製品設定

2026-12-09の利用者承認により、次だけを変更する。
[全optionの採取基準](../research/component-options/kernel-config.csv)と
[候補の比較](../research/security/kernel-hardening-2026-12.md)を使い、
[採用表](../research/component-options/kernel-hardening-decisions.csv)で現在の入力を区別する。
以前の全option CSVは測定時の値を保持し、現在値へ書き換えない。

| 対象 | 製品の入力 | 失う機能・保持する機能 |
|---|---|---|
| DEVMEM | n | /dev/memからの手動MMIO診断を除く。root侵害全体の防止ではない |
| DEBUG_FS | y、DISALLOW_MOUNT=y、ALLOW_ALL=n | driver内APIは残し、debugfsのfilesystem登録を止める。ALLOW_NONEは採らない |
| BPF_SYSCALL | n | bpf syscall loaderを除く。classic BPFとseccomp、nftablesは残す |
| MAGIC_SYSRQ | y、SERIAL=n、DEFAULT_ENABLE=0x20 | serial BREAKのSysRqを除き、remount bitを残す。serial gettyは別機能 |
| /tmp・/dev/shm | nosuid,nodev,noexec | 直接ELF実行とfile-backed executable mappingを制限する |
| AppArmor・Landlock | 変更なし | profile・rulesetの統合は別の課題 |
| /data・/run | execを維持 | userのprogramとRAUCの実行領域を今回制限しない |

## powerfailとSysRq

配送する[powerfail patch](../../package/m5stack-cardputerzero/0001-powerfail-sync-and-notify.patch)は、
通知と独自同期の後にkernelの`handle_sysrq('u')`を呼ぶ。
固定kernelの`drivers/tty/sysrq.c`ではこの関数が`__handle_sysrq(key, true)`へ進みmaskを検査する。
`sysrq_mountro_op`の`enable_mask`は`SYSRQ_ENABLE_REMOUNT`、定義値は`0x0020`である。
したがってmask 32はこの経路を許可する。mask 0への変更は同じ扱いではない。

`/proc/sysrq-trigger`は同じ実装でmode 0200として作られ、
`write_sysrq_trigger`から`__handle_sysrq(c, false)`へ進むためmaskを検査しない。
mask 32をrootによる任意SysRq操作の禁止とは扱わない。
SERIAL=nはserial BREAK受付の制限であり、kernel内callerを取り除かない。

## BPFの依存

固定sourceでBPF_SYSCALLをselectするAF_KCMは基準configでn。
CGROUP_BPF等の従属機能はBPF_SYSCALL=nで利用できなくなる。
BPF_UNPRIV_DEFAULT_OFFもBPF_SYSCALLに依存するため、従来の明示的なy指定を除く。
このsysctlによる制限を弱めるのではなく、対象のsyscall自体を除く変更である。
SECCOMP_FILTERは`arch/Kconfig`でHAVE_ARCH_SECCOMP_FILTER、SECCOMP、NETに依存し、
BPF_SYSCALLには依存しない。NETがclassic BPFをselectする。
guestでbpfのENOSYSだけでなく、classic filterによるsyscall拒否とnftablesの有効性も確認する。

## noexecと一時領域

RAUCのmountprefixは`/run/rauc`。製品wrapperのwork directoryも/run内で、
bootloader backendはROの`/usr/libexec/msd/rauc-bootloader`に置く。
RAUCのbundle mountは別mountであり、親の/tmpや/dev/shmのflagを継承する前提にしない。
host側のtestはmktemp配下にstubやELFを作って実行するが、製品のfstabはhostへ適用しない。
製品の直接execとhostのfixtureを分けて調べる。

noexecは`sh file`のようなinterpreterによる読込みを止めず、任意コード実行の一般的な禁止ではない。
測定用benchには独自の一時領域があり、今回の合格を全benchの互換性へ広げない。
設定変更で永続writeは増やさない。機能の確認と実機の電断耐性は別である。

## 確認の範囲

[実験記録](../experiments/2026-12-09-kernel-hardening.md)に最終config、build、
fresh A/B、GPIO6によるSysRq-U、block counter、失敗試行を記録する。
QEMUはLCD・keyboard・物理電断・SD内部FTL・firmware trybootを検証しない。
