# R47: IPv6上流が不通のときのUnbound

状態: 設定4項目の組合せを採用し、下記fixtureの製品受入れを完了した。
実機、Internet全体、高遅延・lossの大きいnetworkは未確認。
基準はorigin/mainの`e6f8008b6ec4fd35c44dc964d7055be11824098c`。

失敗とcold比較の[生CSV](2026-12-16-r47-unbound-ipv6-timeout-preflight.csv)、
[hash・終了状態・step記録](2026-12-16-r47-unbound-ipv6-timeout-preflight.json)を保全する。

## 先に固定する計画

Unbound 1.26.2と既存dual product fixtureを使う。
Wi-FiにはIPv6 prefixがあるが、公開IPv6には到達できない条件を維持する。
DNSSEC、DoT、CAとhostname照合、IPv6 listenerを無効にしない。
設定比較では、同じCloudflare profileと製品binaryを使い、RAMの設定だけを変える。
各条件のcold restart後と有線切断後に、未cacheの署名付き名を5回照会する。
成功はrcode=0・AD=1、10秒以内を目標とし、45秒のclient timeoutもそのまま記録する。
最小・中央値・最大と失敗数を示し、失敗を中央値へ混ぜない。
IPv6が到達可能な対照では、実際のIPv6 DoT通信が残ることも確認する。
通常動作のguest block counter増分は0を条件とする。

比較する候補は、既定値、再試行の調整、UDPの応答破棄期限の調整、
到達可能なendpointだけを転送集合に入れる方式である。
最後の方式はまず集合を固定して上限側の効果を測り、controllerの実装済みとは扱わない。
IPv4限定集合でもdo-ip6を維持し、製品全体のIPv6無効化と区別する。
失敗した試行を保全し、実行中のscriptは変更しない。

## 準備で失敗した試行

`r47-dns-matrix-01`は508秒で終了1。query測定には到達しなかった。
試験用forward.confを、mode 0700のfixture専用directoryへ置いたため、
UID 205のUnboundが読めなかった。
logの`cannot open include file ... Permission denied`とfatal errorを確認した。
公開してよいforward設定だけをRAMの`/run`直下へ移した。
Wi-Fiの試験用資格情報を含むdirectoryの権限は変えない。
再実行では新しい出力先を使う。

`r47-dns-matrix-02`は計測器の問題を見つけたため途中で停止した。
SIGHUPでは`infra_adjust()`が既存infra cacheを保持するので、
最初だけ45秒で失敗し、その後の値はcold比較に使えなかった。
また、64KiBのlog上限で詳細logの後半が欠け、改行のない末尾が次のmarkerへ連結した。
rawを直さず、比較から除く。
以後はS48によるprocessの実再起動を各回で行う。
診断時だけrootのfixture helperでUnboundのlog上限を1MiBへ上げ、
DNSSEC chain・IPv6選択・応答破棄の行を元の順に採る。
製品binaryと製品の上限は変更せず、受入れでは通常の64KiBも再確認する。

`r47-dns-matrix-03`では、baselineの5回目でDNSSEC成功後のreply破棄を採れた。
一方、各再起動の2秒後に照会しており、controllerがまだavailable=0だった。
初期Quad9からCloudflareへの切替によるUnbound再起動も照会中に起きたため、
破棄無効の比較にも別原因のtimeoutが混ざった。途中停止し、採否の集計から除く。
04からは固定Cloudflare対照に合わせ、profile=cloudflare-853かつavailable=1を待つ。
照会の前後のPIDを採り、途中の再起動とUDP破棄を分ける。
これは起動開始からの全待ち時間ではなく、利用可能表示後のcold query時間である。

04はcoldの全25 queryを採れたが、Wi-Fi側baselineの5回目に
1 stepの400秒制限へ達した。制限時点では4回分だったが、
5回目も後続診断の待機中に記録された。stepはerrorなので参考値として保全する。
05は同じ測定scriptでWi-Fiだけを採り、stepを700秒、全体を7200秒とする。
既定値の失敗だけで終わらないよう、先にdiscard、retry、combined、endpointsを採る。
起動時のprovider選択を各回で待つ約30秒もstep時間に含むが、
query時間の列には含まない。coldの値と失敗数は完了した04の各stepから採り、
run全体が終了0だったとは表現しない。

## 比較の結果と採用

[比較CSV](2026-12-16-r47-unbound-ipv6-timeout-comparison.csv)と
[集計・hash](2026-12-16-r47-unbound-ipv6-timeout-comparison.json)。
coldは04の完了した各step、Wi-Fiは終了0の05を使う。各5回、単位ms。
成功時だけの最小・中央値・最大を示し、失敗を遅延の集計から除く。
05のrunnerの成功は、baseline等の意図したquery失敗まで成功だったという意味ではない。

| 候補 | cold 成功時min/median/max | 失敗 | USB切断後 成功時min/median/max | 失敗 |
|---|---|---|---|---|
| baseline | 2340 / 2340 / 2340 | 4/5 | 成功なし | 5/5 |
| retry | 1890 / 1890 / 1890 | 4/5 | 成功なし | 5/5 |
| discard | 2270 / 2470 / 2780 | 0/5 | 11320 / 14610 / 14760 | 0/5 |
| combined | 2040 / 2550 / 3010 | 0/5 | 6030 / 6370 / 6730 | 0/5 |
| endpoints | 1610 / 1790 / 2090 | 0/5 | 1720 / 1760 / 2140 | 2/5 |

設定だけのcombinedが、事前の10秒以内・全5回成功を両条件で満たした。
retryだけでは正常なUDP応答の破棄が残り、discardだけではWi-Fiで10秒を超えた。
IPv4 endpoint集合だけでも、DNSSEC検証の時間が1900msを超える場合の破棄が残る。
両familyを残したまま4設定を変え、controllerのprovider選択・復帰は変えない。
新しいfamily判定状態や、その変化によるUnbound再起動窓を増やさずに済む。

endpointsは候補(b)の集合を固定した対照であり、自動判定の実装ではない。
到達性の判定時間・誤判定・IPv6への自動復帰は測っていない。
この案だけでは破棄問題が残るため、製品controllerの追加実装は行わない。
`prefer-ip4`も両familyが正常な場合のIPv6利用を減らすので採らない。
全queryの絶対上限や、Internet全体での待ち時間はこの比較では保証しない。

全variantで測定中のpersistent block書込み増分は0 sectors。
READY/FINISHEDのPIDは各queryで同じで、controllerによる途中の再起動はなかった。
profileとstatusは`/run/msd-dns`、実験用の設定とlogもRAMに置いた。
通常product modeの受入れでは、forward設定とlog上限を置き換えない。

## 入力と再現

Unbound 1.26.2、QEMU 11.1.3、raspi3ap、512 MiB、icount off。
hostはLinux 7.0.0-48-generic x86_64。
固定OCI imageは`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
wpa_supplicant 2.12.2、更新commitは`27d6919a22d41d9be96d251caa0da569c764ad7e`。
kernelとQEMUのhashは[併用製品受入れ](2026-12-15-dual-network-product.md)と同じ。
入力image・helper・scriptのhashとstepの終了状態は上記JSONに残す。

05では`--dns-phase wifi --dns-variants discard retry combined endpoints baseline`を使った。
再実行時は新しい出力先を指定する。基準の4項目を除去して1.26.2の既定値へ戻すので、
製品がcombinedへ変わった後も、baselineをcombinedと取り違えない。

製品はoverlayの4行だけを変えてwarm buildした。
msd-networkとmsd-dnsのsource・binary、PS・roaming・Bluetooth・画面は変えない。
buildのsortlistには、無効なoptional module等の古いpathが残り、
`Cannot stat sortlist entry`が出た。固定Docker環境で実行したことと、
`board/cardputerzero/squashfs-sort.txt`にそのpathがあることを確認した。
環境の読込み漏れではなく配置順の指定の問題で、今回その表は変更しない。
buildは終了0。新しいrootfsのSHA-256は
`dae87f6971d5f6b9991a7035034e2fa35635e08a17b7fb9809a1887eb48fd7e8`。

製品DNSの初回CLIでは、対応しない`--seed`を渡して終了2だった。
queryは実行していない。既存DNS runnerは新しい試験用diskを作るため、
その引数を除き、新しい出力先で実行する。

## warm buildの残件と再生成

初回build後のIPv4 fixtureは887秒で終了0。
IPv6 fixtureは542秒で終了1、`DNS_FAILURE phase=unbound-start status=1`だった。
この失敗ではIPv6 DoTのquery数が0で、DNSの受入れとしては不合格である。
診断には次が残った。

```text
time change notification: Operation canceled
ls: /run/msd-dns/anchor: No such file or directory
```

`/run/msd-time/time-known`がなく、DNS launcherはrootのまま待機していた。
[DNS launcher](../../package/msd-dns/launch.c)はそのfileを確認するまで
anchor初期化とUnbound起動へ進まない。今回の4設定をUnboundが読む前の失敗である。
展開済み`msd-time-1/launch.c`を製品sourceと比べると、前者は
`timerfd_settime()`の全errorをfatalにする古い実装だった。
現行sourceにはECANCELEDを扱ってapproximate timeを記録する処理がある。
この差と上のlogから、古いwarm buildによる時刻gateの失敗と判断した。
全内製packageのC/headerを照合したところ、不一致はこの1 fileだけだった。
IPv4側の成功も、現行mainの時刻処理を試した証拠には採らない。

同じ古いimageで開始したdual product 01は途中で停止し、受入れから除いた。
`msd-time-dirclean`後にimageを再生成した。R47のために時刻sourceは変更しない。
再生成後のC/headerは31 file全てが作業treeと一致した。
第2 buildも終了0で、rootfsのSHA-256は
`e216d95ec505eafeea0710bfd21648c754cad6e73a36d8fbad47ad73fbed4562`。

比較04/05は時刻daemonを止め、試験用のapproximate timeをRAMに置くDNS単体条件なので、
この起動前の時刻gateは通らない。両条件の比較値は維持する。
最終製品受入れは新しい出力先で行い、時刻処理を含む現行mainのbinaryを使う。

再生成後のA fixtureは932秒で終了0。
B fixtureはIPv6 coldが630、660、690、630、630msで全て成功し、
NTS同期確認にも進んだが、その後のRSS読取りで終了1となった。
`awk: /proc/740/status: No such file or directory`を確認した。
追加したcold反復がUnboundを再起動したのに、RSS検査のPIDは最初のままだった。
検査直前に現行UnboundのPIDを読み直すよう試験器を直し、順序のhost回帰試験を加えた。
このB runはIPv6のquery測定として残すが、TLS否定対照と書込みを含む最終合格には数えない。
修正後の同じrunnerでA/Bを再実行する。

## 再生成後の製品受入れ

PID検査を直したBは837秒で終了0。IPv6 coldは660、640、630、640、630msで、
最小630・中央値640・最大660ms、5回ともrcode=0・AD=1だった。
既定設定の対照630・780・1060ms（最小・中央値・最大）に対し、
このfixtureでは遅延の悪化を観測しなかった。統計的な同等性や実Internetの保証ではない。
対照は再生成前のwarm rootfsで、時刻binaryが異なる。
同一binary条件の厳密な設定A/Bではなく、IPv6利用と正常応答の回帰確認に限る。
IPv6 DoTの実queryは79件。現行runは保存したeventのfamily=6、size>17、
TLSv1.3だけを数える。旧eventにtlsがない場合はunverifiedで分け、
stdoutの報告件数も別metricとして残す。初回集計で旧形式の欠落を検出して修正し、
欠けたTLS情報を推定で補っていない。
CA違い・hostname違い・TLS1.2の拒否、正しいfixture、DNSSEC bogusのSERVFAIL、
NTS同期後のRSS上限、SD counterの差分0を通過した。

`dual-product-02`のfullはWPA2で843秒、終了0。
同時接続、実IPv4/IPv6 TCP、有線down/up、USB切替、抑止と復元、
firewall/monitor故障を通った。これは機能受入れ1回で、性能の分布には使わない。
通常動作35 snapshotの書込み差分は全て0 sector。
明示保存は880 sector、seedからの初期boot counterは272 sectorで、
通常動作の差分0には混ぜない。今回のbootの書込元は個別に採取しておらず、
既知の版下限回復への帰属も未確認である。通常bootの書込み0を示すrunとは扱わない。
[fullのCSV](2026-12-16-r47-unbound-ipv6-timeout-product.csv)と
[終了状態・hash](2026-12-16-r47-unbound-ipv6-timeout-product.json)に失敗した旧buildのrunも残す。

ただし、fullの診断用DNSはboth/wifi/wiredが0/1/0で、Wi-FiのDNSは不合格である。
gateway遮断後のlauncher logで全profileが利用不可となり、Unboundの停止を記録した。
gateway復帰から約8秒後のWi-Fi照会でも`profile=unavailable`、`available=0`で、
DNSSEC queryの長い再試行ではなくlistener停止中の失敗だった。
fullの終了0をDNS合格と読み替えない。
gateway障害後のprovider再選択時間はR47のtimeout調整では変えない。

gateway障害を混ぜずに切断後のDNSを確かめる`--scenario dns-product`を追加した。
製品設定とprovider controllerを変えず、profileがavailableになるのを最大180秒待ち、
both、USB off後、USB on後に異なる署名付き名とbogusを各1回照会する。
10秒以内、rcode/AD、query中のPID維持、書込み差分0を満たさなければrun自体を失敗にする。
この追加受入れは機能確認であり、待機時間をquery時間に含めず、5回の比較測定とも区別する。

追加受入れ01は214秒で終了1。bothは810ms、AD=1で成功。
Wi-Fiの`www.kernel.org`は2640msでrcode=0・AD=0を返し、
bogusもSERVFAILを返したが、署名検証済みの応答を期待した検査には合わなかった。
同時点のGoogle DNS JSON APIでも`Status: 0`、`AD: false`、
CNAME先`dualstack.m.sni.global.fastly.net.`を確認した。
この名前をAD=1の正の対照に使った試験器の選定を訂正する。
製品のvalidatorは変えず、bothを`cloudflare.com`、Wi-Fiを`www.debian.org`、
有線復帰を`example.org`とし、全てAD=1を要求して追加受入れ02を実行する。
01は全結果と一緒に残し、Wi-FiのDNSSEC合格には数えない。

修正後のDNS Aは931秒、Bは837秒で終了0。両方でCA・hostname違い、
TLS1.2、正しいfixture、DNSSEC valid/bogus、NTS同期後の検査と書込み差分0を通過した。
fixtureは853以外のportを使うためpcapのdot853=0は正常で、
plaintext53は両方0、IPv6の実TLS1.3 queryは上記eventで確認した。

追加受入れ02のWPA2は233秒、SAEは238秒で終了0。各条件1回の機能受入れである。
以下はavailable確認後のquery時間で、cold profile選択の待ち時間は含まない。
WPA2のbothのadmin step全体は33.47秒、Wi-Fiは4.01秒だった。

| 認証 | both | USB off後 | USB on後 | 書込み差分 |
| --- | ---: | ---: | ---: | ---: |
| WPA2 | 1070ms | 1290ms | 230ms | 全3窓0 sector |
| SAE | 920ms | 2940ms | 1810ms | 全3窓0 sector |

全てrcode=0・AD=1、bogusはrcode=2・AD=0で、query中のPID変更はなかった。
[DNSの全CSV](2026-12-16-r47-unbound-ipv6-timeout-dns.csv)と
[全10 runの状態・hash](2026-12-16-r47-unbound-ipv6-timeout-dns.json)に、
正常IPv6の旧対照、stale build、古いPID検査、名前の選定を誤ったrunも含めた。
fullのSAE、専用anchor/failover QEMUは今回再実施していない。

新しい出力先での再現例:

```sh
docker/msd-dev python3 tests/msd-dns/qemu.py --build output-kernel-hardening-product --slot A --fixture --out output/r47-next/qemu-a
docker/msd-dev python3 tests/msd-dns/qemu.py --build output-kernel-hardening-product --slot B --fixture --ipv6-fixture --out output/r47-next/qemu-b
docker/msd-dev python3 tests/msd-network/dual_qemu.py --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim --seed output/wpa-2.12.2-hwsim/disk.img --mode product --auth wpa2 --scenario dns-product --out output/r47-network-next
docker/msd-dev python3 tests/msd-network/dual_qemu.py --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim --seed output/wpa-2.12.2-hwsim/disk.img --mode product --auth sae --scenario dns-product --out output/r47-network-sae-next
docker/msd-dev python3 tests/msd-dns/evidence.py --work output/r47-next --build output-kernel-hardening-product --archive output/r47-next.tar.gz
```

最終A/Bのlog・pcap・event・結果を18 file、内容hashを照合して別の集約先へコピーした。
`evidence.py`は現在のrunner、製品binaryのguest内hash、build sourceの一致を検査し、
35 fileのmanifestを再照合した。binary・image・compiler・QEMUの値は
[入力JSON](2026-12-16-r47-unbound-ipv6-timeout-inputs.json)に残す。
集約archiveは`output/r47-dns-evidence-final-03.tar.gz`、
SHA-256は`08412dbf6460a800fd8286ea2836ab7bc9e3ae3dcbdda722eaefa7658dbb43bc`。
大きいarchiveはcommitせず、元の全出力とともに保全する。上記の別出力先で再取得できる。
TLS情報が欠けた旧eventへの対応前のarchiveも残すが、最終証拠には使わない。

## host検査

DNSは30 test、R47の集計・guest関数は12 test、dualは24 testで全てOK。
Unboundのbuild optionは523行、runtime optionは408行で、
missing・extra・duplicate・invalidは全て0だった。
生CSVは4 file・2407行を全列読み、重複行と非有限値0、最終4 runの終了0を照合した。
CSVの記録区切りはLFとし、CRLFからの変換でfieldの値が変わらないことを照合した。
試験器にはLF出力と既存出力の上書き拒否の回帰試験も加えた。
CI、実機の表示、RF・brcmfmac・SD/FTLは今回の測定では確かめていない。
