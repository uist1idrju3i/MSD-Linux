# R51: 負荷時の初回firewall検査

## 計画と採否の基準

基準はmainのe59fff2。R48で6並行起動が6回とも失敗した条件を再利用する。
初回の検査だけを最大5秒、最大2回に延ばす。
稼働中の検査は2秒のままとし、最終失敗時は既存どおりnetworkを停止する。
続く最初のroot専用CHECK_STARTも最大5秒を2回待つ。
2回目以降のCHECK_STARTと他の稼働中検査は2秒を維持する。
clientは接続を5秒、replyを25秒待つ。起動検査2段の計20秒に5秒の余裕を取る。
clientの待機予算は計30秒。OSによるscheduleの遅れや子の回収時間は別である。
S45全体には既存の停止処理・restore等もあり、この30秒はS45全体の上限ではない。

hostでは3秒の初回成功、5秒の期限切れ後の再試行成功、2回の期限切れ、
即時失敗、稼働中の2秒期限を確認する。
QEMUは旧R48と同じ6並行を1組と、dualの逐次回帰1回を行う。
6並行すべてのS45成功、firewall破損後の停止、通常区間の書込み増分0を採否条件とする。
これは可用性と安全側の停止の試験であり、性能分布の推定には使わない。

S45は検査前に`Starting RAM-only wired and Wi-Fi network: 0%. Safe to power off.`を
consoleへ表示し、成功後だけ100%を表示する。boot中の案Cに従う。
追加の永続fileやlogは作らず、既存の`/run`とprocessだけを使う。
LCD・実SDのFTL・実機負荷は未確認とする。

## 結果

### 初回案の失敗と変更

初回案はdaemon初回検査だけ5秒を最大2回、clientのreply待機を15秒とした。
07～12の6並行では6回ともS45のcheckで失敗した。
13～18では同じ案にR48のRAM診断を付けた。13の証拠は次のとおり。

```text
R48_MONITOR pid=782 uptime_ms=333411 line=188 call=connect result=0 errno=0 elapsed_ms=0
R48_MONITOR pid=781 uptime_ms=336636 line=63 call=waitpid result=783 errno=0 elapsed_ms=0
R48_MONITOR pid=781 uptime_ms=336775 line=146 call=poll result=1 errno=2 elapsed_ms=0
R48_MONITOR pid=781 uptime_ms=338849 line=68 call=SIGKILL result=0 errno=2 elapsed_ms=0
R48_MONITOR pid=781 uptime_ms=338874 line=69 call=waitpid result=793 errno=9 elapsed_ms=0
R48_MONITOR pid=782 uptime_ms=338905 line=194 call=poll result=1 errno=0 elapsed_ms=5460
```

daemon初回検査は成功したが、request受付後の検査が約2秒でkillされた。
waitpid行のerrno欄は子のraw statusであり、9はSIGKILL終了を表す。
成功時のerrno欄は以前の値で、errno=2を失敗とは読まない。
`request_check()`は初回成功後もCHECK_STARTを受けるたびに検査する。
S45が初回の起動確認として送る要求もここを通るため、
最初のCHECK_STARTだけ起動時のbudgetへ含めた。
後続のCHECK_STARTと、接続・retry・nftables通知の検査は2秒を維持する。
reply待機は初回と最初の要求の計20秒を超える25秒に変更した。

構築時の失敗も保存した。build-01はuser namespace内で所有者を復元できず終了2。
fakeroot内で展開と再圧縮をまとめて行うbuild-02で解消した。
01～06は隔離buildにstagingの参照がなく、試験helperのcompileで失敗しguest未起動。
staging参照を追加して07以降を実行した。
build-03は最終案のmonitorだけを既存rootfsの写しへ差し替えた。
製品全体を再buildした結果とは区別する。

19～24は最終案でS45の100%を6回とも確認したが、後続のWi-Fi接続操作で
`Control unavailable`となり、run全体は6件とも非0だった。
19では接続操作の2秒後にofflineとなりcontrol接続も拒否された。
この後続失敗の内部原因は未採取で、稼働中の2秒検査が原因との確定はしない。
製品の稼働中の期限は延ばさない。
元のstartup-onlyはS45後にも認証操作を含んでいたため、
25以降はstartup-onlyに限りこの操作を省き、13秒待ってsnapshotを採る。
S45実行前のcounterも記録し、S45の成功と接続操作の失敗を分ける。
通常のNTS測定とdual試験の接続操作は省かない。

逐次dualの01は`--scenario timing`で294秒、全step成功だった。
USB切断・復帰とaddress削除・復帰はIPv4/IPv6のprobeを確認し、
ruleset flushとmonitor killはそれぞれ`DUAL_GATE ... status=closed`を確認した。
このrunのsetup・up・address-off・address-onは1344 sectorsのままで増分0だった。
fault後の最終counterはこの時点の試験器では採っていない。

### 最終案の起動検査

startup-onlyの認証操作を除いた25～30は6並行すべて終了0だった。
S45開始前から、成功後の13秒待機とsnapshotまでcounterの増分は全回0だった。

| run | 全体の秒数 | S45 | 開始前 / 待機後 sectors | 増分 |
| --- | ---: | --- | --- | ---: |
| 25 | 412 | 成功 | 1344 / 1344 | 0 |
| 26 | 411 | 成功 | 1472 / 1472 | 0 |
| 27 | 411 | 成功 | 1344 / 1344 | 0 |
| 28 | 412 | 成功 | 1344 / 1344 | 0 |
| 29 | 414 | 成功 | 1344 / 1344 | 0 |
| 30 | 409 | 成功 | 1344 / 1344 | 0 |

各runのboot counter自体は0ではない。旧seedと新rootfsの版下限回復がある条件を
R48から保ち、S45の前後差を評価した。
版下限回復の既知のwriteと、その後の通常操作のwriteを合算しない。
回復時機と同期の検証は[task 73](2026-12-16-t73-boot-write-272.md)と
[R50](2026-12-16-r50-floor-syncfs.md)に分ける。

| 条件 | S45成功 / 試行 | run全体 | 備考 |
| --- | --- | --- | --- |
| 変更前のR48製品binary | 0 / 6 | 6件失敗 | 初回2秒。過去の保存記録 |
| 初回案07～12 | 0 / 6 | 6件失敗 | daemon初回だけ5秒へ延長 |
| 初回案の診断13～18 | 0 / 6 | 6件失敗 | 初回成功後のroot要求が2秒で失敗 |
| 最終案19～24 | 6 / 6 | 6件失敗 | S45後の認証操作に失敗。原因未確定 |
| 最終案25～30 | 6 / 6 | 6件成功 | 起動gateだけを比較。書込み増分0 |

最終案はS45の負荷対照を満たした。
負荷下のWi-Fi認証全体が安定したとの結論にはしない。
後続の失敗は稼働中の期限を延ばす理由として採用せず、再調査時の証拠として保持する。

## 入力と再現

hostはLinux x86_64、開発containerのglibcは2.41、QEMUは11.1.3。
QEMU binaryのSHA-256は
`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。
host ccはDebian 14.2.0、cross GCCはBootlin 2026.08-1の15.3.0、
guest kernelは6.18.64-v8。Buildroot系列とkernelのbuild出力はR48から再利用した。
kernelのSHA-256は
`be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19`。
最終monitorは
`a7a848eafcf666dd2c625c98cee7e6e04fcab833517236d5d695f6c51ce94a19`、
最終rootfsは
`74f657b0e6d297460bb905c92bd7a6cd7265849cf92a8c8ae4e6e251450aad31`。
warmの既存toolchainでmonitorだけをcompileし、fakerootで展開・再圧縮した。
ccacheによる性能比較、rootfs全体のreconfigure、製品全体のbuildは行っていない。

```sh
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot \
  python3 tests/msd-network/r51_prepare.py \
  --build output-kernel-hardening-product --out output/r51-build-03

python3 tests/msd-network/dual_nts_qemu.py \
  --build output/r51-build-03 --fixture output/wpa-2.12.2-hwsim \
  --seed output/wpa-2.12.2-hwsim/disk.img \
  --ntpd output/nts-work/host-tools/sbin/ntpd --auth wpa2 \
  --subnet 172.30.145.0/24 --holdover-config baseline \
  --holdover-startup-only --out output/r51-parallel-25

docker/msd-dev python3 tests/msd-network/dual_qemu.py \
  --build output/r51-build-03 --fixture output/wpa-2.12.2-hwsim \
  --seed output/wpa-2.12.2-hwsim/disk.img --auth wpa2 --mode product \
  --scenario timing --out output/r51-dual-02
```

25～30は出力先末尾とsubnet第3 octetをともに1ずつ増やして同時に起動した。
重いQEMUの逐次dual回帰は6並行の終了後に行った。
条件を変えて再実行するときは既存出力先を使わない。
NTS serverは既存runnerとの互換性のため起動するが、同期試験は実行していない。
NTS設定・CA・認証やIPv6の製品設定は変更していない。

## 逐次回帰とhost試験

fault後の最終counterをdiagnosticsへ追加したdual-02も299秒、全step成功だった。
setupからruleset flush・再起動・monitor kill後まで1344 sectorsのままで増分0。
IPv4/IPv6の切替probeと、両faultでdaemon終了・通信拒否を確認した。
full scenarioの明示保存やNTS同期はこの逐次回帰の対象外である。

```text
docker/msd-dev python3 tests/msd-network/run.py
Ran 93 tests in 87.646s
OK

docker/msd-dev python3 tests/msd-network/dual_test.py
Ran 28 tests in 0.120s
OK

docker/msd-dev python3 tests/msd-network/r48_nts_test.py
Ran 14 tests in 0.313s
OK
R48_STARTUP_DATA rows=1 failures=0

DUAL_QEMU status=0 seconds=299
DUAL_GATE fault=flush status=closed
DUAL_GATE fault=kill status=closed
DUAL_FINAL_SECTORS=1344
```

hostでは即時失敗と2回の期限切れで子が起動しないこと、
最初のroot起動要求の失敗時は既存の子も停止することを確認した。
3秒の初回成功、5秒の期限切れ後の再試行成功、
最初のroot要求だけ3秒を許し次の要求は2秒で停止することも確認した。
通知の検査も従来の2秒で停止する。
startup-onlyのfixture試験は認証操作をsetupから除くことと、入力欠損・source driftを検査する。
初回のfixture試験はsetup以外のconnect操作も検索して失敗したため、
判定範囲をsetupに絞って再実行した。製品の変更は不要だった。

全32 runの生値とhashは同名の[CSV](2026-12-17-r51-monitor-initial-check.csv)と
[JSON](2026-12-17-r51-monitor-initial-check.json)へ保存した。
01～06はguest未起動のため値なしとして残し、成功数には含めない。
集計は`tests/msd-network/dual_report.py --out <CSV> <各runの出力先>`で再生成できる。
追加の構築失敗とhost logも証拠archiveへ保持する。

証拠は`output/r51-monitor-initial-check-evidence-01.tar.gz`の566 file。
SHA-256は`15b2cd2499b67351a3c2bff6ce0a9f9b4d7c42b1c833f4c59fcf35349eb3d913`。
実機負荷、SD/FTL、電断、LCDの表示は未確認である。
consoleの0%・中断可・100%はguest logで確認した。
