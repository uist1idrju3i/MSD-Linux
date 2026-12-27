# 実験記録

- [CardputerZeroの既定 init を systemd に切り替える試験](2026-12-27-systemd-default-cutover.md)：製品ビルド、起動、電源断通知、通常終了時のSD書き込みを確かめる。
- [電源断通知でBtrfsを読み取り専用にする試験](2026-12-27-powerfail-btrfs-sysrq.md)：systemdとBusyBoxでGPIO6の通知後にデータを保護できるか確かめる。
- [systemdを既定に変更する前のQEMU試験](2026-12-27-systemd-cutover-gates.md)：起動時サマリー、カーネル単独の電源断処理、通常終了時のSD書き込みを確かめる。
- [S11 QEMU watchdog 試験の初回起動と再起動](2026-12-27-s11-watchdog-harness.md)：製品イメージで初回設定、watchdog reset、再起動時の PIN 入力を確かめる。
- [pstoreコンソールとRAM上の起動時サマリー](2026-12-27-boot-health.md)：BusyBoxの起動、サマリー、アイドル中のSD書き込み、電源断通知を確かめる。
- [systemdの電源断時SysRq-U確認](2026-12-27-systemd-sysrq-powerfail.md)：B起動のGPIO6通知でカーネルの緊急読み取り専用化を確かめる。
- [systemd Stage 1の権限制限と終了試験](2026-12-27-systemd-stage1-hardening.md)：14サービスの権限評価、A/B起動、電源断通知、通常終了を確かめる。
- [systemd Stage 1の実験構成](2026-12-26-systemd-stage1.md)：BusyBoxを残し、Aスロットの起動、RAM、容量、アイドル中のSD書き込みを比較する。

- [Raspberry Piカーネルと実機部品の更新](2026-12-23-kernel-device-refresh.md)：固定値、生成条件、実機未確認の項目を記録する。
- [Buildroot保守枝とUnboundの更新](2026-12-23-buildroot-unbound-refresh.md)：製品・ビルド用パッケージの差分と実効設定を照合する。
- [開発イメージとlintツールの更新](2026-12-23-ci-dev-dependency-refresh.md)：ShellCheckとhadolintを更新し、開発イメージのDebianパッケージ一覧を比較する。
- [QEMU 11.2.0の採用前確認](2026-12-23-qemu-112-review.md)：watchdogパッチの競合で候補を保留し、構築時の失敗を検出する。
- [署名済み無線規制DBの製品イメージ検証](2026-12-23-wireless-regdb.md)：カーネルの署名検証を維持し、仮想無線で国の切り替えを確かめる。
- [Task 22のseed生成](2026-12-23-t22-seed-harness.md)：初回起動後の照合時間とmount解除の失敗を切り分ける。
- [CIのカーネルfragment検査](2026-12-23-kernel-fragment-ci.md)：不一致でステップが停止することを確かめる。

- [release-signingホスト試験のSIGTERM失敗](2026-12-22-release-signing-sigterm.md)：起動通知の書き込みが終わる前に読まれる問題を直す。

- [Task 79の初期リリースからのBluetooth除外](2026-12-22-t79-no-bluetooth.md)：CM0のBluetoothを無効にし、Wi-Fiの配送を維持する。
- [Task 41 / QEMUのicount起動](2026-12-22-t41-qemu-icount.md)：11.1.3と11.1.4の両方が初回起動で時間切れになり、固定版を維持。

- [Task 42のホスト試験の失敗調査](2026-12-22-t42-host-test-flakes.md)：初回の早期入出力は診断を追加し、信号送信と終了確認の順序を試験側で直す。
- [task 68の初回WPA2接続の追試](2026-12-22-t68-wpa2-control.md)：逐次と6並行で制御結果とfirewall検査を比較する。過去の失敗原因は不明。
- [Task 71 / 開発用イメージの電力・無線調査ツール](2026-12-22-t71-dev-image-power-tools.md)：固定APTで追加した8件と両CPUの起動確認。製品は未変更。
- [Task 70 / firewall監視の周期待ち](2026-12-22-t70-firewall-monitor-pidfd.md)：`pidfd`化の前後で通常待機と障害時の停止を比較。

- [R54のパスワード変更と回復リセット後の書き込み](2026-12-22-r54-post-progress-writes.md)：表示終了後のSD全体、データ区画、暗号化解除後の書き込みをQEMUで測る。
- [Task 53 / R08のsyslogdの追加測定](2026-12-22-r08-syslogd-seccomp.md)：A/Bでログ回転、SIGHUP、停止を採取。フィルターは保留。
- [Task 53 / R08のWi-Fi監視子の追加測定](2026-12-22-r08-wifi-guard-seccomp.md)：仮想無線で異常終了・停止時の子の回収を採取。フィルターは保留。
- [Task 53 / R08のDoTプローブ子のseccomp](2026-12-22-r08-dot-probe-seccomp.md)：TLS接続とDoT応答を採取し、プローブ子の呼び出しを絞る。
- [Task 53 / R08のseccomp候補調査](2026-12-22-r08-seccomp-survey.md)：システムコールを処理別に調べ、DoTプローブ子を最初の候補にする。製品は未変更。
- [Task 53 / R08のネットワーク常駐プロセスの権限確認](2026-12-22-r08-network-daemons.md)：firewall検査子の継承FDを閉じ、残りのプロセスは役割ごとに現行の境界を確認する。

- [Task 53 / R08のネットワーク監視子の権限削減](2026-12-21-r08-network-privileges.md)：Wi-FiとDHCPの監視子を分けて制限する。

- [Task 53 / R08の時刻サービスの権限削減](2026-12-21-r08-time-privileges.md)：監視親・firewall検査子・ntpdのcapabilityとファイルを絞る。QEMUの追試は1200秒で9/9がカーネル同期。
- [Task 53 / R08のDNSサービスの権限削減](2026-12-21-r08-dns-privileges.md)：監視親・Unbound・DoTプローブの権限とファイルを分ける。

- [Task 53 / R08のHTTPS取得子の隔離](2026-12-21-r08-fetch-boundary.md)：実子の権限とHTTPS到達を測り、完全更新と区別する。

- [Task 53 / R08の実行時権限](2026-12-21-r08-privilege-baseline.md)：隔離変更前のプロセス、FD、名前空間を調べる。

- [NVD API同期と製品別filter](2026-12-18-nvd-api-filter.md)：fixtureではfull/filteredの判定一致と走査時間17.89%、実API bootstrap・差分同期・VEX/state生成を確認。

- [開発用イメージのTrivy対策](2026-12-18-dev-image-refresh.md)：DebianとGoを更新し、amd64の公開ゲート対象を51件から0件に削減。

- [task 59のash履歴RAM化](2026-12-17-t59-ash-history-ram.md)：通常loginと継承shellはUID別RAMへ保存する。空HISTFILE・再起動・環境を消す残存経路を区別する。

- [task 77の端末出力retry](2026-12-17-t77-terminal-retry.md)：1秒期限の再試行とRAM専用observerを実装。旧TTY条件のEAGAIN注入5件と新fixture5件でboot完了、保存progress後の増分0。実機未確認。

- [R54の認証保存とprogress内同期](2026-12-17-r54-auth-syncfs.md)：成功・部分失敗後のsyncfsと読取り経路の非同期を確認し、fresh設定後の遅延writeを比較する。

- [task 59の初回設定後の遅延commit](2026-12-17-t59-first-setup-commit.md)：336 sectorsを初回account保存へ切り分ける。login遅延・init待機・Btrfs観測と、progress内同期の未実装案。

- [task 59のHOME書込み監査](2026-12-17-t59-home-write-audit.md)：ashはcommand substitutionの子とlogoutで履歴を保存する。対話計測とRAM対照を分け、製品未変更・永続履歴は利用者判断待ち。
- [R52のC版firewall製品化](2026-12-17-r52-product-firewall.md)：毎回取得と10秒watchdogをC入口へ移す。full製品build、逐次dual、6並行の接続と通常bootを確認する。

- [R52のfirewall検査時間](2026-12-17-r52-firewall-cost.md)：原本の段階内訳と、毎回取得するC/libnftables候補を比較した履歴。6並行の候補最大1.328秒、当時は製品未変更。

- [task 75の負荷下の制御失敗](2026-12-17-t75-load-control-failure.md)：接続時のfirewall再検査の2秒期限と、失敗後のfixture確認を分ける。R52で継続追跡。

- [R51の初回firewall検査](2026-12-17-r51-monitor-initial-check.md)：初回の期限と再試行、client待機を整合させ、6並行起動と故障停止を検証する。

- [R48のNTS切替とholdover](2026-12-16-r48-nts-holdover.md)：既定pollを維持し分単位の復帰待ちを受容する利用者判断で完了。比較値と通常書込み0の記録。
- [R48調査で見つかったS45起動失敗](2026-12-17-r48-s45-startup.md)：初回checkの2秒制限到達を再現した履歴。当時は製品未修正で、対処はR51へ記録。
- [R50の版下限同期](2026-12-16-r50-floor-syncfs.md)：全save_floor callerの同期をprogress内で待ち、回復後の遅延writeと通常再起動を対照測定する。
- [task 73のboot書込み](2026-12-16-t73-boot-write-272.md)：旧seedの版下限回復272 sectorsと遅延commit、同じdiskの通常再起動0を分ける。
- [task 72のDNS_OFF再検査](2026-12-16-t72-dns-off-recheck.md)：停止中だけ10秒周期とlink/address/route通知を使い、2秒の最小間隔・通知失敗時の継続・前後の復帰を確認。
- [task 72のgateway回復とDNS](2026-12-16-t72-dns-gateway-recovery.md)：全provider停止後の周期再検査を1 bootで再現し、Wi-Fiだけでの自動復帰と設計上の選択肢を記録。
- [R47のUnbound timeout比較](2026-12-16-r47-unbound-ipv6-timeout.md)：不通IPv6、再試行、UDP応答破棄、転送先集合を分ける。
- [有線とWi-Fiの製品併用方式](2026-12-15-dual-network-product.md)：製品buildによる同時接続・切替・故障・保存復元・通常writeの受入れ。
- [DNS・NTSの追加切り分け](2026-12-15-dual-network-services.md)：Wi-Fi側DoT、cold restart、試験CAとlocal NTS serverによる切断後の観測。
- [有線とWi-FiのQEMU併用検証](2026-12-15-dual-network-qemu.md)：metricと実通信、切替、保存復元、write、初回のDNS/NTSの未達。[初期治具の失敗](2026-12-15-dual-network-qemu-failures.md)も保存。
- [wpa_supplicant 2.12.2](2026-12-15-wpa-supplicant-2.12.2.md)：dirclean・patch・製品build・host・QEMU・legal-info・SBOMの更新確認。

- [P1のWi-Fi保存の追加受入れ](2026-12-15-p1-wifi-persist-acceptance.md)：修正image、有線・故障・強制停止、socket競合と失敗の証拠。
- [P1のWi-Fi保存](2026-12-15-p1-wifi-persist.md)：初期実装・厳格loader・同期窓と再起動の記録。

- [QEMU loginの診断](2026-12-15-qemu-login-diagnostic.md)：同一imageで20回のlogin、guardの完全一致、古いBusyBoxと修正patchの未反映を照合。
- [P1の有線優先](2026-12-14-p1-wired-priority.md)：USB NICとhwsimの切替、計画停止・故障停止とRAM状態。

- [収録監査](2026-11-13-research-audit.md)：12主題、raw保全・fs-compareのhash照合・未保存image一覧。
- [P1の仮想Wi-Fi](2026-12-14-p1-hwsim.md)：製品kernelのhwsimと試験専用hostapdによる4条件の確認。
- [P1のWi-Fi管理command](2026-12-14-p1-msd-wifi.md)：RAM管理・TTY・netlink address監視とtest-only DHCPの受入れ記録。
- [P1のfirewall常時監視](2026-12-14-p1-firewall-monitor.md)：netfilter通知・規則削除・監視終了時の停止とwrite計測。
- [P1のDHCP利用option](2026-12-14-p1-dhcp-limits.md)：不要optionの除外・privacy addressと上流MTU動作の確認。
- [P1の必須ICMP](2026-12-14-p1-icmp.md)：型の限定・PMTU低下とecho・redirect拒否の試験。
- [TCP MTU probing](2026-12-14-p1-tcp-mtu-probing.md)：ICMP black holeでの0/1比較と誤検出の危険。

[文書案内](../README.md) / [調査索引](../../RESEARCH.md)。「完了」は条件内の実験終了で、製品採用・実機確認とは別です。Yoctoは見送り。再点検範囲は[Buildroot還元](../research/yocto-migration/buildroot-lessons.md)を参照。

手順は`.agents/skills/experiment-record/SKILL.md`。1件1ファイル、`YYYY-MM-DD-sNN-<short>.md`と同名CSVに記録。S1〜S17以外は`sNN-`を省略。全件を載せ、覆った結論は残し「置換」で新記録へリンク。

[10月の記録](2026-10-index.md) / 以下は11月以降。


- [2026-12の実験記録](2026-12-index.md)
- [Buildroot・カーネル・M5 overlayの保守更新](2026-12-26-dependency-refresh.md)：依存更新のbuildとQEMUを確認。実施中。
- [task 57の段階4基準](2026-12-19-t57-stage4-baseline.md)：mainの実効引数、配布ELF、QEMUの認証と書き込みを記録。
- [task 57の最適化候補の予備比較](2026-12-19-t57-stage4-optimization-screen.md)：`-O2`、部分LTO、SquashFSを個別に比較。製品は未変更。
- [task 57の最適化比較の製品基準](2026-12-20-t57-stage4-optimizer-baseline.md)：現行構成の実効引数、A/B起動・回復、読み出し、書き込みを記録。
- [task 57のOpenSSL・RAUCの最適化比較](2026-12-20-t57-stage4-optimizer-o2.md)：`-O2` の製品サイズ、A/B、SD書き込みを比較。採用保留。
- [task 57のOpenSSL・RAUCの `-Oz` 製品比較](2026-12-20-t57-stage4-optimizer-oz.md)：`-Os`・`-O2` と生成物を比較。採用保留。
- [task 57の部分LTO製品比較](2026-12-20-t57-stage4-optimizer-partial-lto.md)：データ解錠パッケージ3本の実効引数、生成物、A/B起動・回復を記録。
- [task 57のSquashFS level 19製品比較](2026-12-20-t57-stage4-optimizer-squashfs-level19.md)：128 KiBのまま圧縮levelを変え、生成物とA/B起動・回復を比較。
- [task 57のSquashFS 512 KiB製品比較](2026-12-20-t57-stage4-optimizer-squashfs-512k.md)：生成物は縮小し、起動時の読み出しは増加。採用は保留。
- [task 57のコンパイラーの保護とCPU指定](2026-12-20-t57-stage4-compiler-options.md)：`-fhardened` の競合、配布ELFのCPU指定、PGOの保留理由を記録。
- [task 57のスタック探査](2026-12-19-t57-stage4-stack-clash.md)：QEMUでの検証を経て、製品ヘルパー2本に4 KiB探査を採用。
- [task 57の基準DNS再試験](2026-12-19-t57-stage4-dns-baseline.md)：基準のBで初回のSERVFAILを再現。原因は未特定。
- [task 57の自動変数ゼロ初期化](2026-12-19-t57-stage4-auto-var-init.md)：SD書き込みを判定できず採用せず。出荷C++の既存設定を確認。
- [task 57のカーネル割付時ゼロ化](2026-12-19-t57-stage4-kernel-alloc.md)：QEMUのA/B回復、RT、SD書き込みを計測。採用は保留。
- [task 57のDNS・時刻サービスの実行時権限](2026-12-20-t57-stage4-daemons.md)：QEMUで権限を採取。DNSの失敗箇所とsysctlの実効値は未確認。
- [task 57のページテーブル検査](2026-12-20-t57-stage4-page-table.md)：QEMUの回復、SD書き込み、独立起動のRTを計測。採用は保留。
- [task 57のカーネル解放時ゼロ化](2026-12-20-t57-stage4-free-zero.md)：QEMUで回復、SD書き込み、解放時間、独立起動のRTを計測。採用は保留。
- [task 57のDNS失敗段階とsysctl](2026-12-20-t57-stage4-dns-sysctl.md)：QEMU A/Bで失敗段階を特定し、sysctlの実効値を記録。
- [task 57のsysctl強化候補](2026-12-20-t57-stage4-sysctl-candidate.md)：実効値、回復、DNS・時刻同期をQEMU A/Bで確認。
- [task 57の製品機能削減](2026-12-18-t57-stage3-reduction.md)：基準と削減候補の構成・生成物を比較する。
- [task 57の削減候補の動作確認](2026-12-18-t57-stage3-verification.md)：QEMUの起動・更新・書き込みとホスト試験の記録。
- [2026-11の実験記録](2026-11-index.md)
