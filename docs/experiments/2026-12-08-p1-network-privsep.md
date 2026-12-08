# P1 stage 1: RAM専用networkと特権分離

## 計画と基準

基準はmain `2e3c4ab`。Buildroot 2026.11の既存R04 warm treeを使う。
製品profileを維持し、試験用PKIでimageを作る。本番署名の配布imageではない。
資格情報の永続化、接続UI、実機Wi-Fi、brokerは対象外。

| 条件 | 採否の基準 |
|---|---|
| host | firewall拒否でdaemon開始0件。空・正常・不正DNSと出力故障を検査。filterなしではnetfilter socketを作れ、filterありではEPERM。route/generic socketは使える |
| build | 全option表と固定sourceのtoken集合が一致しmissing/extra=0。最終supplicant設定はSAE・nl80211・OpenSSLを含み、不要機能は含まない。dhcpcdはprivsep/seccomp |
| QEMU | A/B各fresh・restartで実daemonの資格情報・capability・NNP・seccompを確認。仮想USB EthernetのDHCPv4とRA/SLAACを確認 |
| 書込み | health後に同期して開始・取得・30秒待機の前後を比較。rootfs A/Bとdata partitionのwrite件数・sector増分0。通常bootの既存認証・RAUC writeとは分ける |
| 負の対照 | test-onlyの不正nft imageをA/B各fresh・restartで起動。daemon 0、login/ready到達 |

性能測定ではないため、正常/故障とA/B・fresh/restartの各条件を1回ずつ検査する。
同一imageのfresh/restartは再現確認、firewall故障は計測器の負の対照とする。
実行前に上表を固定した。結果・失敗した試行・再実行条件は以下へ追記する。

## 手順

```sh
docker/msd-dev make -C vendor/buildroot BR2_EXTERNAL=/work O=/work/output/r04-build msd_cardputerzero_defconfig
docker/msd-dev make -C output/r04-build -j8
tests/msd-network/run.sh
python3 tests/msd-network/options.py --build output/r04-build
docker/msd-dev python3 tests/msd-network/qemu.py --build output/r04-build --out output/p1-network-work/qemu-a --slot A
```

Bには`--slot B`、故障条件には`--broken`と新しい出力先を指定する。
runnerは既存の認証付きserial試験を使い、通常imageへtest入口を追加しない。

## 結果

**総合受入は未完了。commit・pushは行っていない。**
host、option照合、製品warm buildは成功した。
正常Bのfresh/restartでは資格情報・RA/SLAAC・書込み増分0を確認したが、
正常Aの最終試行は認証付きcaptureのPrivacyErrorで停止した。
DHCPv4は製品経路、別client、launcherを使わない対照のいずれでも取得できていない。

| 検査 | 結果 |
|---|---|
| host | 11件成功。native filter、実nftの負の対照、native dhcpcdのprivsep/seccomp開始を確認 |
| option | 301行、missing=0、extra=0、最終supplicant設定のpolicy一致 |
| build | `build-05.log`は終了0。最終source・target・imageのbinary一致をmetadataで照合 |
| 正常B | fresh 647秒、restart 279秒。資格情報・NNP・seccomp・RA/SLAAC・書込み増分0を確認。DHCPv4は未取得 |
| 正常A | 先行試行は計測器のassertで停止。最終475秒はPrivacyErrorでtranscriptを保存拒否。最終資格情報・write件数は未確認 |
| firewall不正A | 仮想USB Ethernetあり。fresh 493秒、restart 92秒で拒否、daemon 0 |
| firewall不正B | USBありの試行はdata mount中のRCU stallで1000秒timeout。USBなしの別fixtureではfresh 408秒、restart 53秒で拒否、daemon 0 |

製品はBuildroot 2026.11、kernel `6.18.64-v8`、Bootlin GCC 15.3.0、
wpa_supplicant 2.12、dhcpcd 10.5.2。QEMUは11.1.3、
OCIのlibslirpは`4.8.0-1+deb13u1`である。
`product-metadata-checkpoint.json`に版・source・image hashを保存した。
base sdcard imageと、QEMU用に2の累乗へ拡張したfixtureのhashは別である。

正常Bでは次を`/proc`から取得した。fresh/restartで同じ制約を確認した。

| process | UID/GID | Groups | CapEff | CapAmb | NNP / Seccomp |
|---|---|---|---|---|---|
| wpa_supplicant | 202 / 202 | 空 | `3000` | `3000` | 1 / 2 |
| dhcpcd manager・network/control/BPF proxy | 203 / 203 | 203 | 0 | 0 | 1 / 2 |
| dhcpcd privileged proxy | 0 / 0 | 空 | `434c0` | 0 | 1 / 2 |

同期後、daemon開始・取得待ち・30秒待機の前後で、
rootfs A/Bとdata partitionのblock write件数・sector増分はいずれも0だった。
これは正常Bの観測であり、正常Aや実機へ外挿しない。
DUID/log/設定/socket/pidとresolver宛先はRAM上で確認し、
lease保存先は設定とlog上のpathを照合した。lease fileの生成は未確認である。
Wi-Fi interface・接続profileはなく、空のsupplicant設定にnetwork blockはない。

### QEMUの取得制限と未完了事項

- 計測器04はIPv4がなくても資格情報の採取へ進むようにしたが、IPv6を`scope global`に限定した誤りが残っていた。既定slirpの`fec0::/64`は`scope site`であり、RAとaddressが存在しても失敗した。PCAPとserialの両方で確認し、計測器05ではfixtureのprefixで照合した。
- `restrict=on`のslirpはDHCPのgateway/DNS optionを通知しないため、resolver fileが空でも不合格にはしない。最終resolver内容の正常・空・不正入力はhost試験で検査した。glibc stubだけを使う方針は変えていない。
- 正常Bでは製品dhcpcdのほか、S45停止後のroot udhcpcとlauncherなしのroot dhcpcdもDISCOVERを送ったが、addressを得なかった。udhcpcは終了1、dhcpcd対照にもleaseはない。したがってlauncherのcapability不足だけを原因にはできない。
- PCAPではDHCPDISCOVERだけを観測し、DHCPOFFERはない。先行A04の8要求はIPv4/UDP checksumとcookieを検査した。IPv6 RAは受信した。QEMUのUSB control警告と欠落offerの因果関係は未確認である。
- libslirpの固定版sourceではDHCP dispatchはrestricted判定より前にあり、`restrict=on`だけでDHCP全体を拒否するという説明は棄却した。server側処理かUSB受信経路かは判別できていない。DHCPv4の成功とは扱わない。
- 正常A05のPrivacyErrorは、共有captureがtranscriptを破棄したことだけを確認できる。分類の詳細はprocess metadataに残らず、秘密の漏えい・誤検知・同期不良のどれかは未確認。guardを無効にした再取得や破棄済みtranscriptの復元は行っていない。
- 不正B04のstallはS35/S45より前のdata mount中に起きた。network initが原因とする根拠はない。USBを外したB06の成功だけで、stall原因をUSBと確定もしない。条件を変えた対照として区別する。

計測器05のstatus 0は資格情報・RA・RAM/write試験の成功であり、
IPv4を含む当初の総合受入成功ではない。CSVではIPv4の観測値を別列にした。
正常Aの安全なcaptureとDHCPv4 fixtureの切分けを残し、ここで反復を止めた。
実機Wi-Fi、SAE/PMF交渉、LCD/keyboard、firmware tryboot、実SD電断は未確認である。

### 先行試行と計測器の修正

- 最初のhost実行はCのnoreturn指定不足とstub PATHでのsh解決に失敗した。修正後の9件、gateのhelper欠損・errorを加えた11件は成功。最初の標準出力全体は未保存であり、再実行logと区別する。
- 最初のbuildは終了0だが、最終supplicant設定にDPP等が残った。Buildrootはdisable後にenable一覧の欠損tokenを追記するため、一覧から除く修正を行った。受入imageとはせず、初回.configとlogを保存した。
- 外部packageのrebuildではBuildrootのfile-listのbefore snapshot欠損を警告した。環境のPATH/toolchainは正しく、単独packageのdirclean後に通常buildし、警告が消えたことを照合した。vendorの変更はない。
- 正常A/Bの初回はlogin/ready後、DHCPv4取得のassertで失敗した。global supplicant socketと空設定は確認したが、この時点ではdaemonの最終状態と原因を確認できていない。その後、標準FDを固定RAM logへ替えて再測定した。
- `diagnose-a-02`は初回diskを別processから再利用した計測器の誤り。認証fixtureはPIN/passwordをRAMにだけ生成するため、別processの新しい値では解錠できない。PIN再入力待ちでTERM中断した。製品障害・DHCPの再現とは数えず、disk・logを保存した。
- host user namespaceはuid_mapでEPERM。開発OCIにはnft CLIがないため、hostのloader/library/CLIをread-onlyでmountした隔離Docker network namespaceを使った。NET_ADMINだけの対照でtable追加成功、同じfilterの後は実nftのsocket初期化がEPERM、追加tableなし。
- native dhcpcdは同じ6 capability・NNP・filterでprivsepを開始し、proxyとseccompを確認した。20秒後のtimeout TERMまで動作した。ただしnetworkなしの条件であり、address取得の権限不足を否定する試験ではない。最初のfixture account作成はcap不足で失敗し、setup中だけ通常Docker権限にしてlauncher内でbounding setを絞った。

数値と失敗phaseは[CSV](2026-12-08-p1-network-privsep.csv)に残す。
生log・各試行runner・PCAP・metadataは`output/p1-network-work/`に保持した。
この保存先は作業中のcheckpointであり、公開用の証拠archiveはまだ作っていない。
先行03の実行中に元runnerを編集したため、そのrunner hashは実行source全体の
証明には使わない。保存した写しと失敗logを残し、受入の証拠には数えない。
計測器04を実行中に編集せず、05とB06は別の写しで実行した。
