# R08: seccomp候補のシステムコール調査

測定と提案のみ。製品のコード、設定、既存フィルターは変更しない。

## 目的と判定

QEMUで製品のプロセスごとにシステムコール名を採り、どの処理のために必要かをコードと照合する。通常運転、有線の切断・再接続、firewall異常、サービス停止を別の区間として集計する。A/B各1回で経路の有無を見る。速度比較や網羅性の証明には使わない。

最初の候補は専用プロセスに制限を適用でき、失敗しても管理コンソール・回復・firewallの遮断に波及しないものとする。少なくとも正常、異常、再試行、停止を各1例確認できない対象は許可リストの施行に進めない。`strace` に出た呼び出しをそのまま許可したり、出なかった呼び出しを不要と判定したりしない。

## 入力と再現

- 基準: main `c09edb5501345f428bfa6984e85be86a3e09b3b9`。実行イメージは同じツリーの `9aceb1f3a9ee36852eedf87573270bdb18c23628` からビルドした[ネットワーク監視子の実験](2026-12-21-r08-network-privileges.md)の製品出力。SD原本は両スロットで共通。新規の書き込み可能なコピーを1枚ずつ作り、製品rootfsは差し替えない。
- SD SHA-256: `6bbbd7b3f78867416a33c45426129a93f7600381e2f7b9a138c0b0c3b3f552f9`。カーネル `Image`: `b696eabbe2b006730de191437697fe8737f33ff220f32b21b82d7a0e3927b2d5`。
- ホストLinux `7.0.0-48-generic`、ゲストLinux `6.18.64-v8`、GCC `15.3.0`（Bootlin `2026.08-1`）。QEMU `11.1.3`、SHA-256 `d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。Buildroot submodule `fdd5941e9753447802dc5fdcd67da3fc31f86659`。
- 試験専用 `strace` 7.3。Buildrootで固定している配布元のtarballのSHA-256は `529634c40910895a9a1f3c5c1e65da2ca9ed72fb158dfc4bcc89efdf05e39b72`。製品ビルドのAArch64クロスコンパイラーで `--host=aarch64-linux-gnu --enable-mpers=no --without-libunwind --without-libdw --without-libiberty`、`CFLAGS=-O2 LDFLAGS=-static` で別にビルドし、stripした。ELFのSHA-256は `faea4d7602026067ed5531bcdc2b786e076af13c7db15cb547ef70d047a345a7`。製品パッケージには追加しない。最初の構築はコンテナーのUID変換により `config.log: Permission denied` で停止し、名前空間内のUID 0で再構築した。

```sh
for slot in A B; do
  python3 board/cardputerzero/tools/bench/seccomp-survey.py \
    --build "$BUILD" --strace "$STRACE_AARCH64" \
    --slot "$slot" --out "$EVIDENCE/$slot"
  python3 tests/rauc-buildroot/fetch-user-qemu.py \
    --build "$BUILD" --bundle "$BUILD/images/msd-update.raucb" \
    --boundary confined --survey-strace "$STRACE_AARCH64" \
    --fresh-only --slot "$slot" --out "$EVIDENCE/rauc-$slot"
done
python3 board/cardputerzero/tools/bench/seccomp-survey-csv.py \
  --slot-a "$EVIDENCE/A/guest.log" --slot-b "$EVIDENCE/B/guest.log" \
  --earlier-wired wired-first A "$EVIDENCE/first-A/serial.log" \
  --earlier-wired wired-first B "$EVIDENCE/first-B/serial.log" \
  --earlier-wired wired-retry A "$EVIDENCE/retry-A/guest.log" \
  --earlier-wired wired-retry B "$EVIDENCE/retry-B/guest.log" \
  --rauc-a "$EVIDENCE/rauc-A/fresh-survey.log" \
  --rauc-b "$EVIDENCE/rauc-B/fresh-survey.log"
```

認証済みの管理コンソールから、読み取り専用のUSB試験媒体に載せたトレーサーを `/run` のtmpfsにコピーする。`/bin/true` の `exit_group` を検出する対照を先に動かす。`strace -ff` で既存スレッドと新しい子を追い、プロセス名、親と子のID、スレッド数、NNP・seccompの状態を記録する。引数と読み書きの内容は集計に出さない。`exec` を挟む同一IDの行は前段のセットアップも含む。短命な子の対応が取れないときは未分類に残す。

`CONFIG_FTRACE` は無効。auditでの記録は代替手段だが、今回はptraceを使う。ptrace自身が時間制限付きのプロトコルや監視の結果を変え得る。起動前に終わった処理、vDSO内だけで済む呼び出し、未実行の分岐は採れない。

## 試行と生データ

最初の有線試行はA/Bとも認証と `exit_group` の対照を通過したが、通常区間の集計前に管理コマンドの待ち時間を超えた（A 912秒、B 902秒、各終了値1）。元のスクリプトはバックグラウンドのtracerに `SIGINT` を送って待っていた。再試行では `strace -I 2` で待機中の割り込みを有効にし、`SIGTERM` でdetachする。初回のPID状態と失敗ログを残し、成功の集合には混ぜない。

再試行はA 767秒、B 762秒で4区間の採取を終えた。ただしA/Bとも有線IPv4取得とDNS応答の成功を確認できず、ゲストはRTCを認識せず、時刻を設定していなかった。DNS監視親は時刻の準備を待つため、プローブとUnboundが観測されなかった。この回のfirewall停止確認では誤ったファイルを見ていたため、検査子の呼び出しは観測として残すが、遮断の成功とは扱わない。次の試行ではUSBネットワーク機器を先に接続し、認証後にホスト時刻をゲストに渡し、制御ソケットの削除を確認する。

[生の呼び出し名集合とSHA-256](2026-12-22-r08-seccomp-survey.csv)は、1試行・1スロット・1区間・1役割につき1行。集合は名前を昇順に並べ、セミコロンで結んだUTF-8文字列をハッシュ化した。全行に入力ログのSHA-256を付ける。`observed` は呼び出しの観測を示すだけで、操作の成功は示さない。`partial` は採取の未完了・tracerエラー・ABI変更、`not-observed` は開始した区間で呼び出しなし、`not-run` は区間自体を未実行。空欄を許可不要とは扱わない。

時刻を設定した有線試行はA 878秒、B 888秒で4区間を完了した。両方でリンクのdown/up、規則消去後のfirewall制御ソケットの削除、3サービスの停止コマンドの終了値0を記録した。リンクの復帰は確認したが、DHCPv4の割当完了マーカーはなく、DoTは `available=0` で公開名の問い合わせも失敗した。CDC Ethernetのprobeエラー `-22` と `-16` も両方にあった。これらのエラーがIPv4未確認の原因かは未確定。遮断後に外向き通信が漏れないことや、再起動後に通信が回復することまでは試験していない。

| 役割 | A: 通常 / 再接続 / 異常 / 停止 | B: 通常 / 再接続 / 異常 / 停止 |
|---|---:|---:|
| DNS監視親 | 33 / 11 / 11 / 21 | 33 / 11 / 11 / 21 |
| DoTプローブ子 | 18 / 18 / 18 / 18 | 18 / 18 / 18 / 19 |
| Unbound | 56 / 0 / 0 / 53 | 56 / 0 / 0 / 0 |
| 時刻監視親 / ntpd | 0 / 0 / 0 / 0 と 64 / 29 / 14 / 8 | 0 / 0 / 0 / 0 と 64 / 29 / 14 / 8 |
| Wi-Fi監視子 | 2 / 2 / 8 / 8 | 2 / 2 / 8 / 8 |
| DHCP監視子 | 2 / 2 / 17 / 17 | 2 / 2 / 17 / 18 |
| firewall監視 | 7 / 7 / 12 / 8 | 2 / 7 / 12 / 8 |
| firewall検査子 | 30 / 0 / 30 / 31 | 30 / 0 / 30 / 0 |
| msd-wifi | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 5 |
| wpa_supplicant | 1 / 2 / 1 / 1 | 1 / 2 / 1 / 1 |
| dhcpcd manager | 9 / 9 / 1 / 6 | 7 / 9 / 1 / 5 |
| dhcpcd root代理 | 13 / 22 / 1 / 4 | 4 / 22 / 1 / 4 |
| dhcpcd root代理の未分類の子 | 0 / 20 / 0 / 0 | 0 / 20 / 0 / 0 |
| dhcpcd network代理 | 3 / 3 / 1 / 1 | 1 / 3 / 1 / 1 |
| dhcpcd control代理 | 2 / 2 / 1 / 1 | 1 / 2 / 1 / 1 |
| その他のdhcpcd | 3 / 6 / 1 / 3 | 3 / 6 / 1 / 3 |
| syslogd / klogd | 5 / 5 / 1 / 1 と 1 / 1 / 1 / 1 | 5 / 5 / 1 / 1 と 1 / 1 / 1 / 1 |
| mdev | 3 / 1 / 1 / 1 | 1 / 1 / 1 / 1 |

0は未観測。時刻監視親は同じPIDでntpdへ `execve` するため、起動前の呼び出しもntpd行に入る。BPF代理は同定できなかった。watchdogはQEMUの既定で無効。CSVは612行。最終の有線202行のうち146行に観測あり、56行は未観測。CSVのSHA-256は `2181bdadbc728052074a11402f9643b7bd6896285e250d5a9cec9d1f00532c46`。生ログ等57点の照合で不一致0件。ハッシュ一覧のSHA-256は `3828026dc303ffdea726117190f94a8c0f3edbeed84c7c1acda36c8e2c3046d9`。

再接続時の `chroot`・`setuid`・`setgid`・`setgroups` は、AのPID 1822とBのPID 1799で観測した。生ログでは各PIDがroot代理の子で、`exec` の記録がなく、親自身には4種ともなかった。子の役割を特定できないため `dhcpcd-privileged-child` に分け、保存ログから再集計した。

無線再接続、profileの永続保存・削除、DHCPv6、ログ回転、実機hotplug、NTS同期は未確認。停止要求は3サービスに限った。

RAUCは製品鍵束で検証できる署名済みbundleへの `rauc info` を試験した。SHA-256は `f70821924a9e65c84c2c763489bf31686b98b61dea7accec26a958abb88cfc76`。A/Bとも、試験HTTPSサーバーが最初の応答を保留している間に、親と `/proc` で識別した取得子にattachした。応答を再開すると両方が `MSD_FETCH_SIGNED_INFO_OK` に達した（A 622秒、B 623秒、各終了値0）。`rauc-nbd` の18種類はA/Bで一致した。`socket`、`connect`、`getsockname`、`getsockopt`、`setsockopt`、`recvfrom`、`sendto` は通信、`poll` に相当する `ppoll` と `clock_nanosleep` は待機、`futex` は同期、`openat`、`fcntl`、`ioctl`、`read`、`write`、`close` はファイルやIPCを含むFD処理、`getpid` と `exit_group` は識別と終了に照合する。個別のFDや引数は未同定。attach前の権限移行・TLS接続、更新install、中断、通信エラーと再接続は含まない。

親と取得子のほか、所属未確認のTIDもある。親の集合を子の許可規則に足さない。

## 現行フィルターとABI

ntpdはNTPsec `1.2.6` の `ntpd/ntp_sandbox.c` の `scmp_sc[]` を使う。生成 `config.h` では `HAVE_SECCOMP_H=1` と `ENABLE_EARLY_DROPROOT=1`、`ENABLE_KILL_ON_TRAP` は未定義。既定動作は `SCMP_ACT_TRAP`、列挙した呼び出しは引数条件なしで許可する。たとえば `clock_adjtime`、UDP送受信、DNS、スレッド生成の `clone` と条件付きの `clone3`、RAM上のdrift等に使うファイル操作がある。AArch64分岐は `faccessat`、`renameat`、`linkat`、`unlinkat` を加える。監査した `ntp_sandbox.c` のSHA-256は `0b6a427e739c7d65b280699960eee2d93166b1e7380ca7016a8fcaf3884c08cd`、`config.h` は `d0140709783f70241439a3bd80032a2cd31c978590112fd757538cef6563802f`。実行中のBPF命令列は取り出していない。

実ビルドの生成ヘッダーを使い、ソースディレクトリーで `aarch64-linux-gcc -E -P -Ibuild -Iinclude ntpd/ntp_sandbox.c` の出力から `scmp_sc[]` を切り出した。90項目のうち75項目が非負で、15項目が負数だった。SHA-256は `0069b5d81c189b9ef89c8ecdbf36e55f89b6826c00e157c1397425d20747c656`。負数はlibseccompの疑似番号で、カーネルに発行できるAArch64のsyscall番号ではない。

[ネットワークランチャー](../../package/msd-network/launch.c)の既存フィルターは、製品ではAArch64以外を終了させ、`io_uring_setup` と `NETLINK_NETFILTER` のsocket作成を `EPERM` で拒否する。それ以外を許可するので、今回の観測を適用済みの許可リストと混同しない。dhcpcd `10.5.2` の非特権側は上流 `src/privsep-linux.c` にもフィルターを持つ。root代理と同じフィルター数と仮定しない。

カーネルには `CONFIG_COMPAT=y` と `CONFIG_COMPAT_BINFMT_ELF=y` がある。今回の製品ELFとトレーサーはAArch64だが、32 bit ABIをカーネルが受け付けないという意味ではない。今後は許可リストの入口で `AUDIT_ARCH_AARCH64` を確認し、ARM EABIへの遷移を別の負の対照で検証する。`fork`、`clone`、`exec` で既存フィルターは継承される。フィルター導入はスレッド起動前とし、既存スレッド群へ適用する場合はTSYNCの成否を検証する。フィルターの重ね掛けは旧規則を緩めない。

## 呼び出しを判断する単位

| 対象 | 照合先と残す責務 | 制限前に埋める穴 |
|---|---|---|
| DNS監視親 | [launch.c](../../package/msd-dns/launch.c) の `wait_until`、`probe_profile`、`start_daemon`。待機、子の生成・回収、状態ファイルのrename、netlink経路通知、firewallの検査 | 親のフィルターはUnbound・プローブ・firewall検査子にも及ぶ。親単独の集合では開始・切替を保証できない |
| DNSプローブ | `probe_profile` のfork子、`reachable`。`connect`・`getsockopt`・`ppoll` で期限付き接続、TLSの読書き・乱数、FD 3へ結果を書いて終了 | 非到達、TLS/DoTの異常応答、IPv4/IPv6、全profileと期限終了。隔離の前後を分ける |
| Unbound | loopbackの53番とDoT、信頼点のRAM更新、DNSSECとイベント処理。socketの作成・bindとファイルのopen・renameを用途で分離 | 再接続、DNSSECの失敗、信頼点の更新、スレッド構成を実測。起動後だけでは不足 |
| 時刻監視親・ntpd | [launch.c](../../package/msd-time/launch.c) の `load_rtc`、`arm_time_change`、`wait_for_time`、firewall検査とntpd起動。ntpdの `clock_adjtime` はRTC用 `ioctl` と別 | NTS再接続、時刻変更通知、RTC実機、毎時drift。既存のntpdフィルターを維持する |
| Wi-Fi・DHCP監視子 | [guard.h](../../package/msd-network/guard.h) の親とのsocket・lock・signal・子回収。DHCP側はnetlinkでアドレス・経路を片付ける | 親の停止・喪失、異常終了、子の強制停止、後始末を分ける。先に適用すると起動子にも継承 |
| firewall監視・検査子 | [monitor.c](../../package/msd-network/monitor.c) と [firewall.c](../../package/msd-network/firewall.c)。監視のroute/netfilterイベント、検査子のrule読み取り、遮断と終了処理 | `sendmsg` 等の集合が同じでも照会と変更、socketのfamily/protocolは別。監視・検査異常時に確実に止まることが必須 |
| `msd-wifi`・wpa_supplicant | [wifi.c](../../package/msd-network/wifi.c) の管理IPC、明示profile保存・削除と補助子、wpa_supplicantのnl80211及びL2。`openat`・`renameat`・`fsync` は保存子を切り分ける | 無線通常・失敗・再接続、実機のioctlやdriver応答。既存のnetfilter拒否を維持する |
| dhcpcd | managerとroot/非root代理。UID変更・chrootと、DHCP・RA・BPF・経路・lease処理を役割別に分ける | 更新・失効・DHCPv6・BPF、代理の起動と上流フィルターの適用点。root代理に非rootの集合を流用しない |
| `rauc-nbd` | HTTPS、親とのUNIX socketpair、eventfd、thread、Range応答処理。親のNBD・非稼働スロット書き込みとは別 | 証明書・伝送・範囲エラー、再接続、利用者中断、完全更新・回復。製品入口で未確認なら施行しない |
| syslogd・klogd | UNIXログ受信、kernelログ入力、RAMへの書き出し。`read`・`write`・`poll` のほか入力元、回転・再開を区別 | リング読み取りと回復ログ、ログ回転、再接続・停止。通常採取だけでは不足 |
| watchdog・mdev | watchdogのdevice `ioctl` と周期を、mdevのuevent・device作成・hook起動から分ける | 実機の停止・電源断・hotplug。mdevの親に掛けるとmodule・回復・入力用のhookにも及ぶ |

同じ名前でも、例えば `read` と `write` はsocket・pipe・ファイルのいずれにも使う。CSVは名前の集合であり、引数や戻り値による用途の確定には使えない。`openat` のpathやTLSの接続先はseccompで認可せず、Landlockと既存の通信制限を維持する。`mmap`、`mprotect`、`brk`、`munmap`、`futex`、`rseq` はglibc・共有ライブラリー・スレッド初期化を含めて照合し、`prctl` や `ioctl` を観測名だけで一律許可しない。

監視子の `wait4`・`waitid`・`kill` は子の回収と停止、DHCP側から起動された補助子の `execve` とnetlink操作はアドレス・経路の後始末に照合できる。firewallの異常区間では監視親から検査子への `clone` 系と `execve`、検査子の `socket`・`sendmsg`・`recvmsg` があり、netfilter規則を読む責務と一致する。dhcpcdのroot代理が再接続に使うファイル・socket操作と、子の `chroot`・`setuid`・`setgid`・`setgroups` は分けて判断する。引数を集計しないため、実際の移行先までは確定できない。syslogd・klogd・mdevの通常区間には待機が多く、ログ回転・kernelログの再開・hotplug時のhookを置き換える根拠にはならない。

DoTプローブで観測した `capset`、`setgid`、`setgroups`、`setuid`、`prctl`、`landlock_create_ruleset`、`landlock_restrict_self` は起動時の権限移行に、`dup3` と `close_range` はFD 3の準備と余分なFDの閉鎖に対応する。`socket`、`connect`、`ppoll`、`getsockopt`、`close` は接続と後始末、`write` と `exit_group` は親への結果通知と終了に対応する。`set_robust_list`、`rt_sigprocmask`、B停止だけの `rt_sigreturn` はfork後のlibcまたはsignal処理と整合する。正常なTLS/DoT処理は未観測なので、この集合だけでは施行できない。ntpdは起動後にA/BともNNP 1、seccomp mode 2、フィルター数1を観測した。`clock_adjtime` は時刻調整だが、名前だけでは同期の成立は判定できない。

Unboundの `epoll_create1`、`epoll_ctl`、`epoll_pwait` はイベント待ち、`bind`、`listen`、`recvmsg`、`sendto` は待受けと通信に対応する。DNS監視親の `pipe2`、`wait4`、`renameat` は結果回収と状態の更新に照合できる。ntpdの `timer_create`、`timer_settime`、`pselect6` は周期処理と待機、`sendmmsg`、`sendto`、`recvmsg` は時刻・名前解決等の通信と整合するが、個別通信は特定していない。wpa_supplicantとmsd-wifiの集合は主に待機で、実際の無線接続や保存子の処理を示さない。CSVの `other` と `unattributed` および引数なしでは用途を特定できない呼び出しは、将来の調査対象であり、許可を提案しない。

## 実装する場合の優先順

1. **DNSのDoTプローブ子**。既存のfork、権限降格、Landlock、結果用FD 3で境界が明確。降格とファイル制限の後、最初の通信の前を候補にする。親は異常をプローブ失敗として扱う。ただし全profileが失敗すると通常のDNSが使えなくなるため、単独子の失敗、上流切替、回復コンソールを同じ試験で確かめる。
2. **syslogdの単体調査**。ローカルUNIXとRAMに絞れる可能性がある。klogdやinitの共通フィルターにはしない。回転・ログ入力の再開・回復時の記録を取れるまでは導入しない。
3. **ネットワークのWi-Fi監視子**。製品デーモンを開始するforkと監視側を分離できるが、異常時の確実な停止が条件。DHCP監視子では経路とアドレスの掃除を足した別案が必要。
4. **`rauc-nbd`**。境界は明確だが、HTTPS更新を不能にする影響が大きい。親でなく子に限定し、署名済み完全更新・中断・通信障害・ローカル更新と回復の対照がそろうまで後段とする。

当面は既存フィルターのあるntpd・wpa_supplicant・dhcpcdへの上乗せ、親子の差が大きいDNS/時刻監視親、Unbound、`msd-wifi`、firewall監視・検査子、watchdogとmdevを見送る。回復・管理コンソール・init全体に共通のフィルターは掛けない。導入時は制限なしの同一UID対照、許可外呼び出しと対応外ABIの負の対照、子・スレッドへの継承、ポリシー導入失敗時に対象だけ起動を拒否することを試験する。
