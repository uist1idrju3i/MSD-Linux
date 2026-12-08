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

**正常A/Bのfresh/restart受入は計測器08で成功した。**
途中実装は`d3163a5`でcommit・通常pushしてから調査を再開した。
DHCPv4未取得の原因はQEMU計測器のIPv4無効化であり、製品rulesetは変更していない。
旧A05のPrivacyErrorは再現しておらず、破棄済みtranscriptの詳細分類は復元できない。
USBありの不正B09もfresh/restartで拒否に成功した。旧stallの原因は未解明のまま分けて記録する。

| 検査 | 結果 |
|---|---|
| host | 18件成功。native filter、capture分類、archiveの正常・空・秘密鍵拒否を含む。先行試験で実nftの負の対照とnative dhcpcdのprivsep/seccomp開始を確認 |
| option | 301行、missing=0、extra=0、最終supplicant設定のpolicy一致 |
| build | `build-05.log`は終了0。最終source・target・imageのbinary一致をmetadataで照合 |
| 正常A08 | fresh 560秒、restart 135秒。DHCPv4 `10.0.2.15/24`、RA/SLAAC、資格情報・NNP・seccomp・書込み増分0 |
| 正常B08 | fresh 556秒、restart 138秒。同じ全項目を確認。launcherなしのDHCP対照は不要で未実行 |
| firewall不正A | 仮想USB Ethernetあり。fresh 493秒、restart 92秒で拒否、daemon 0 |
| firewall不正B09 | USBありで再試行しfresh 536秒、restart 105秒で拒否、daemon 0。RCU stallは再現せず。旧B04の1000秒timeoutとUSBなしB06の成功も保持 |

製品はBuildroot 2026.11、kernel `6.18.64-v8`、Bootlin GCC 15.3.0、
wpa_supplicant 2.12、dhcpcd 10.5.2。QEMUは11.1.3、
OCIのlibslirpは`4.8.0-1+deb13u1`である。
`product-metadata-checkpoint.json`に版・source・image hashを保存した。
base sdcard imageと、QEMU用に2の累乗へ拡張したfixtureのhashは別である。

正常A08/B08の4 phaseで次を`/proc`から取得した。

| process | UID/GID | Groups | CapEff | CapAmb | NNP / Seccomp |
|---|---|---|---|---|---|
| wpa_supplicant | 202 / 202 | 空 | `3000` | `3000` | 1 / 2 |
| dhcpcd manager・network/control/BPF proxy | 203 / 203 | 203 | 0 | 0 | 1 / 2 |
| dhcpcd privileged proxy | 0 / 0 | 空 | `434c0` | 0 | 1 / 2 |

同期後、daemon開始・取得待ち・30秒待機の前後で、
rootfs A/Bとdata partitionのblock write件数・sector増分はいずれも0だった。
これは正常A08/B08の観測であり、実機へ外挿しない。
DUID/log/設定/socket/pidとresolver宛先はRAM上で確認し、
lease保存先は設定とlog上のpathを照合した。
08の全phaseでRAM DB内の`usb0.lease`生成も確認した。
Wi-Fi interface・接続profileはなく、空のsupplicant設定にnetwork blockはない。

### 先行計測器の制限

- 計測器04はIPv4がなくても資格情報の採取へ進むようにしたが、IPv6を`scope global`に限定した誤りが残っていた。既定slirpの`fec0::/64`は`scope site`であり、RAとaddressが存在しても失敗した。PCAPとserialの両方で確認し、計測器05ではfixtureのprefixで照合した。
- `restrict=on`のslirpはDHCPのgateway/DNS optionを通知しないため、resolver fileが空でも不合格にはしない。最終resolver内容の正常・空・不正入力はhost試験で検査した。glibc stubだけを使う方針は変えていない。
- 正常Bでは製品dhcpcdのほか、S45停止後のroot udhcpcとlauncherなしのroot dhcpcdもDISCOVERを送ったが、addressを得なかった。udhcpcは終了1、dhcpcd対照にもleaseはない。したがってlauncherのcapability不足だけを原因にはできない。
- PCAPではDHCPDISCOVERだけを観測し、DHCPOFFERはない。先行A04の8要求はIPv4/UDP checksumとcookieを検査した。IPv6 RAは受信した。QEMUのUSB control警告と欠落offerの因果関係は未確認である。
- libslirpの固定版sourceではDHCP dispatchはrestricted判定より前にあり、`restrict=on`だけでDHCP全体を拒否するという説明は棄却した。server側処理かUSB受信経路かは判別できていない。DHCPv4の成功とは扱わない。
- 正常A05のPrivacyErrorは、共有captureがtranscriptを破棄したことだけを確認できる。分類の詳細はprocess metadataに残らず、秘密の漏えい・誤検知・同期不良のどれかは未確認。guardを無効にした再取得や破棄済みtranscriptの復元は行っていない。
- 不正B04のstallはS35/S45より前のdata mount中に起きた。network initが原因とする根拠はない。USBを外したB06の成功だけで、stall原因をUSBと確定もしない。条件を変えた対照として区別する。

上の未取得・原因未確定という記述は、計測器05までの観測である。
DHCPv4の原因と正常系の最終結果は次節へ更新した。
計測器05のstatus 0は資格情報・RA・RAM/write試験の成功であり、
IPv4を含む当初の総合受入成功ではない。CSVではIPv4の観測値を別列にした。
その時点では正常Aの安全なcaptureとDHCPv4 fixtureの切分けを残して停止した。
実機Wi-Fi、SAE/PMF交渉、LCD/keyboard、firmware tryboot、実SD電断は未確認である。

### DHCPv4の原因と反証

旧runnerは`-netdev user,id=fixture,restrict=on,ipv6=on`を指定していた。
[QEMU 11.1.3のnet_init_slirp](https://github.com/qemu/qemu/blob/v11.1.3/net/slirp.c#L1287-L1294)は、
IPv6だけを明示するとIPv4を無効にする。`ipv4=0`は同じsourceの
`cfg.in_enabled`へ渡される。libslirpの`ip_input()`はこの値が偽ならIPv4を破棄する。
このためDISCOVERはnetdevのfilter-dumpへ出るが、DHCP serverまで届かずOFFERがない。
`restrict=on`、capability不足、製品のinput policyを主因とする説明は次の対照で反証した。

計測器07は製品imageを変えず、認証済みrootの試験commandだけで、
RAM上のrulesetへcounterを追加した。DHCP accept、input末尾のpolicy-drop直前、
preroutingを計測し、次に製品tableを削除し、最後にrp_filterを0へ設定した。
通常製品にcounter・table削除・sysctl変更は含めない。

| 条件 | policyあり | 製品table削除 | rp_filter=0 |
|---|---|---|---|
| A07・IPv4無効 | root udhcpc終了1。DHCP accept 0、policy-drop 0、prerouting 0 | 終了1、prerouting 0 | 終了1、prerouting 0 |
| B07・IPv4/IPv6有効 | 終了0。DHCP accept 2 packet / 1152 byte、policy-drop 0 | 終了0、prerouting累計4 packet | 終了0、累計6 packet |

rp_filterはall/default/usb0とも変更前から0だった。
host側filter-dumpは`queue=all`で両方向を採る。
A07はDISCOVER 12件だけ、B07は初期daemonの交換も含めDISCOVER/OFFER/REQUEST/ACKを各4件観測した。
OFFER/ACKは実測では`10.0.2.2:67 → 255.255.255.255:68`だった。
想定していた`10.0.2.15`宛てunicastではない。
製品ruleは宛先IPを限定せずIPv4 UDP 67→68を許可するため、どちらの宛先にも一致する。
先行するestablished/relatedではなく、DHCP専用acceptのcounterが2件増えた。
unicast OFFERの実パケット試験を行ったという意味ではない。

修正は計測器で`ipv4=on,ipv6=on`を両方明示することだけである。
07のIPv4無効条件は、旧暗黙無効化と同じslirp設定を明示的に再現した。
08では製品dhcpcdのIPv4取得を必須assertへ戻した。
固定版source・旧argv・host PCAP・firewall削除による反証・修正後4 phaseの成功から、
今回のDHCPv4欠落は計測器の設定が原因と判断する。

### capture guardの分類

共有guardはPIN/passwordの完全一致、recovery keyの表記違い、
recovery notice/displayの不整合、capture量を検査する。
capabilityの16桁maskやseccompの数値を一般的なhex/base64として拒否するpatternはない。
PINは24桁、passwordは48桁のランダムhexであり、通常の16桁maskだけでは一致しない。
これだけで旧A05を誤検知と断定はできない。

旧A05の保存物は「transcript withheld」とerror名だけであり、
どのrule・行が原因だったかを静的に一意には決められない。
破棄済み本文を復元せず、guardのpatternも無効化・緩和していない。
試験専用wrapperは同じguardを呼び、例外時だけ固定rule名・channel・行番号・行の分類・処理名を
`privacy.json`へ残す。秘密の値や本文は保存しない。
host試験でPIN漏えいと許可済み表示後のrecovery再露出を拒否し、
分類fileに値が入らずtranscriptも拒否されることを確認した。
正常A08 fresh/restart・正常B08 fresh/restartでは例外も分類file生成もなく、安全なcaptureで成功した。

### USBあり不正Bの再試行

依頼どおりB09を1組だけ再試行した。fresh/restartともlogin/readyに達し、daemon 0で拒否した。
旧B04のdata mount中RCU stallは再現しなかったが、原因解明・修正済みとは扱わない。
旧B04のlogとprocess metadataを残し、network起動gateとは別の未解明事象とする。
USBを外したB06だけを根拠にUSB modelの不具合とすることも避ける。
故障fixtureの再packでは、既存sortlistのimage内にないentryに対する
`Cannot stat sortlist entry`警告が出た。
Buildroot hostの固定toolを使用できており、PATH未設定ではない。
試験用再packのsort順指定に限る警告で、製品imageは再生成・変更していない。

### 先行試行と計測器の修正

- 最初のhost実行はCのnoreturn指定不足とstub PATHでのsh解決に失敗した。修正後の9件、gateのhelper欠損・errorを加えた11件は成功。最初の標準出力全体は未保存であり、再実行logと区別する。
- 最初のbuildは終了0だが、最終supplicant設定にDPP等が残った。Buildrootはdisable後にenable一覧の欠損tokenを追記するため、一覧から除く修正を行った。受入imageとはせず、初回.configとlogを保存した。
- 外部packageのrebuildではBuildrootのfile-listのbefore snapshot欠損を警告した。環境のPATH/toolchainは正しく、単独packageのdirclean後に通常buildし、警告が消えたことを照合した。vendorの変更はない。
- 正常A/Bの初回はlogin/ready後、DHCPv4取得のassertで失敗した。global supplicant socketと空設定は確認したが、この時点ではdaemonの最終状態と原因を確認できていない。その後、標準FDを固定RAM logへ替えて再測定した。
- `diagnose-a-02`は初回diskを別processから再利用した計測器の誤り。認証fixtureはPIN/passwordをRAMにだけ生成するため、別processの新しい値では解錠できない。PIN再入力待ちでTERM中断した。製品障害・DHCPの再現とは数えず、disk・logを保存した。
- host user namespaceはuid_mapでEPERM。開発OCIにはnft CLIがないため、hostのloader/library/CLIをread-onlyでmountした隔離Docker network namespaceを使った。NET_ADMINだけの対照でtable追加成功、同じfilterの後は実nftのsocket初期化がEPERM、追加tableなし。
- native dhcpcdは同じ6 capability・NNP・filterでprivsepを開始し、proxyとseccompを確認した。20秒後のtimeout TERMまで動作した。ただしnetworkなしの条件であり、address取得の権限不足を否定する試験ではない。最初のfixture account作成はcap不足で失敗し、setup中だけ通常Docker権限にしてlauncher内でbounding setを絞った。

数値と失敗phaseは[CSV](2026-12-08-p1-network-privsep.csv)に残す。
生log・PCAP・metadata・入力sourceは
[証拠archive](2026-12-08-p1-network-privsep-evidence.tar.gz)へ保存する。
生成時点のfile一覧と各SHA-256はarchive内の`manifest.json`へ収録し、全memberを再読して照合する。
暗号化disk・socket・PKIの鍵fileは選択対象にしない。
元の`output/p1-network-work/`も削除しない。
先行03の実行中に元runnerを編集したため、そのrunner hashは実行source全体の
証明には使わない。保存した写しと失敗logを残し、受入の証拠には数えない。
計測器04を実行中に編集せず、05とB06は別の写しで実行した。
07/08/09も実行終了までrunnerと参照helperを編集していない。
07のrunnerは保存した変更差分から再構成し、result.jsonのhashとの一致を確認した。
08のrunnerは実行後に保存し、A/B 4 phaseとB09の記録hashに一致する。

## 再実行と証拠の生成

上のQEMU commandにはBuildroot host toolのPATHを加える。
通常系は`--slot A`と`--slot B`で各1回ずつ、毎回新しい`--out`を使う。
debug対照は`--debug-network --fresh-only`、IPv4無効対照だけ`--ipv4-debug-off`も加える。
実験の条件を変えるこれらの引数はtest runnerだけにあり、製品initへは渡さない。

```sh
docker/msd-dev env PATH=/work/output/r04-build/host/bin:/work/output/r04-build/host/sbin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin QEMU_SYSTEM_AARCH64=/usr/local/bin/qemu-system-aarch64 python3 tests/msd-network/qemu.py --build output/r04-build --out output/p1-network-work/qemu-a-new --slot A
python3 tests/msd-network/archive.py --work output/p1-network-work --output docs/experiments/2026-12-08-p1-network-privsep-evidence.tar.gz
```

archive生成は既存出力があれば停止する。先行CSVは旧14行を保存した入力と
07/08/09のresult.json・logから`raw/aggregate-results.py`で22行へ集計した。
正常08の別client対照は未実行であり、CSVの空欄を失敗0へ置き換えない。
最終archiveのSHA-256は同じdirectoryのchecksum fileへ記録する。
archive生成後の最終文書check logは作業directoryへ別に保存する。

## PR 360のレビュー修正

基準は`292ce2f`。修正前にHEADと追跡fileの差分なしを確認した。
dhcpcd 10.5.2の`src/script.c`・`src/ipv6nd.c`・`hooks/20-resolv.conf`を照合し、
実際のhook変数名・reason・RAの時刻とlifetimeをhost fixtureへ渡した。
採否は各指摘のhost失敗の再現、修正後のhost全件成功、正常A freshの起動と既存検査の成功で決める。
各再現は機能の成否を確認する1回であり、性能の比較には使わない。

| 指摘 | 修正前の再現 | 修正commit |
|---|---|---|
| DNS option未要求 | configにDNS optionなし。先行08のDISCOVERのPRLは`[1,3,28]`でoption 6なし | `8707c10` |
| RA RDNSS無視 | `nd1_rdnss3_servers`と`nd2_rdnss1_servers`が未反映。失効済みのoptionもfixtureへ含めた | `bb8944b` |
| 取得元の相互消去 | v4 BOUND後のDNSなしROUTERADVERTでv4 DNSが消えた | `b4cefa2` |
| INFORM6無視 | `new_dhcp6_name_servers`が既存v4 DNSへ追加されなかった | `04b6a65` |
| scoped link-local拒否 | `fe80::53%eth0`とinterface `eth0`の組合せが終了1 | `c79fa72` |
| log上限で終了 | 同じlimit処理を関数へ移したfixtureでexec後に64 KiBを超えてwriteするとSIGXFSZ、終了値-25 | `9e7ac40` |
| DNS重複 | RAとDHCPv6の同じDNSで3枠を消費し、3番目の予備serverが欠落 | `3c063a4` |

DNS要求は`domain_name_servers`と`dhcp6_name_servers`だけにした。search domainは要求しない。
RAは`nd*_acquired`・`nd*_now`・`nd*_rdnss*_lifetime`で失効を判定する。
v4 lease・DHCPv6・RAはRAM上の別recordへ保存し、RAのDNS欠損やDHCPv6失効でv4を消さない。
未処理のreasonは変更なしとし、link切断・interface消失・daemon停止では全取得元を消す。
scopeはlink-localかつhookのinterfaceと同一の場合に限り受け入れる。
glibcの`resolv/res_init.c`が扱う`nameserver fe80::53%eth0`形式へ出力する。
異なるinterface・global addressのscope・不正addressは、公開済みのresolverを変更せず拒否した。

logはSIGXFSZを無視し、上限でのwriteをEFBIGにする最小修正を選んだ。
hostではexec後に上限へ達した場合と、満杯のfileで再起動した場合の両方でprocessが終了0、
fileが65536 byteのままであることを確認した。満杯以後のlogは保存できない。
dhcpcdとsupplicantのsourceにSIGXFSZの再設定は見つからなかった。

修正後のhostは24件成功した。製品は既存出力を使ったwarm rebuildで、
`msd-network-rebuild`の後に全体buildを行い、source・target・image内binaryの一致を再照合した。
先行08のA/B測定は修正前imageの記録として残し、DNS取得元の共存を検証した証拠にはしない。
修正後のQEMUは同じ11.1.3・同じdual-stack計測器を使い、正常A freshだけを別の10として再実行した。
10は622秒・終了0。DHCPv4・RA/SLAAC・資格情報・NNP/seccomp・永続write増分0を確認した。
修正後のDISCOVERはPRLが`[1,3,6,28]`となり、DNSを要求してsearch domainは要求していない。
`restrict=on`のためDNS応答の受信試験とは扱わない。取得元の共存とscopeはhost fixtureで確認した。
実processの`SigIgn`でもSIGXFSZの無視を確認した。Bとrestartは今回再測定していない。
CSVへ10を1行追記し、先行22行を保持した23行とした。

追加の生log・PCAP・metadataは[レビュー修正の証拠](2026-12-08-p1-network-privsep-review-evidence.tar.gz)へ保存する。
旧archiveは置換せず、追加分を含むarchiveを別名で作成する。各memberのSHA-256はmanifestに収録する。

追加指摘は`b447bb0`で2件のhost失敗を再現した。
mergeで正規化済みaddressとscopeが一致する行を除き、修正後は26件成功した。
scopeが異なるlink-local DNSは別serverとして残す。
[重複排除の証拠](2026-12-08-p1-network-privsep-dedup-evidence.tar.gz)に失敗・成功logとsourceを保存した。
この追加修正後の製品build/QEMUは未実施であり、10の測定と区別する。
