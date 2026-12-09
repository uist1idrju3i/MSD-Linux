# 製品kernelの強化候補と全option（2026-12）

[security索引](README.md) / [全optionの読み方](../../experiments/2026-12-08-kernel-hardening-options/README.md) / [実験と生結果](../../experiments/2026-12-08-kernel-hardening.md)

## 範囲と判断の扱い

2026-12-09に利用者が承認した項目は下表で「採用」とした。
[現在の製品契約](../../design/kernel-security.md)と[採用表](../component-options/kernel-hardening-decisions.csv)、
[適用の実験](../../experiments/2026-12-09-kernel-hardening.md)を参照する。
以下の基準値と全option CSVは採取時の履歴として保持する。

**PR #355取込み後のmainでは認証関係のBR2入力が変わった。**
本書と全option表は以下の採取基準を保持し、再生成していない。
[入力変更と再確認の範囲](../../experiments/2026-12-08-kernel-hardening.md)を参照する。

**設定は変更していない。** 基準はmain `edd1c4316fc6f3cebb5d3a55c9bf718f2bd959e8`、Buildroot 2026.11、Raspberry Pi kernel 6.18.64-v8。
kernel固定sourceは`a40f735325391b1705161b07f36ed45e1bf04521`。
`.config`の設定、sourceで分かるconsumer、実行中の実効状態を分ける。今回は起動中のmount・sysctl・LSM一覧を測っていない。
以下の「要判断」は利用者に見える機能、debug・回復、性能を変えるため承認が先という意味で、設定の採用を意味しない。
R02の承認済みroot lock等と、この基準mainでの未実装状態も混同しない。

kernelの全18,430 symbol、BR2の全9,323 symbolを型付きで採取した。
通常の.configに保存されたものは各6,847・3,440で、依存不成立等で保存されないものを各11,583・5,883追加している。
外国architecture専用でARM64のKconfig graphに定義されないkernel option、定数、未定義の参照名、無名choiceは数えない。
これは全package内部のconfigure option・BusyBox個別optionの棚卸しではない。

## 候補の推奨

表の名前は`CONFIG_`を省略した。値はbuilt .configとnative parserによる非保存値。
いずれも性能差の数値は未測定。保持する機能も、存在するだけで保護が強制されるとは扱わない。

| 対象・現在値 | 利益と制約・repo内の利用 | 推奨と利用者判断 |
|---|---|---|
| DEVMEM=y | rootから物理memoryを操作する面を減らせる。repoの製品tool・tests・benchに直接consumerは未検出。手動MMIO診断は失う | **採用: n**。2026-12-09承認。root侵害後の万能防御ではない |
| STRICT_DEVMEM=n、IO_STRICT_DEVMEM=n（後者は依存不成立で未保存） | 前者はRAM等、後者はdriver使用中I/O領域へのaccessを制限。I/O診断の互換性を狭める | **要判断: DEVMEMを残す場合は両方y候補**。DEVMEM=nとの同時必須指定ではない |
| DEBUG_FS=y、DEBUG_FS_ALLOW_ALL=y | kernel内部の読書き面。製品fstabにdebugfs mountはないが、rootは後からmount可能。write-inventoryの診断がtracing pathを列挙する | **採用: DEBUG_FS=yを保持しALLOW_ALLからDISALLOW_MOUNTへ**。2026-12-09承認 |
| DEBUG_FS_DISALLOW_MOUNT=n、DEBUG_FS_ALLOW_NONE=n | 前者はfilesystem登録を止めAPIを残す。後者はAPIによるnode作成も拒否しdriverの分岐を変える。command lineのdebugfs=で上書き可能 | **採用: DISALLOW_MOUNT=y**。2026-12-09承認。ALLOW_NONEやDEBUG_FS=nは採らない |
| BPF_SYSCALL=y | bpf() loaderの攻撃面。repoで製品loader・bpftool等は未検出。RAUC・cryptsetup・Btrfsの必須APIではない。seccompやclassic socket filterを同じ機能として消さない | **採用: n**。2026-12-09承認。管理者の将来のBPF診断・network機能を失う |
| BPF_JIT=y、BPF_JIT_DEFAULT_ON=y | JIT自体にも攻撃面があるが、単独無効化はclassic/eBPFの処理速度を落とし得る。seccomp/filterへの影響を含め未測定 | **要判断**。BPF_SYSCALL廃止と分ける。単独nの自動採用はしない |
| BPF_JIT_ALWAYS_ON=n | yはinterpreterを除き、その実装の攻撃面を減らす一方、JITをruntimeで無効化できなくする | **要判断: eBPFを残すならy候補**。BPF_SYSCALL=nなら非適用 |
| BPF_UNPRIV_DEFAULT_OFF=y（fragmentで明示） | unprivileged_bpf_disabledの初期値は2。非特権loaderを既定で止め、管理者による0への復帰は許す。1のrebootまで不可逆なlockと異なる | **依存で非適用**。2026-12-09のBPF_SYSCALL=nにより明示yを除く。旧基準のsysctl値は未採取 |
| MAGIC_SYSRQ=y | 配送powerfail moduleがhandle_sysrq('u')を呼ぶ。nやsysrq=0は既存の非常時remount stepを失わせる | **y保持**。checkerの無効化推奨をそのまま適用しない |
| MAGIC_SYSRQ_SERIAL=y、SERIAL_SEQUENCE="" | serial BREAK経由の操作面を減らせるが、物理debug・回復手段を失う。通常のserial gettyとは別機能 | **採用: SERIAL=n**。2026-12-09承認。通常consoleとpowerfailは別に試験 |
| MAGIC_SYSRQ_DEFAULT_ENABLE=0x1f6（502） | 現在はconsole/keyboard、sync、remount、signal、reboot、niceのbit。debug dump bitは含まない。kernel側handle_sysrqもmaskを見る | **採用: 0x20**。2026-12-09承認。remount bitは残す。rootの/proc/sysrq-triggerはmaskを見ないのでroot操作の一般禁止にはならない |
| SECURITY_APPARMOR=y | profileを付けたprocessの制限基盤。repoにprofile loader・policyの統合は未検出。有効化だけでprocess全体を保護しない | **保持**。profile導入・enforce化は利用者判断と正負の試験が別途必要 |
| SECURITY_LANDLOCK=y | 自己制限用のABI基盤。ruleset適用callerは未統合。追加時はfile/FD・ABI・TCP制約の費用を調べる | **保持**。ruleset追加による動作変更は要判断 |
| LSM="landlock,lockdown,yama,loadpin,safesetid,apparmor,selinux,smack,tomoyo,ipe,bpf" | 文字列は実働LSM一覧ではない。例えばSECURITY_LOCKDOWN_LSM=n。未buildのLSMは順序を記しても有効化されない | **順序保持**。削除・並替えを容量や速度の改善と断定しない。lsm=/security=引数とruntime一覧は別確認 |

### SysRqの依存を外せない理由

[配送patch](../../../package/m5stack-cardputerzero/0001-powerfail-sync-and-notify.patch)のpowerfail処理は、userspace通知と独自同期の後に`handle_sysrq('u')`を呼ぶ。
固定kernelの`drivers/tty/sysrq.c`は`handle_sysrq`から`sysrq_on()`を経て、maskを調べる`__handle_sysrq(key, true)`へ進む。
そのため0を提案する前に「このkernel内callerはmaskを無視するのではないか」も調べたが、無視しない。
一方、同じfileの`write_sysrq_trigger`は`false`を渡す。rootのproc書込みに関する説明をkernel内callerへ転用してはいけない。
[test-powerfail](../../../board/cardputerzero/qemu/test-powerfail.sh)とsysctl-ramoops benchはSysRq要求・remount・再起動を別に判定する。
今回、実機IRQ・moduleの実load・実効maskは測っていない。kernel内の呼出しと現在のbuild設定に基づく互換性上の注意である。

## noexecはmountごとに決める

noexecはKconfigの単一optionではない。下表はsourceと既存target treeからの静的整理で、起動中のmountinfoではない。
直接ELF実行やfile-backed executable mappingを狭めるが、`sh file`等のinterpreter読込み、匿名実行memory、全てのmemfdを一括で止める保証ではない。

| path | 現在の構成・noexec | consumer・費用 | 推奨 |
|---|---|---|---|
| /data | msd-data-bootがBtrfsをnoatime,nodev,nosuid,compress=zstd:3でmount。noexecなし | LUKS2のmapper、RAUCの状態・local bundle、Btrfs。保存bundleを読むこと自体はexec不要だが、利用者の持込みprogramを制限する | **要判断**。領域別制限を比較し、全体noexecは保留 |
| /data/home | 独立mountなし。基準mainのtargetにはまだhomeなし。後から置くhomeは/dataを継承 | 承認済みR02のmuromi home、持込みELF・venv・~/.local/binとの契約が変わる | **要判断**。homeの一律noexecは勧めず、実行用領域を決めてから |
| /tmp | tmpfs mode=1777,nosuid,nodev、noexecなし | 一時ELF、installer、file-backed JIT等は影響を受け得る。必須の製品直接execは未検出で、互換性保証ではない | **採用: noexec**。2026-12-09承認。直接ELF実行を拒否する |
| /run | tmpfs mode=0755,nosuid,nodev、noexecなし | RAUC mountprefix=/run/rauc。fs-compare seed、seedrng-zramのmsd-pressure、openssl-cnfのkmod-probeは/runの実行を使う | **要判断・保留**。benchの変更とRAUC install/hookを含む比較が必要 |
| /dev/shm | tmpfs mode=1777だけ。noexec/nosuid/nodevなし | 共有memoryのfile-backed PROT_EXECを妨げ得る。製品での該当consumerは未検出 | **採用: nosuid,nodev,noexec**。2026-12-09承認。libffi等の全用途の互換性保証ではない |
| /var | 独立mountなし。/var/libはRO root上、cache/log/spool/tmpは/tmpへ、run/lockは/runへsymlink | 一律の/var noexec追加では実体の違いを表現できない。新しい可変mountを足す理由もない | **実体ごとに判断**。/tmpと/runの承認・試験に従う |

RAUC 1.15.2の`src/mount.c`はbundleを`MS_NODEV|MS_NOSUID|MS_RDONLY`で別mountし、NOEXECは指定していない。
親の/runがnoexecでも、新しい別mountへの同じflagの伝播を保証しない。bundle hookがあればbundle内から実行する契約もある。
製品のbootloader backendはRO側`/usr/libexec/msd/rauc-bootloader`であり、`/data`上のbundleを直接ELFとして実行しているわけではない。
`/etc` overlayも別mountで、upperが/runにあることだけからnoexecを推定しない。
古い[data-noexec実験](../../experiments/2026-10-21-qemu-data-noexec.md)はext4・旧updater用で、現在のBtrfs・RAUCの合格証拠ではない。

## repoの用途と代替策

RAUCはloop/dm-verity/SquashFS、cryptsetupはdm-cryptと暗号、BtrfsはFSと圧縮・checksumを使う。
今回の候補である/dev/mem、debugfs filesystem、bpf() syscallは、その必須の代用品ではない。
`bench/s17-dm-log-writes.sh`の`debugfs -R`はhostのe2fsprogs toolであり、kernelのDEBUG_FSとは無関係である。
ただし未検出は外部toolを含む不使用証明ではない。検索式と結果を実験archiveへ保存する。

| 手段 | 比較する理由・限界 |
|---|---|
| build時に機能を除く | 攻撃面を減らすが、再buildなしで回復できない。DEVMEM/BPF廃止はこの選択 |
| boot引数・sysctlで制限 | debugfs=no-mount等で先に影響を比較できる。管理者の変更可能性と起動時の値を別に検査する |
| DAC・capability・LSM・seccomp | 権限境界とprocess単位の制限。全利用者の機能を落とす設定の代替候補。ただしpolicyが必要 |
| mount分離・noexec | 書込み先と実行先の整理。interpreter制限や設定file保護の代わりではない |

新しい自作LSMは提案しない。[既存の権限比較](principles.md)と[強制の検証条件](verification.md)を再利用する。
kernel/Buildrootの設定は既存fragment・defconfigから渡せる。sysctl・mount flag・AppArmor profile・Landlock rulesetはbuild optionとは別のruntime設定である。

## checkerと版の限界

固定kernel-hardening-checker 0.6.17.1の全結果は[JSON](../../experiments/2026-12-08-kernel-hardening-checker.json)・[text](../../experiments/2026-12-08-kernel-hardening-checker.txt)。
kernel .configとslot Aの登録cmdlineを入力し、271件中OK 181、FAIL 90。内訳はKconfigが150/79、cmdlineが31/11。
sysctlは採取していないのでcheckerへ渡していない。FAIL数は脆弱性件数でも、90変更の承認でもない。
例えばMAGIC_SYSRQの一律廃止は上記consumerに反する。未build・依存・複合条件の判定は個別に読む。

確認時のkernel.org latest stableは7.3.8だが、固定Raspberry Pi forkを置き換える提案ではない。
Buildrootのstable tagは2026.11、checkerのtagはv0.6.17.1を確認した。GitHub releases APIの404も記録し、tag調査と分けた。
最新版kernelとの全option差分・新機能採用・性能比較は今回は行っていない。候補の意味は固定sourceのKconfigで確認した。

一次資料: 固定sourceの[lib/Kconfig.debug](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/lib/Kconfig.debug)、
[kernel/bpf/Kconfig](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/kernel/bpf/Kconfig)、
[SysRq実装](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/drivers/tty/sysrq.c)、
[LSM設定](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/security/Kconfig)、
[SysRq文書](https://docs.kernel.org/6.18/admin-guide/sysrq.html)、
[Landlock](https://docs.kernel.org/6.18/userspace-api/landlock.html)、[AppArmor](https://docs.kernel.org/6.18/admin-guide/LSM/apparmor.html)。
