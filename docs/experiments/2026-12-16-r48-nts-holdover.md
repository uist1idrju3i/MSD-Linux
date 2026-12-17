# R48: 有線切断後のNTS再選択とholdoverの調査

- 状態: 利用者判断で既定pollを維持。分単位の復帰待ちを受容しR48を完了
- 日付: 2026-12-16
- branch: `devin/1797436411-nts-holdover`
- 関連: [旧local NTS試験](2026-12-15-dual-network-services.md)

## 計画と判定基準

製品は変更しない。既存の4-server、test CA、Docker内部networkとdual QEMUを使い、
WPA2で有線切断前からWi-Fiでの認証付き同期まで連続採取する。
旧記録の130秒は固定の待機時間で、復帰時間の上限ではなかった。
peer選択、認証済み受信、kernelのSTA_UNSYNCを別々に測る。

当初は基準5回を計画したが、S45起動失敗の調査で中断した。
継続依頼の最小条件に合わせて基準3回、minpoll 4・maxpoll 6の候補3回とした。
各runが10～24分程度かかり、起動診断も別に行うため5回へは増やしていない。
小標本であり、実機や公開serverに対する統計的な優位性の証明とはしない。
interface再検査はsource上の到達性を調べる。intervalは起動引数-Uであり
設定fileだけの候補ではないため、今回の比較測定には含めない。
各runの切断前にpeer選択とkernel同期を確認する。
初期同期は最大900秒、切断後は最大600秒で打ち切り、失敗も残す。
選択・認証済み受信の増加・kernel同期が揃った最初の標本を復帰とする。
採取間隔は2秒を目標とし、処理時間による実際の標本間隔を生値へ記録する。
sampleの間に起きる状態変化は区間として扱う。

候補の推薦条件は復帰中央値が基準より30%以上短く、全runで600秒以内に復帰し、
通常操作窓のSD counter増分0、NTS認証失敗0、minsane 3維持である。
通信増加とclock offsetは別に示す。製品へ採用する判断は利用者に委ねる。
独立していない同じhost時計の4 serverなのでUTC精度・実機driftの試験とは扱わない。
新規daemon・gatewayの定期probe・永続状態は加えない。

## Sourceで確認した機構

対象はNTPsec 1.2.6。以下の行番号は
`output-kernel-hardening-product/build/msd-ntpsec-1.2.6/`を基準とする。
製品固有のlauncherは`package/msd-time/launch.c`、
設定は`board/cardputerzero/rootfs-overlay/etc/msd-time.conf`である。
upstreamのtagは[NTPsec_1_2_6](https://gitlab.com/NTPsec/ntpsec/-/tree/NTPsec_1_2_6)。
生成物のconfig headerとlogも読み、単にLinux向けの処理が存在するだけとは区別した。

### reachとpoll、burst

- `ntpd/ntp_proto.c:934-976`は通常の送信時に8-bitのreachを左shiftする。
  正常受信は`:640-648`でbit 0を立てる。reach=377は8回分の履歴を八進数で表示した値である。
  最後の応答から8回連続で失敗すると0になる。
  すでに失敗が続き最後の1が上位bitまで移っていれば、切断後に8回待つとは限らない。
  `NTP_UNREACH=10`は別のwatchdogであり、8-bit registerの長さではない。
- `ntpd/ntp_proto.c:1205-1285`のpoll間隔は2の指数で、minpoll/maxpollで制限する。
  既定6/10は64～1024秒。到達不能時にもhpollを使うので、切断から常に64秒とは限らない。
  送信間隔には乱数とrate managementも加わる。
- `ntpd/ntp_proto.c:1235-1266`の最早送信は通常2秒だが、
  `throttle - ((NTP_SHIFT - 1) << minpoll)`が大きければさらに遅れる。
  送信ごとに`:2247`付近で`(1 << minpoll) - 2`を加える。
  `headway`はこのthrottleをcontrol queryで読んだ値である。
- `ntpd/ntp_proto.c:947-953,630-641,1020-1024`はiburstをretryから開始し、
  応答を得たら残りのburstを送る。製品にはすでにiburstがある。
  [assoc-options.adoc:16-47](https://gitlab.com/NTPsec/ntpsec/-/blob/NTPsec_1_2_6/docs/includes/assoc-options.adoc#L16)
  の説明は、到達時のburstが8 packet、非到達時のiburstが6 packet。
  2秒間隔という説明だけから実際の完了時間を計算してはいけない。

### Interfaceと送信元の再選択

`ntpd/ntp_io.c:3017-3132`はLinuxのlink/address/route通知を購読し、
`UPDATE_GRACE=2`秒後のinterface scanを予約する。
`:345`の300秒は定期scanの既定値で、通知が正常なら毎回300秒を待つ設計ではない。
`ntpd/ntp_timer.c:290-296`がscanを呼ぶ。
旧WPA2 logの`qemu/guest.log:601`にも
`Listening on routing socket ... for interface updates`があり、この経路の初期化は実行されていた。
ただし、この一行だけでは個別の通知受信時刻までは分からない。

`ntpd/ntp_io.c:1615-1664`は消えたinterfaceからpeerを切り離し、
phase 3で全peerの送信元を再選択する。
`ntpd/ntp_peer.c:478-534`の`peer_refresh_interface()`は、
`select_peerinterface()`で送信元が変わると`peer_clear(..., "XFAC", false)`を呼ぶ。
`ntpd/ntp_io.c:2388-2427,2500-2555`はUDP socketのconnect/getsocknameで
routeに合うlocal addressを調べる。peerの`dstadr`はserverではなくlocal addressである。
したがって、serverのIPが変わらなくても有線からWi-Fiへの変更でfilterを作り直す。

`ntpd/ntp_proto.c:1295-1360`の`peer_clear()`と`include/ntp.h:286-322`は
reach・burst/retry・filter・offset・dispersion等を消す。
hpollはminpollへ戻し、次のpollを0～`2^minpoll - 1`秒後へ分散する。
rate制限のthrottleとNTSのcookie配列はこの消去範囲に含まれない。
再bind後のreach=0は古い有線peerで8回pollが失敗したことの証拠にはならない。

### CookieとNTS-KE

`ntpd/ntp_proto.c:2220-2227`では、FLAG_NTSのpeerにcookieがあれば認証付きpacketを送り、
なければNTS-KEを再開して送信を止める。平文NTPへのfallbackはない。
`ntpd/nts_extens.c:68-85`は送信ごとにcookieを1個使い、placeholderで補充を求める。
同file`:398-416`で認証された応答からcookieを補う。上限は`include/nts.h:109`の8個。
route変更だけで常にKEをやり直すわけではない。

cookieを使い切ると`ntpd/ntp_proto.c:2615-2631`の`restart_nts_ke()`が
FLAG_LOOKUPを立て、再試行を少なくとも256秒、最大4096秒へbackoffする。
この256秒は130秒の固定timerではない。
再KEのTLS handshakeでは既存のCA・hostname・TLS 1.3の検証を維持する。
KE回数、認証済み受信回数、peer選択は別々の指標である。

### Filter、selectionとkernel

`ntpd/ntp_proto.c:1376-1469`は8標本のfilterを持ち、
古いdispersionを増やし、重み0.5で合成する。
初期値は16秒、選択のmax distanceは既定1.5秒である。
`peer_unfit()`の`:2684-2732`はreachだけでなくleap・stratum・root distance・dispersionを検査する。
新しい認証済みpacketが1個届いても、初期dispersionや外れ値の条件で不適合になり得る。
`ntpd/ntp_proto.c:1610-2005`の選択・交差区間・clusterを通り、
`:1982-1986`で少なくともsys_minsaneのsurvivorを要求する。
現行の`tos minsane 3`を維持する。

[ntp-conf-body.adoc:196-208](https://gitlab.com/NTPsec/ntpsec/-/blob/NTPsec_1_2_6/docs/includes/ntp-conf-body.adoc#L196)ではminclockの既定は3で、
minsaneとminclockは同じつまみではない。
4 serverのうち3者を保つ現行方針を、独立した3者の絶対UTC保証とは扱わない。
今回の4 serverは同じhost時計を使うため、相関した故障も検証できない。

peer選択とkernelの`STA_UNSYNC`は別である。
`ntpd/ntp_loopfilter.c:37,589-660`の初期周波数推定には既定300秒のstepoutが関係する。
これは毎回のUSB切断に130秒のholdover timerを設定するものではない。
切断中もkernel時計は進む。継続中の周波数補正やerror estimateがあるため、
peer不在を即時のclock停止、または一定のppmのfree-runと読み替えない。

## 候補と費用

全候補でNTS認証、TLS/CA/hostname検証、4 serverとminsane 3を維持する。
stateの置場は既存の`/run/msd-time/ntp/`で変えない。
新たな常駐process、gatewayの定期probe、永続fileを加える案は含めない。
ただし、機能を変えればwrite-zeroを実測し直す必要がある。

| 候補 | 再選択への作用 | wake-up・通信 | 今回の扱い |
| --- | --- | --- | --- |
| 既定minpoll 6 / maxpoll 10、iburst | 現行のpoll・filter・rate制限 | 4者合計の定常要求は理論上約14～225回/時。burstやKEは別 | 基準を反復 |
| minpoll 4 / maxpoll 6、iburst維持 | poll待ちとrate制限の時間尺度を縮める | 理論上約225～900回/時。対応する端点では4～16倍。既定の最長pollと候補の最短pollを比べると64倍 | 設定だけで3回測定 |
| maxpoll 6だけ | 長期安定後の1024秒pollを64秒へ制限 | minpoll 6の225回/時へ近づく。短い起動試験で差がなくても長時間では増える | 未測定 |
| iburst追加 | すでに有効なので追加余地なし | 現状維持 | 採用済みの項目として確認 |
| burst追加 | 到達中にも標本を増やせるが切替直後を直接保証しない | 到達時のburst・wake-up増加。rate制限も残る | 非推奨・未測定 |
| scanを-U 10へ | 定期scan fallbackの待ちを減らす | scanは300秒ごとから10秒ごとへ30倍。scan自体はNTP requestではない | 起動引数の変更なので設定fileだけの比較から除外 |
| interfaceのevent経路を変更 | 既存の2秒猶予を変える。通知がすでに届くなら短縮は小さい | eventの連発と再clearの影響を要調査 | source変更が必要。今回は実装しない |

`-U`の解析は`ntpd/ntpd.c:355-370`、製品の起動引数は
`package/msd-time/launch.c`にある。`interface`のlisten/ignore規則はscan周期の設定ではない。
`tinker`でdistanceやstep閾値を緩める、`true`/`prefer`で選択を誘導する、
minsaneを下げる、といった案は品質・信頼方針を変えるため候補から除く。
providerが許すpoll頻度は公開serverで別途確認しなければならない。

## 測定結果

製品source・設定は変更していない。途中記録をcommit・pushしてから調査を再開した。
基準の前2回には他のQEMUとの重なりがある。
追加の基準1回と候補3回は順番に起動し、同時に別のQEMUを動かしていない。
したがって設定とhost負荷を完全に分離したA/Bではない。
逐次の基準1回でも418.03秒かかったことを反証として併記する。

| run | 過程 | USB切断beginから復帰marker | 通常操作のsector増分 | NTS受信good増分 / bad増分 | KE good増分 / bad増分 |
| --- | --- | ---: | ---: | --- | --- |
| baseline-02 | kernel同期を確認してから切断 | 276.87秒 | 0 | 23 / 0 | 0 / 0 |
| baseline-03 | 同上 | 601.53秒 | 0 | 39 / 0 | 0 / 0 |
| sequential-baseline-08 | 逐次、同上 | 418.03秒 | 0 | 27 / 0 | 0 / 0 |
| sequential-poll4-04 | 逐次、同上 | 63.22秒 | 0 | 35 / 0 | 0 / 0 |
| sequential-poll4-05 | 逐次、同上 | 20.69秒 | 0 | 20 / 0 | 0 / 0 |
| sequential-poll4-06 | 逐次、同上 | 17.04秒 | 0 | 24 / 0 | 0 / 0 |

時刻はguest uptimeである。切断操作のbegin/endの幅は0.37秒と0.43秒。
追加4回の幅と観測間隔は同名JSONに記録した。
観測間隔の最大は全6回で4.11秒であり、標本間の状態変化は連続追跡していない。
baseline-03は600秒境界の最後の照会で復帰を検出した。
600秒以内の復帰を満たしたとは扱わない。

| 設定 | 有効数 | 復帰の最小 / 中央 / 最大 | 600秒以内 | 通常操作の書込み |
| --- | ---: | --- | ---: | --- |
| 既定 | 3 | 276.87 / 418.03 / 601.53秒 | 2/3 | 全回0 sectors |
| minpoll 4・maxpoll 6 | 3 | 17.04 / 20.69 / 63.22秒 | 3/3 | 全回0 sectors |

候補の中央値は基準より約95%短く、事前の30%短縮条件を満たした。
ただし基準の条件混在があり、実機や任意の負荷で95%短縮すると保証しない。

clock診断は同じprivate test serverへ送る独立した48-byte UDP要求で、
NTSの選択にもclock設定にも使わない。製品の平文fallbackではない。
これは未認証の測定値なので、NTSの証拠には認証済み受信counterを使う。
Wi-Fi観測窓のclock offsetは次のとおり。符号はserver時刻からguest時刻を引いた方向で、
ネットワークの非対称性とQEMUの遅延を含む。実機の水晶のdriftとは扱わない。

| run | 最初 / 最後のoffset | 差 | 診断標本の時間幅 | 診断RTT最大 |
| --- | --- | ---: | ---: | ---: |
| baseline-02 | 4.094124 / 11.361957 ms | +7.267833 ms | 263.66秒 | 16.041994 ms |
| baseline-03 | -1.940489 / 2.572775 ms | +4.513264 ms | 588.02秒 | 15.694141 ms |
| sequential-baseline-08 | -2.536774 / -2.811432 ms | -0.274658 ms | 401.21秒 | 14.260769 ms |
| sequential-poll4-04 | -2.506971 / -4.198551 ms | -1.691580 ms | 53.58秒 | 12.036800 ms |
| sequential-poll4-05 | -1.009822 / -2.934098 ms | -1.924276 ms | 18.36秒 | 14.735937 ms |
| sequential-poll4-06 | 4.639864 msの1標本 | 評価不能 | 0秒 | 27.887344 ms |

poll4-06はholdoverが短く、定期診断の標本を1個しか採れなかった。
JSONのclock_change_ms=0は同じ標本の差であり、driftが0だったとは扱わない。

### 観測した通信

PCAP全体からUDPの両portが123のflowだけを数えた。
独立したclock診断のclient portはephemeralなので除外した。
これはpacket数であり、暗号検証の成否は上のNTS counterで別に確認した。
表の幅は最初から最後の該当packetまでで、全boot時間や定常状態の時間ではない。
CPU wake-upと電力は測っていない。

| run | 有線の要求数 / 観測幅 | Wi-Fiの要求数 / 観測幅 |
| --- | --- | --- |
| baseline-02 | 69 / 638.08秒 | 23 / 234.00秒 |
| baseline-03 | 70 / 643.09秒 | 41 / 586.02秒 |
| sequential-baseline-08 | 51 / 309.21秒 | 29 / 387.02秒 |
| sequential-poll4-04 | 111 / 340.07秒 | 28 / 60.03秒 |
| sequential-poll4-05 | 115 / 358.95秒 | 26 / 18.02秒 |
| sequential-poll4-06 | 115 / 356.12秒 | 26 / 20.01秒 |

候補は起動直後や切断後の短い窓で多くのpacketを送る。
burstとfilter初期化を含むため、この表を定常時の1時間当たり要求数へ外挿しない。
長期安定後の比較は候補表の理論値であり、公開providerの許容頻度は未確認である。

### 利用者の決定

利用者はNTPsecの既定pollを維持し、minpoll/maxpollを変更しないと決めた。
切断後もkernel clockは進み続けるため、認証付きpeerの再選択に分単位かかることを受け入れる。
130秒や実測最大値を復帰の上限とする決定ではない。
測定時の短いpollの推奨は採用しない。
R48はこの判断で完了とする。生の値・失敗・小標本と負荷条件の違いはそのまま残す。

clockが進むことは、同期状態や時刻精度の保証ではない。
NTS認証、4 serverとminsane 3、既存の同期gate、RAM状態、通常書込み0は維持する。
S45の初回check問題は台帳のR51へ分け、別branchで修正する未対応事項とする。

全6回で切断後にKEの増加なしで認証済み受信が増えた。
この6回ではNTS-KEの再handshake待ちを復帰時間の原因とはしない。
baseline-02では切断beginがuptime 804.04秒、
807.68秒に4 peerのlocal addressがWi-Fiへ変わりreach=0、headway=408～469だった。
845.70秒には認証済み受信71、peer=0、全peerのflash=0x1600となった。
1080.10秒の標本でpeerが再選択され、1080.91秒のmarkerで復帰を検出した。
kernelのSTA_UNSYNCはこの間0だった。
このrunでは300秒の定期interface scanを待った仮説にも反証がある。
ただし、古い130秒の観測だけにこの詳細をそのまま当てはめることはできない。

### 失敗したrun

- baseline-01はseedのrootfsを製品imageへ置換する処理が計測器から抜けていた。
  guestの`/usr/sbin/msd-wifi: FAILED`で止まり、NTS測定をしていない。
  既存の`install_product_rootfs()`を呼ぶよう計測器を直した。
  baseline-02/03では同じbinary照合とnetwork setupが成功した。
- baseline-04/05/06とpoll4-01/02/03は、
  `Starting RAM-only wired and Wi-Fi network: 0%. Safe to power off.`の後、
  最初のsetup管理commandが終了1となった。NTS setupより前なので、
  poll4の失敗やNTSの復帰不能には数えない。
  6件の所要host時間は順に494、480、479、341、488、496秒だった。
  一部を並行起動したため同じ失敗がまとめて発生した。繰り返しを追加せず停止した。
  CPU負荷との関係は未確認であり、S45失敗の原因は断定しない。

継続調査は[S45の起動失敗](2026-12-17-r48-s45-startup.md)に分けた。
sequential-baseline-07は診断用の文字列置換が複数行に一致してhost側で停止した。
guestを起動しておらず、S45失敗やNTS失敗には数えない。rawは別出力先に保持した。
長い安定後のpoll、IPv6 transport、公開NTS server、実SD/FTL、実機の電力は未測定。
今回の追加runnerはIPv4のprivate fixtureであり、製品のIPv6設定は変更していない。

## 入力と途中成果物

基準commitは`c5ab49bb1f72e4b5dfe6e1b3ddf0d787619dd045`。
Buildrootは`fdd5941e9753447802dc5fdcd67da3fc31f86659`、
GCCは15.3.0、guest kernelは6.18.64-v8、QEMUは11.1.3。
Docker imageは`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
host kernelはLinux 7.0.0-48-generic。build treeはwarmの既存出力を再利用し、
reconfigure・製品の再build・ccache測定は行っていない。

- kernel Image: `be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19`
- rootfs: `938288acbeaf0cf3e6a266db039e647c661c28b13a74250cb8f16da5e7db0720`
- seed: `a625cf474f71e6814ac37039fcd51d82c30c52600099d8d88cd67f595b24e67b`
- QEMU binary: `d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`
- 製品ntpd: `5d0d48a84f15726a69841d77e220b14138bfe1989a681053c3cd1fcc65f15072`

rootfs全体は旧R47と異なるが、旧R47と同じhashの保存imageから抽出したntpdと、
今回の製品imageから抽出したntpdのhashは一致した。
`output/r48-source/inputs.json`にtoolの版とsourceのhash、
各`output/r48-*/qemu/metadata.json`に入力image・計測器・test certificateのhashがある。
private keyやcookieの実値は文書に載せない。

実行例

```sh
python3 tests/msd-network/dual_nts_qemu.py \
  --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim \
  --seed output/wpa-2.12.2-hwsim/disk.img --ntpd output/nts-work/host-tools/sbin/ntpd \
  --auth wpa2 --subnet 172.30.91.0/24 --holdover-config baseline \
  --out output/r48-baseline-02
```

baseline-03/04/05/06のsubnetは順に172.30.92/94/95/96.0/24、
poll4-01/02/03は172.30.93/97/98.0/24である。
各runを新しいseedの写しから起動した。hostのblock counterではなく、
guestのmmcblk0と全partitionを読んだ値であり、物理SD/FTLの検証ではない。

CSVとJSONは13 run、982行の集計で、失敗を成功の中央値へ混ぜていない。
初回の集計ではDNS解決前のpeerにsrcadrがない場合を想定せず停止した。
rawを変更せず集計器を修正し、同じ入力を別出力へ再集計した。
途中記録のCSV/JSONはcommit `005138e`と`output/r48-previous-record.*`にも残した。
