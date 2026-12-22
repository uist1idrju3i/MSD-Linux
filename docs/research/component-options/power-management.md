# 製品全体の省電力と有線・Wi-Fi併用の調査

[索引](README.md)へ戻る。

## 対象と制約

2026-12-15の調査。基点はmainの`5b45b02`。
製品の動作・package・build設定は変えていない。QEMUも実行していない。
有線100、Wi-Fi 600で両方を接続することは利用者の決定であり、まだ実装していない。

固定版はBuildroot 2026.11 `fdd5941`、Raspberry Pi kernel
`a40f735325391b1705161b07f36ed45e1bf04521`（生成版6.18.64-v8）、
wpa_supplicant 2.12.2（初回調査時は2.12）、dhcpcd 10.5.2。
生成済みの`output-kernel-hardening-product`を読み、設定とDTBのhashを
[採取記録](power-option-sources.json)へ保存した。これは実機の稼働値の採取ではない。
生成値がない項目を「無効」「0」と決め付けず、未指定・未採取と分ける。

- [ネットワークの重点項目](power-dual-network.md)
- [全optionの表と機械照合の範囲](power-inventory.md)
- 既存の[代替品比較](../alternatives/README.md)と[network部品の採否](network-stage1.md)

表の「一次」はsourceや上流文書の記述、「推測」は未測定の予想を示す。
省電力の定量値は一切測定していない。QEMUではpolicy・経路・異常処理を調べ、
電池寿命、SD/FTL、無線firmware、温度、LCDは実機で確かめる。

## 推奨の順序

1. **wpa_supplicant更新を省電力変更と分ける。** 初回調査で先行評価を推奨し、その後の別件の依頼で
   2.12.2へ更新した。[全変更・修正ごとの到達性と採否](../dependencies/wpa-supplicant-2.12.2.md)を参照する。
   SAE等の有効な機能と未buildのEAP/meshを分け、省電力のための新機能は追加しない。
2. 併用方式はまず試験用の写しで検証する。metricは設定済みだが、停止policyが残るため、
   metricだけを変えても併用にはならない。
3. governor、無線PS、backlight、周期的なwake-upを個別に比較する。
   複数の値を同時に変えた電力差を、特定の設定の効果とは扱わない。
4. firewallのfail-closed、PMF/SAE、署名済みregdb、手動停止の抑止、
   保存しない操作のwrite 0を維持する。
5. 自動tuning daemon、永続cache、定期的な設定保存は導入しない。
   測定logと設定の写しはRAMへ置く。

## kernelの候補

既定は上流Kconfigの条件に依存するため、全式は[全kernel表](power-kernel-options.csv)を参照する。同表の生成値は省電力調査時のもので、初期リリースのBluetoothの採否は下表と[Task 79](../../experiments/2026-12-22-t79-no-bluetooth.md)に従う。
以下の「現在」は生成`.config`とcmdlineの静的な値である。

| option | 既定 | 製品の現在値 | 効果 | 副作用・write | 検証 | 推奨と理由 |
|---|---|---|---|---|---|---|
| `CPU_FREQ_DEFAULT_GOV_ONDEMAND`、`CPU_FREQ_GOV_SCHEDUTIL` | Kconfigのchoice/依存次第 | ondemandが既定、schedutilもy | 一次: ondemandは負荷の周期採取、schedutilはschedulerの利用率を使用 | scheduler/RT負荷、応答遅延、温度で逆転し得る。永続write不要 | 選択はQEMU、周波数と電力は実機 | ondemandを対照にschedutilを比較。速い方・省電力な方と未測定で断定しない |
| `CPU_IDLE`、`CPU_IDLE_GOV_MENU`、DT `cpu-idle-states` | driverとDT次第 | CPU_IDLE=y、MENU=y。生成CM0 DTBを逆変換した内容にはidle-statesがない | 一次: cpuidle governorはdriverが公開するstateから選ぶ | Kconfigのyだけでは深いstateは増えない。WFI等のfallbackと深いidleは区別 | sysfs state/usage/residencyと電力は実機 | DTに架空のstateを追加しない。まずdriverとstate一覧を採取 |
| `NO_HZ_IDLE`、`NO_HZ_FULL` | arch/choice次第 | IDLE=y、FULL=n | 一次: idle CPUのperiodic tickを抑制 | timer/IRQは残る。FULLにはCPU分離など別の要件 | 構成はQEMU、効果は実機 | IDLE維持。FULLを単なる省電力switchとして使わない |
| `HZ_250`、`HZ` | arch/choice次第 | 250 | 推測: tick頻度削減は条件によってwake-upを減らす | NO_HZ時のidle効果とは別。応答性・RT要件に影響 | 実機 | まず250を維持。100との比較は遅延の受入れ条件を決めてから |
| `PREEMPT_RT` | choice/依存次第 | y | 推測: thread化IRQ等で電力特性が変わる。方向は未確認 | input/audioのlatencyとCPU時間を同時に測る必要。write不要 | 実機 | 今回は維持。RTを外す判断は製品の遅延要件と別件で行う |
| `WQ_POWER_EFFICIENT_DEFAULT`、`workqueue.power_efficient` | Kconfigで決まり、生成値ではn | n、cmdline指定なし | 一次: 対応するper-CPU workqueueをunbound化し、localityとの交換で電力を減らし得る | 全workqueueを統合する設定ではない。遅延・cache locality低下 | switchはQEMU、電力/latencyは実機 | 試験用cmdlineでon/off比較。製品の既定変更は測定後 |
| `PM`、`PM_OPP`、`PM_GENERIC_DOMAINS`、runtime PM | device/driver/DT次第 | 各y。各deviceの`power/control`は未採取 | 一次: 利用していないdeviceをdriver単位でsuspend可能 | IRQ/wakeup・復帰失敗。storageやUSB入力を一括でautoにしない | 実機 | deviceごとに`control`、`runtime_status`、復帰を調べる |
| `USB_AUTOSUSPEND_DELAY`、`usbcore.autosuspend` | 生成kernelのdelayは2秒 | CONFIG_USB_AUTOSUSPEND_DELAY=2、cmdline上書きなし。per-deviceの許可は未採取 | 一次: autosuspend可能なUSB deviceの待ち時間 | USB Ethernet/inputの切断・再enumeration、復帰遅延。data書込みの危険も別途確認 | 切断処理はQEMU、autosuspendは実機 | blanketなpowertop auto-tuneは禁止。USB NICと入力を個別に検証 |
| `ENERGY_MODEL` | 依存/default式次第 | n | 一次: scheduler/thermal等へenergy modelを提供 | yだけでモデルや省電力が得られるとは限らない | 実機 | OPP/driverの提供するモデルを確認するまでnを維持 |
| `CONFIG_PM*`全体 | [全表](power-kernel-options.csv)の条件式 | 同表の生成値 | suspend/runtime PM/debug等を混同しない | debugとtraceはwake-up・RAM消費にも影響 | 構成はhost、実効は実機 | 全symbolを抽出。PMを一括削除・一括有効化しない |
| `CONFIG_BT*`、BluetoothのDTノード | Kconfigとfirmware/DT次第 | 旧構成はBT=m、HCIUART=m、BCM=y。BlueZなし | 推測: デバイスの無効化で電力を減らせる可能性 | Linuxで無効でも物理的な電源断とは限らない | 実機 | [Task 79](../../experiments/2026-12-22-t79-no-bluetooth.md)で子ノード・モジュール・HCDを除外。UARTを変更するoverlayは使わない |
| `DRM_VC4`、HDMI | KconfigとDT次第 | VC4=m。稼働中module/connector状態は未採取 | 推測: 未使用display pipeline停止で削減可能 | LCD/console経路を壊す恐れ。firmwareとKMSの制御を区別 | 実機 | CM0 LCD経路を確認してからHDMIだけを止める |
| camera、`VIDEO_IMX219` | KconfigとDT次第 | IMX219=m、config.txtでimx219 overlayを明示 | 推測: 未使用sensor・clock・railの停止候補 | Liteと標準モデルの差、将来のcamera機能を失う | 実機 | 機種別の明示無効化案を比較。module削除だけで電源断としない |
| thermal | driver/DT次第 | THERMAL=y、STEP_WISE=y | 一次: 温度を制御しthrottle/保護を行う | 解除は故障・過熱の危険。温度変化が比較を乱す | 実機 | 保護を維持し、周囲温度とthrottleを電力と同時記録 |

一次資料:
[cpufreq](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/Documentation/admin-guide/pm/cpufreq.rst)、
[cpuidle](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/Documentation/admin-guide/pm/cpuidle.rst)、
[runtime PM](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/Documentation/power/runtime_pm.rst)、
[kernel parameter](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/Documentation/admin-guide/kernel-parameters.txt)。

## firmware・画面・入力

`board/cardputerzero/config.txt`と`cmdline_rootfs_a.txt`を読んだ。
firmwareでの適用後の値は実機未採取。未指定のclock/voltageを0MHz/0Vとは扱わない。
既定の機種差は[Raspberry Pi公式config.txt文書](https://www.raspberrypi.com/documentation/computers/config_txt.html)を参照する。

| option | 既定 | 製品の現在値 | 効果 | 副作用・write | 検証 | 推奨と理由 |
|---|---|---|---|---|---|---|
| `arm_boost` | 対応機種とfirmware次第 | 1を指定。CM0への実効は未採取 | 推測: 最大周波数・電圧に作用する機種では削減候補 | UI/audioの処理時間、電力と処理時間の積が変わる | 実機 | 対応範囲と実効clockを確認してから比較 |
| `arm_freq_min` | 機種依存 | 未指定 | 推測: idle時CPU clockの比較候補 | 最低動作周波数、遅延、安定性 | 実機 | 既定維持。値を推測して下げない |
| `core_freq_min` | 機種依存 | 未指定 | 推測: core clockを下げられる場合に効果 | UART、bus、audio/displayとの依存を確認 | 実機 | `enable_uart=1`との関係も確認してから |
| `over_voltage_min` | 機種依存 | 未指定 | 推測: 電圧削減候補 | 不安定動作・SD破損のおそれ。永続write 0でも安全とは限らない | 実機 | undervoltは推奨しない |
| `dtoverlay=disable-bt` | 指定なし | 指定なし | 上のBT行と同じ | BT利用不可、無線共存の比較が必要 | 実機 | BT不要の判断後に別の実機試験 |
| ACT LED | board/DTのtrigger次第 | config.txtで上書きなし、実効trigger未採取 | 推測: LED消灯分 | 操作・故障の表示を失う | 実機 | 消灯の可否を利用者に確認 |
| HDMI、`hdmi_blanking`等 | firmware/driver次第 | 明示停止なし | 推測: 未使用pipeline停止候補 | firmwareの設定とDRMのDPMSは同じではない | 実機 | LCD・consoleの出力が維持できる方法に限定 |
| camera、`camera_auto_detect`、`dtoverlay=imx219` | firmware/board次第 | 自動検出0、imx219は明示有効 | 推測: 自動検出0だけでは明示sensorを止められない | camera機能の喪失、rail共有 | 実機 | 標準/Liteの機種別要件を決める |
| audio、`dtparam=i2s=on` | board/DT次第 | I2S=on、独自overlay使用。`audio=off`指定なし | 推測: 未使用codec/amp停止候補 | I2Sとfirmware audioを混同すると効果がない | 実機 | 再生停止時のrail・clockを先に確認 |
| PWM backlight | 独自overlayの定義 | 周期50000ns、brightness tableの既定index=75、force-enable-on-init | 推測: 輝度低下は大きな候補。削減量は未測定 | 視認性、flicker、復帰、入力中の消灯 | 実機 | 自動減光・消灯は時間と復帰操作を利用者に確認 |
| `consoleblank=` | 固定kernel文書で0 | cmdline未指定なので0。実機表示は未確認 | 一次: consoleのblank timer。0は無効 | custom backlightの電源断を保証しない | timerはQEMU、LCD/backlightは実機 | console blankとbacklight制御を別に検証 |

backlightの根拠は
[固定overlay](https://github.com/m5stack/m5stack-linux-dtoverlays/blob/a3fd3e83c0247e16e194e7e40f7fc1f5be933dd4/modules/CardputerZero/cardputerzero-v5-overlay.dts)
の`backlight_pwm`。index75を75nitや電力75%とは読み替えない。

## userspaceのwake-up

頻度はsourceのtimeoutであって、CPU wake-upの実測数ではない。
起動時・異常時の待機と、通常運用の周期を分ける。

| 項目 | 既定・現在値の根拠 | 効果・副作用 | 検証 | 推奨 |
|---|---|---|---|---|
| watchdog | `S01msd-watchdog`: `-T 15 -t 5` | 一次: 5秒間隔でkeepalive。延長は障害検知を遅らせる | timeout/再起動はQEMU、電力は実機 | 安全条件を決めず延長・停止しない |
| firewall monitor | `package/msd-network/monitor.c:main`の通常loopで`pidfd`と`ppoll` | 子の終了を通知で受け取り、旧50 ms周期のtimeoutをなくす。firewall検査の期限は変更しない | [Task 70のQEMU比較](../../experiments/2026-12-22-t70-firewall-monitor-pidfd.md)。CPUの復帰と電力は実機で未測定 | 検査子の終了待ちは通常待機と区別 |
| Wi-Fi manager | `wifi.c:server`で`WIFI_SECOND`単位のpolicy検査とpoll | 最大1秒待ち。制御応答・retry上限と連動 | QEMU/実機 | netlink/controlのeventとdeadlineへ統合する案を別件で検討 |
| launch guard、終了待ち | `guard.h`等の50ms poll、各stop処理 | 実行中の役割によって周期・一時処理が異なる。全pollを常時wake-upとは数えない | host/実機のtrace | 親子のlifelineとfail-closedを維持して測定 |
| NTPsec 1.2.6 | `include/ntp.h`: minpoll=6、maxpoll=10。`msd-time.conf`はNTS/iburst、poll指定なし | 一次: 通常のpoll範囲は64〜1024秒。iburst、再接続、NTS key交換は別 | 通信はQEMU、精度/電力は実機 | 時刻精度を決めてからpollを比較。NTSを切らない |
| msd-time待機 | `launch.c`でnetwork待機中だけ`sleep(5)`、時刻通知はtimerfd | 未接続時の5秒待機と接続後の定常周期を混同しない | host/QEMU | network通知への置換候補。secure timeのgate維持 |
| Unbound、msd-dns | `launch.c`でtime-known待機中のみ`sleep(1)`。稼働後はpollと期限処理。RFC 5011等もある | cache/prefetch/anchor更新を止めるとDNSSEC/遅延に影響 | QEMU/実機 | [既存option表](unbound.md)と照合。DNSSEC/DoTを省電力のため無効にしない |

## 追加package

全Buildroot公開symbolは[network全表](power-network-options.csv)へ含めた。
下表の最初の3件は開発用イメージだけに採用した。残り2件は追加しない。
Debianの実際の版、依存、容量および確認範囲は
[Task 71](../../experiments/2026-12-22-t71-dev-image-power-tools.md)に記録した。
製品のRAM使用量・起動時間は測定していない。

| package | 固定版・存在・現在 | 推奨先 | 理由・副作用 |
|---|---|---|---|
| powertop | Buildrootに2.15、製品選択なし。GPL-2.0 | 開発専用imageだけ | ncurses/libnl/C++等を増やす。ARMのenergy計測・calibration対応は未確認。`--auto-tune`は使わず、保存先はRAM。推定W値を実測扱いしない |
| cpupower | linux-toolsにあり、固定kernelのtools/power/cpupower（独立版番号なし）。製品選択なし。GPL-2.0系 | 開発専用imageだけ | kernelと版を合わせる。Buildrootはdynamic libraryとpciutilsを要求。周波数/idleの確認用で、常駐不要 |
| iw | Buildrootに6.17、製品選択なし。ISC | まず開発専用image。製品には当面入れない | nl80211のGET/SET_POWER_SAVEとscan capabilityの検証用。製品に任意のroot操作入口を増やす必要はない。必要なら既存managerへ限定操作を別設計で追加 |
| wireless-regdb | Buildrootに2026.09.03、製品選択なし。ISC | 署名済みDBの製品収録を候補として検証 | 常駐しない。合法なchannel/power制約のため。kernelの署名検証を維持。既存firmwareのCLMとkernelのregdbは別。実際のregulatory.db読込みは未採取 |
| bluez5_utils | Buildrootに5.87、製品選択なし。GPL-2.0+/LGPL-2.1+ | 入れない | BT不要ならdaemon・D-Bus・攻撃面を増やさない。ただしBlueZを入れないだけではcontroller停止とはならない |

## 利用者の判断が必要な項目

- BT、camera、HDMI、audioのうち、製品の機能として残すもの。標準/Liteで分けるか。
- backlightの既定輝度、無操作時の減光/消灯時間、復帰操作。ACT LED消灯の可否。
- RTとHz変更を検討する場合の入力/audio遅延の上限。
- roamingを維持するか、固定APだけに限定できるか。PSで許容する遅延・瞬断の範囲。
- 接続中のセッションを切り替え時も維持する必要があるか。metricだけでは保証できない。

初回調査で挙げたwpa_supplicant更新の先行評価は、別件として依頼され実施した。
以下のQEMU案は初回調査時点では未実施だったが、その後に試験専用の写しで検証した。
製品実装と製品buildの受入れは[併用方式の製品記録](../../experiments/2026-12-15-dual-network-product.md)に分ける。

## 併用方式のQEMU事前検証案

以下は初回調査時点の検証案である。製品sourceを直す前に、試験専用の写しで行う計画とした。

1. 既存のpatch適用検査を通したimageを対照にする。
   有線readyの期待は既存`expect_wired_ready()`だけを新方式へ差し替える。
2. 有線とhwsimのWPA2/SAEを同時に接続する。v4/v6 addressとdefault route、
   metric 100/600、RA preference、prefixの違いを採取する。
3. `ip route get`だけでなく、実際の送受信のinterfaceとsource addressを確認する。
   同一subnet/異なるsubnet、IPv4だけ/v6だけの障害、RA失効を分ける。
4. carrier断、USB authorized切替、address喪失、DHCP失効、Wi-Fi再認証、
   有線復帰を分けて経路を比較する。物理linkがupのままgatewayが不通の条件も含める。
   metricには到達性監視の機能がないため、期待する扱いを先に決める。
5. 既存TCP connectionと新規connectionを分ける。source addressが変わる既存通信の
   継続は保証しない。source policy routingが必要かを結果で判断する。
6. DNSの複数lease/RA更新と、DNSSEC/DoT/NTSの再接続を確認する。
   resolver hookが片方の切断で正常なもう片方の状態を消さないことも確認する。
7. firewall/monitorの故障、同一bootのdisconnect/forget、保存復元、generation競合、
   3試行/300秒の上限を再検証する。経路変更でgateを迂回しない。
8. boot、idle、両方接続、切断・復帰、確認拒否で永続block write 0を測る。
   save/forget --savedはprogress区間と終了後を分ける。logはRAMへ置く。
9. `iw`でPS制御の要求と読戻し、unsupported/error時の扱いを確認する。
   hwsimの成功をbrcmfmacのPM_FAST、WoWLAN、電池寿命の証拠にはしない。

実機では電圧・電流・周囲温度・RSSI・APのDTIM・traffic・輝度を固定し、
対照と候補を交互に測る。IRQ/wakeup数、latency、disconnect、thermal throttleと
SDのguest counterも記録する。FTL内部の書込みは別の未確認事項である。

QEMU事前検証の結果は[実験記録](../../experiments/2026-12-15-dual-network-qemu.md)に置いた。
候補は新規TCPの切替を確認したが、gateway不通では有線経路を維持した。
Wi-Fi単独のDNSと、基準から未同期だったNTSは受入れ未達である。
[追加切り分け](../../experiments/2026-12-15-dual-network-services.md)では、
Wi-Fi側のIPv4 DoT到達とresolver hookの維持を確認した。
DNSのcold restartとfamily選択、NTSの認証済み受信とpeer再選択を分けて評価する。
local NTSの四つのserverは同じhost時計を使うため、独立した時刻源の受入れではない。
事前検証では製品への併用実装、PS/roaming、Bluetooth、画面の設定を変更しなかった。
その後の製品実装でも、PS/roaming、Bluetooth、画面の設定は維持する。
