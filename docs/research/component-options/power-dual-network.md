# 有線・Wi-Fi併用と無線の省電力

[省電力調査](power-management.md)へ戻る。

## 現在の停止policyと変更候補

`dhcpcd.conf`には既に有線100、Wi-Fi 600がある。
しかし`package/msd-network/monitor.c:main`は有線ready時にsupplicantを起動せず、
有線readyへの遷移でも停止する。`wifi.c:sync_policy`も有線readyを待機条件にする。
したがって、実装候補はmonitorとmanagerの両方に及ぶ。firewallのgateを外す案ではない。

有線とWi-Fiを同時接続しても、metricは同じrouting table内の経路選択の一条件に過ぎない。
最長prefix、IPv6 RAのpreferenceやsource address選択、linkはupでもgatewayが不通の状態、
既存connectionのsourceは別に検証する。
低metricの有線がblackholeでも自動的にWi-Fiへ移る、とは約束しない。

## wpa_supplicant

固定2.12.2の`config.c`にあるglobal/network parserを
[全表](power-network-options.csv)へ列挙した。build条件で無効になるものも除外しない。
`disable_*`も名前だけで一括設定しない。
生成`.config`ではSAE・nl80211・control socket・OpenSSL・BGSCAN_SIMPLEが有効。
AUTOSCAN_EXPONENTIAL/PERIODICは未選択。BGSCAN_SIMPLEがbuild済みでも、
runtimeで`bgscan`を指定しない限り設定済みとは扱わない。

既定は`config.c:wpa_config_alloc_empty`、`wpa_config_set_network_defaults`と
`config.h`、`config_ssid.h`、sampleの`wpa_supplicant.conf`を区別して読んだ。
sampleにある値を、実装の既定と無条件に同一視しない。

| option | 既定 | 製品の現在値 | 効果 | 副作用・write | 検証 | 推奨と理由 |
|---|---|---|---|---|---|---|
| global/network `bgscan`、`CONFIG_BGSCAN_SIMPLE`、`CONFIG_BGSCAN_LEARN` | 設定なし | runtimeなし、SIMPLE=y、LEARN未選択 | 一次: RSSI/間隔を指定するbackground scan。推測: 頻度削減で節電候補 | AP探索・roaming遅延。learnのDB保存は永続pathを禁止 | 制御はQEMU、RF/電力は実機 | まず未指定を対照。固定APかroamingありかを決めてから |
| `bg_scan_period` | -1（driverの既定） | 未指定 | driverのscan間隔に関わるが、firmware対応に依存 | 無効化でroaming/再接続が遅れるおそれ | 実機 | 一律0へ変更しない |
| `autoscan`、`CONFIG_AUTOSCAN_EXPONENTIAL`、`CONFIG_AUTOSCAN_PERIODIC` | 設定なし | runtimeなし、両build option未選択 | 一次: 未接続時scanの間隔制御 | 再接続の遅れと消費電力の交換。設定だけ足しても未buildなら使えない | QEMU/実機 | 未接続時の最大遅延を決めた後にbuildを含めて比較 |
| `scan_cur_freq` | 0 | 未指定なので既定 | 一次: 現在周波数へscanを制限する設定 | 他channelのAPを見失う可能性 | 実機 | 移動・AP channel変更を考えず1にしない |
| `passive_scan` | 0 | 未指定 | 一次: 接続scanをpassiveにする | scanが長くなる。hidden SSIDとの相性、電力の方向は未確認 | 実機 | security/省電力の万能設定として有効化しない |
| `scan_ssid`、`scan_freq`、`freq_list` | scan_ssid=0、周波数listなし | scan_ssid=1をcontrolで指定。周波数listは未指定 | 一次: probe/scan範囲を制御 | directed probeのprivacy、channel制限、AP発見失敗 | QEMU/実機 | scan_ssidの既存挙動を保持。固定channel制限は利用者判断後 |
| `sched_scan_interval`、`sched_scan_start_delay`、`sched_scan_plans` | 0、0、未設定 | 未指定 | 一次: scheduled scanをdriverへoffloadする設定 | driver capability、plan上限に依存。scan遅延 | 構文はQEMU、offload/電力は実機 | brcmfmac capabilityと読戻しを採取してから |
| `disable_scan_offload` | 0 | 未指定 | 一次: scan offloadを禁止するswitch | 1はCPU wake-upを増やす可能性。効果未測定 | 実機 | offloadを残す |
| global `mac_addr`、network `mac_addr`、`preassoc_mac_addr`、`rand_addr_lifetime` | global=0、network=-1でglobal継承、preassoc=0、lifetime=60秒 | 未指定 | 一次: 接続/未接続MACのrandom化。省電力よりprivacyの設定 | DHCP identity、APのMAC制限、再認証へ影響 | QEMU/実機 | privacy判断を省電力の名目で変更しない |
| `wowlan_triggers`、`wowlan_disconnect_on_deinit` | triggersなし、disconnect=0 | 未指定 | 一次: suspend中のwake条件 | platform suspend、firmware、trigger対応が必要。誤wake/復帰不能 | 実機 | system suspendの設計前には足さない。通常接続中のPSと区別 |
| `key_mgmt_offload` | 1 | 未指定 | 一次: key managementのdriver offload | firmware対応・SAE/PMFとの組合せ依存 | 実機 | 既定維持。capabilityとsecurityを確認 |
| `bss_max_count`、`bss_expiration_age`、`bss_expiration_scan_count` | 1000、180秒、2回 | 未指定 | 一次: BSS cache制限。推測: RAMと再scanの交換 | cacheを減らすと再探索が増える可能性 | QEMU/実機 | RAM/scanを測らず削減しない |
| `disable_ht`、`disable_ht40`、`disable_vht`、`disable_he`等 | 全式は[全表](power-network-options.csv)参照 | 製品から追加指定なし、build条件あり | 推測: 高速方式を切ると消費瞬時電力と送信時間が反対方向に変わる | throughput/airtime/security互換性、capability差 | 実機 | PHY機能を一括で切らない |
| その他の`disable_*`、AP/P2P/mesh/EAP/WPS等 | 全parser fieldとbuild条件を[全表](power-network-options.csv)へ記録 | 製品で未buildの機能を含む | 省電力の直接効果は未確認。無効化は機能ごとに異なる | roaming/BTM/暗号方式を壊し得る | 構成はhost、実効は実機 | 現在のstation専用の採否を維持。未選択機能を追加しない |
| `pmf`、`update_config`、control socket | 固定sourceの初期値とは別に製品が明示 | pmf=2、update_config=0、RAMのcontrol socket | securityとwrite禁止のための設定 | PMF非対応APには接続できない。秘密の永続出力を許さない | QEMU/実機 | 必ず維持 |

一次資料は[2.12.2 source](https://w1.fi/releases/wpa_supplicant-2.12.2.tar.gz)内の
上記config filesと`bgscan_simple.c`、`bgscan_learn.c`、`autoscan_*.c`。
build optionのrecipe外指定は`package/msd-network/msd-network.mk`が
`WPA_SUPPLICANT_CONFIG_ENABLE/DISABLE`を調整する既存方式で可能。
`vendor/`の編集や独自の無線認証parser追加は不要。

## dhcpcd

10.5.2の`src/if-options.c:cf_options`と`dhcpcd.conf.5.in`の全設定を照合する。
表にはCLI/control操作も含めるが、daemonへの操作を設定fileの項目と混同しない。
IPv6のkernel SLAACとdhcpcdによるRA処理を二重に有効化しない。

| option | 既定 | 製品の現在値 | 効果 | 副作用・write | 検証 | 推奨と理由 |
|---|---|---|---|---|---|---|
| `metric` | 1000+ifindex、無線はさらに2000、IPv4LLは1000000、roamingは2000000加算 | eth*/en*/usb*=100、wlan*=600 | 一次: 小さいmetricを優先 | family、prefix、RA preferenceを含めた選択は別。到達性監視ではない | QEMU | 承認済み100/600を維持 |
| `interface`、`allowinterfaces`、`denyinterfaces`、`profile`、`ssid` | 指定条件でsectionを適用 | allow=eth* en* usb* wlan*、interface別metric | 一次: interfaceごとに設定を分ける | 新規USB NIC名、sectionの適用範囲に注意 | QEMU | 各familyと新規hotplugに適用されることを確認 |
| `ipv6rs`、`noipv6rs` | RA solicitation有効 | 明示上書きなし | 一次: RAによるv6構成 | RA lifetime/失効とkernel処理を確認。無駄なsolicitも電力へ影響 | QEMU/実機 | IPv6を省電力のため切らず既定維持 |
| `slaac private temporary` | hwaddr/private/token等を選べる。例示設定と実装既定は区別 | private temporaryを明示 | 一次: RFC 7217のstable addressとtemporary address | prefix/ifごとのidentity、secretのRAM配置と再起動変化 | QEMU | 現行privacyとRAM-only要件を維持 |
| `noipv4ll` | IPv4LLは有効 | noipv4llを明示 | 一次: DHCP失敗時のlink-localを使わない | DHCP不通時はaddressがなくなる | QEMU | 維持。fallback addressを勝手に復活させない |
| `arp`、`noarp`、`arping`、`noalias` | ARP probeを行う。arpingのprofile用addressは未指定 | ARP禁止・arping指定なし | 一次: 重複address検出やprofile選択 | noarpで重複検出を弱めない。ARP通信はわずかでも電力測定対象 | QEMU/実機 | 既定維持。省電力のためDADを切らない |
| `persistent` | 終了時にinterfaceをdeconfigure | 指定なし | 一次: 指定すると終了時に構成を残す | fail-closedの停止時にaddress/routeが残る恐れ | QEMU | 有効化しない。guardのcleanupと合わせて確認 |
| `option`、`nooption`、`require`、`script` | man/配布sampleに依存 | allowlist・DNS拒否・固定RAM resolver hookを明示 | securityとwrite 0を優先 | 片方の切断通知で他方のDNS情報を消さないこと | QEMU | [DHCP optionの採否](dhcp-limits.md)を維持 |
| lease/secret/DBの保存先 | configure次第 | dbdir/rundir/statedir=/run/msd-network以下 | 永続writeを防ぐ | 再起動後のlease/identityの変化 | QEMU/実機 | /dataに移さない |

一次資料:
[man](https://github.com/NetworkConfiguration/dhcpcd/blob/v10.5.2/src/dhcpcd.conf.5.in)、
[parser](https://github.com/NetworkConfiguration/dhcpcd/blob/v10.5.2/src/if-options.c)。
全configure/Buildroot optionは既存[build表](network-build-options.csv)も照合する。
外部からの固定引数は`msd-network.mk`の既存recipe変数で指定する。

## kernel・sysctl

| option | 既定 | 製品の現在値 | 効果 | 副作用・write | 検証 | 推奨と理由 |
|---|---|---|---|---|---|---|
| `CFG80211_DEFAULT_PS`、`NL80211_CMD_SET_POWER_SAVE` | cfg80211でPSの初期方針を決める | DEFAULT_PS=y。GET_POWER_SAVEの稼働値は未採取 | 一次: brcmfmacのset_power_mgmtでPM_FAST/PM_OFFへ変換。interfaceがまだupでなければ希望値を保持 | firmware/AP依存、latency、multicast/DTIMとの相性 | hwsim制御はQEMU、実効は実機 | 既定を対照にon/offを比較。yだけで実際に節電中と断定しない |
| mac80211とbrcmfmac | Kconfig/driver次第 | 両方m。brcmfmacはFullMAC | 一次: brcmfmacをmac80211の省電力制御と同一視しない | hwsimとbrcmfmacで経路が異なる | 実機 | hwsim結果の適用範囲を限定 |
| brcmfmac `roamoff`、`feature_disable`、`txglomsz`、`fcmode`、`p2pon`、`iapp`、`debug`、`alternative_fw_path`、`ignore_probe_fail` | common.c: roamoff=0、feature_disable=0、txglomsz=32、fcmode/p2pon/iapp/debug=0、path空。ignore_probe_failはDEBUG限定で0 | module引数の追加指定なし、実行時未採取 | roaming、offload、aggregation等。省電力の方向は個別測定が必要 | roaming禁止、機能喪失、debugでRAM log増加、firmware差替え。probe失敗を隠す設定は不可 | 実機 | 既定維持。feature_disableのbitを根拠なく立てない |
| PM QoS、`/dev/cpu_dma_latency`、device resume latency | 要求がなければQoSの既定制約 | userspaceからの明示要求なし。deviceの稼働要求は未採取 | 一次: latency要求が深いidle/runtime suspendを制限し得る | low-latency要求は電力増加と交換。権限とfd寿命に依存 | APIはQEMU、residencyは実機 | powertop等の測定時も既存の要求を記録。常駐fdを追加しない |
| `net.ipv4.conf.{all,default,if}.rp_filter` | kernelで0、distributionの上書きは別 | 製品の明示上書きなし。実行値未採取 | 一次: 1=strict、2=loose。all/ifの最大値が有効 | strictは非対称経路の正当な受信も捨て得る。0/2でもfirewallは維持 | QEMU | まず両方向を測る。必要時に2を候補とし、無条件に無効化しない |
| `arp_ignore`、`arp_announce`、`arp_filter` | 0 | 明示上書きなし、実行値未採取 | 一次: 複数NICのARP応答/source選択を制御 | 同一subnetでARP flux、gratuitous ARP、source policyとの関係 | QEMU | ignore=1、announce=2を比較候補とするが一律適用しない。arp_filterはsource routingと併せて判断 |
| `accept_ra`、`accept_ra_defrtr`、`autoconf`、`forwarding` | kernel: accept_ra=1、defrtr=1、autoconf=1、forwarding=0 | kernel初期値とdhcpcdの実行時調整を別に採取する必要 | RAの受理とaddress/default route生成 | forwardingで受理条件が変わる。kernel/dhcpcd二重生成に注意 | QEMU | routing table、sysctl、dhcpcd logを同時採取。forwardingは有効化しない |
| `use_tempaddr` | kernel=0 | S45で起動時にall/default/既存ifへ2を設定。新規ifの継承は要確認 | 一次: temporary address優先。dhcpcdのprivate temporaryもある | source address選択とaddress更新のwake-up | QEMU | 既存privacyを保持。後付けNICと両familyを検証 |
| `addr_gen_mode`、RFC 6724のsource選択、address label | kernel: EUI64（0）。dhcpcd SLAACは別 | sysctl明示上書きなし。dhcpcdはprivate temporary | 一次: destination/scope/label/prefix等でsource選択。metricだけでは決まらない | 既存connectionのsourceは経路metric変更だけで移動しない | QEMU | `ip -6 route get ... from ...`と実trafficで確認 |

一次資料:
[brcmfmac common.c](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/drivers/net/wireless/broadcom/brcm80211/brcmfmac/common.c)、
[cfg80211.c](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c)、
[nl80211](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/include/uapi/linux/nl80211.h)、
[PM QoS](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/Documentation/power/pm_qos_interface.rst)、
[IP sysctl](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/Documentation/networking/ip-sysctl.rst)、
[RFC 6724](https://www.rfc-editor.org/rfc/rfc6724)。

## NVRAMとnolpo

固定firmware sourceは
`LibreELEC/brcmfmac_sdio-firmware-rpi`の`6596d332eaadd63e2413e3937715a084f61c39e2`。
43430と43436sの全`.txt` keyを[表](power-nvram-options.csv)に記録した。
NVRAMはboard固有の校正値も含むので、keyの存在だけで一般的な省電力switchと判断しない。

| option/file | 既定・現在 | 効果と根拠 | 副作用・write | 検証 | 推奨 |
|---|---|---|---|---|---|
| `brcmfmac43430-sdio.txt`、43436sのboard別file | 表に固定値とtarget収録の有無。実機が選んだfileは未採取 | 一次: board情報・RF校正・coexistence等を含む。内部firmwareの既定値は非公開部分がある | RF規制/送信出力/接続安定性に影響し得る | 実機 | 値を変更しない |
| `brcmfmac43436s-sdio.nolpo.txt`、`boardflags3` | 通常txt=0x08000000、nolpo=0x04000000。固定2fileの差分はこの行のみ | 一次: file差分。nolpoの名前だけから電力差・bitの意味は断定しない | clock構成の違うboardへの流用は危険 | 実機 | CM0向けの既存symlinkを維持し、firmware読込みlogとboard clockを採取 |
| `brcmfmac434{30,36s}-sdio.raspberrypi,0-compute-module.txt` | targetでは両方ともnolpo.txtへのsymlink | 一次: 生成targetのlink。chip revisionによる選択は未確認 | 片方の名称だけを見て未使用と判断しない | 実機 | 実際のrequest_firmware名を確認 |
| PM、LPO、`cldo_pwm`、`deadman_to`、`btc_*`等 | 全fileのkeyと値は表。comment化したcldo_pwmは有効値ではない | 省電力効果・安全な変更範囲の一次仕様は未確認 | 電圧、watchdog、BT共存、RFの安定性を損ねる恐れ | 実機でも仕様確認が先 | 文書化されないkeyを節電目的で操作しない |

一次資料:
[固定NVRAM directory](https://github.com/LibreELEC/brcmfmac_sdio-firmware-rpi/tree/6596d332eaadd63e2413e3937715a084f61c39e2/firmware/brcm)。
PM QoS、nl80211のPS、NVRAM校正、WoWLANは別の設定面である。
