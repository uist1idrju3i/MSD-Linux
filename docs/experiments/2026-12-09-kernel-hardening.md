# 承認済みkernel制限とtmpfs noexec

- 状態: 製品build・kernel制限・fresh A/B・GPIO6・network・NTS確認済み。実機は未確認
- 日付: 2026-12-09
- 担当: Devin
- 関連: [候補表](../research/security/kernel-hardening-2026-12.md)

## 目的と仮説

利用者が承認した診断入口の削除とtmpfs noexecを適用する。
powerfailのSysRq-U、nftables、classic BPFを使うseccompは維持できると予想する。
AppArmor・Landlock、/data・/runのexecは変えない。

## 採否の基準（結果を見る前に書く）

製品buildと最終configの照合が成功し、fresh A/Bで以下をすべて満たすこと。
/dev/memなし、debugfs mount失敗、bpf syscallはENOSYS、sysrq=32、
/tmp・/dev/shmで直接実行がEACCES、/runで同じ実行fileが成功。
GPIO6 powerfailでSysRq-Uと/dataのRO化を確認する。
測定区間のSD write回数・sector増分は0。既存host回帰は終了0。

## 条件

基準はmain `6229e1a65eaff71c8c4a5daf93e691fb11b5c5dd`。
Buildroot 2026.11、kernel固定source `a40f735325391b1705161b07f36ed45e1bf04521`。
新規`O=output-kernel-hardening-product`を使い、既存のtool downloadとccacheだけ再利用する。
新規build 1回を計画した。finalize失敗後は同じtreeで1回再開した。
hardeningはfresh A/B各2試行、最初の失敗を除いた各1回で合否を確認する。
性能の結論には使わない。
独立したPR #364のUnbound実装は含めない。

host kernelは7.0.0-48-generic、固定OCIは`msd-dev:local`。
QEMU 11.1.3、guest kernel 6.18.64-v8、Bootlin GCC 15.3.0（2026.08-1）を使用した。
QEMUのSHA-256は`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。
OCI IDは`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
ccacheは共有の累積値で、cacheable 237794、hit 128672、miss 109122。
今回だけのhit率やbuild性能の比較には使わない。

## 再実行

出力先をGitのignore対象にする。初回はこの条件を満たさず、RAUCの鍵保護で停止した。
この試行では`.git/info/exclude`に出力先だけを登録し、追跡設定は変更していない。

```sh
docker/msd-dev make -C vendor/buildroot BR2_EXTERNAL=/work O=/work/output-kernel-hardening-product msd_cardputerzero_defconfig
docker/msd-dev make -C output-kernel-hardening-product -j2
docker/msd-dev python3 .github/scripts/run-host-tests.py --jobs 2 --output-dir output/kernel-hardening-20261209/host-all
docker/msd-dev python3 tests/kernel-hardening/run.py
docker/msd-dev tests/check-kernel-fragment/run.sh
docker/msd-dev tests/msd-network/run.sh
docker/msd-dev python3 tests/msd-time/run.py
```

次をslot A・Bで行う。出力先は既存結果と重ならない名前に変える。
hardening runnerはpowerfailのDT overlayを生成し、SD imageをコピーして2のべきへ拡張する。
kernelとrootfsの内容は変更せず、probeだけを/runへ転送する。
既存boot supervisorで初期化・利用者認証・sudo再認証・QMP終了・process回収を確認する。

```sh
docker/msd-dev python3 tests/kernel-hardening/qemu.py --build output-kernel-hardening-product --out output/kernel-hardening-20261209/qemu-A-02 --slot A
docker/msd-dev python3 tests/msd-network/qemu.py --build output-kernel-hardening-product --out output/kernel-hardening-20261209/network-A --slot A --fresh-only
docker/msd-dev python3 tests/msd-time/qemu.py --build output-kernel-hardening-product --out output/kernel-hardening-20261209/nts-A --slot A --fresh-only
```

## 計測器の検証

noexecで失敗させるELFを/runで実行して正の対照とする。
block counterは既存msd-syncfsで/dataを同期した後から採取する。
初期化によりmasterとdata partitionのcounterが0より大きいことも確認した。

## 最終configと依存の確認

指定・保持する14値を最終configで照合し、14/14が一致した。
AppArmor・Landlockはy、LSM順序は変更前と同一。
BPF・BPF_JIT・SECCOMP_FILTER・NF_TABLESはy、AF_KCMはn。
BPF_SYSCALLをselectする固定sourceのAF_KCMが無効であることも確認した。
BPF_UNPRIV_DEFAULT_OFFの明示yは依存が不成立になるため除いた。
この編集は新規出力先のkernel configure前に行い、最終configを保存した。

従属値の差はBINARY_PRINTF、BPF_LIRC_MODE2、BPF_UNPRIV_DEFAULT_OFF、CGROUP_BPF、
NETFILTER_BPF_LINK、NETKIT、TASKS_TRACE_RCUがyからn、EXCLUSIVE_SYSTEM_RAMがnからy。
SERIAL_SEQUENCEはserial無効化により保存されなくなる。これらへ独立した追加指定はしていない。

## 失敗した照合と保持した範囲

fragment全体の厳密照合は既存のNODES_SHIFT=1で失敗した。
固定kernelではNUMAに依存し、既存のNUMA=nにより最終configから省かれる。
変更前commitのfragmentと従来configでも同じ1件の失敗を再現した。
今回の指定範囲外なので設定・checkerは変更しない。14値の個別照合と区別する。

初回buildはRAUC開発鍵の出力先がignore対象外のため終了2。
local excludeを加えた後、同じ出力先のfinalizeを再開して終了0となった。
設定変更やpackage再configureによる回避は行っていない。

hardening初回A/Bは各475・473秒で通知待ちのTimeoutErrorとなり、SIGTERMで終了した。
両方で制限の全markerとkernelのEmergency Remountは出たが、合格とはしない。
runnerのquiet指定をloglevel=5へ変えた。通知helperの出力はlevel 4であり、
既存supervisorはそのconsole行を待つ。初回にhelperが実行されたかは未確認。
再試験は通知・/dataのRO化・QMP終了まで成功した。

NTSの初回Bは530秒で失敗した。概略時刻設定後、30回のdaemon起動待ちを越えた。
その試行ではlauncher logを採取する前にassertionが終了しており、原因は確定していない。
製品・既存NTS runnerを変えず、新しい出力先で再試験して終了0となった。
同じrunner・imageの再試験成功だけで初回失敗の原因を特定したとは扱わない。

## 結果

hostの既存19 suiteはすべて終了0。network 26件、NTS 14件も成功した。
新規hardening 4件とfragment checkerのunit 6件は成功した。
製品buildは再開後に終了0。最終kernelのSHA-256は
`e0521c1822da969efaed57c783d65ba359928fd813ec80a3e2bc0a076f38ea23`、
sdcard.imgは`38c1b408f0669541f61f600db10ce8abcb8fef15f15ac93d38e274739e24620d`。

hardening再試験はA 468秒、B 465秒で終了0。いずれも/dev/memなし、
debugfsはNo such device、bpfはENOSYS、classic seccompは対象syscallをEPERMで拒否した。
sysrq=32、/proc/sysrq-triggerはmode 0200。
/tmp・/dev/shmの同じELFはEACCES、/runでは実行でき、/data・/runにnoexecはない。
firewall照合とnft ruleset読取りも成功した。

GPIO6では通知、kernelのEmergency Remount R/O、/dataのRO化とwrite拒否を確認した。
QMP quitはackされ、fallbackなし・終了0・回収済み。
ただし/boot不在のsync warningがあり、/bootの同期を実証した試験ではない。
master・p2・p3・p5・p6・p7のwrite回数とsector数は30秒前後で一致した。
masterはA 246回・79192 sector、B 238回・79192 sectorで前後一致した。
これは測定区間の増分0であり、初期設定・powerfail時のwriteを含む生涯0ではない。

既存network runnerはfresh A 551秒・B 559秒で終了0、DHCPv4・IPv6とRAM運用を確認した。
既存NTS runnerはfresh A 962秒・B再試験858秒で終了0、NTS-KEと同期を観測した。
UID/GID 204、seccomp mode 2、資格情報とwrite増分0も確認した。
同期markerは測定時点の観測で、長時間の同期安定性は結論しない。

## 一時領域の監査

rootfs overlayとpackageの/tmp・/dev/shm直接参照はfstabの2行だけだった。
testsのguest側は今回の拒否試験だけ。fetch-user-qemuの/dev/shmはhostのHTTPS証明書置場である。
hostのTemporaryDirectoryでELF・stubを実行する試験に製品mount flagは適用されない。
RAUCはmountprefix=/run/rauc、更新入口とbackendは/run/msd-raucを使う。
固定RAUC 1.15.2のsrc/mount.cはMS_NODEV・MS_NOSUID・MS_RDONLYでbundleをmountし、NOEXECは足さない。

## 生結果と入力

[CSV](2026-12-09-kernel-hardening.csv)は失敗を含む120行。
[証拠archive](2026-12-09-kernel-hardening-evidence.tar.gz)は93資料、254372 byte。
SHA-256は`604586a14461fbd3dba9a565ccc30f2014fad188f48db6c2648e1b24babde096`。
最終・基準config、差分、14値の照合、実行sourceのhash、版情報、
失敗を含むserial log・process回収結果・host結果・監査grepを含む。
archive内のSHA256SUMSを全件再計算して照合した。
大型のbuild全logとPCAPは同梱せず、hashとbuild末尾を残す。
再実行は上記commandを使う。時刻・鍵・PID・新しい通信は変わるため、再実行時のhash一致は求めない。

## 未確認

実機のLCD・keyboard、物理電断、SD内部FTL、firmware trybootは対象外。
このimageでの実bundle install・rollback、全bench、持込みJIT・libffi、push後CIは未確認。
今回追加した試験はproduct imageへ入れていない。
