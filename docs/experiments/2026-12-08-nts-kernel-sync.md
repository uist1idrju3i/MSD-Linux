# NTS選択とkernel PLLの同期時系列

- 状態: A/B restartを1200秒観測済み。製品logicの修正なし。旧Aの600秒未同期は再現せず
- 基準: `71c4f9a695d15171b374372e1872b654adab9784`
- 関連: [前回のNTS実験](2026-12-08-nts-time-sync.md)

## 目的・仮説

前回A restartは4つのNTS-KE成功と選択peerを得たが、600秒でSTA_UNSYNCが解除されなかった。
初期周波数測定とclamp、TCGでのstep/spike、kernel PLLの無効化を区別する。
遅いことだけからTCGの不安定性を原因とはしない。

## 条件と判定

同じwarm製品buildから独立したA/Bのdiskを作り、それぞれfresh後にrestartする。
freshは準備と最初の180秒、restartは1200秒を観測する。30秒ごとにmode6のsystem・peer、
adjtimexのstatus・offset・freq・maxerror、RAM drift fileの有無を記録する。
ntpdには試験専用のlogだけを追加し、freq_cnt・clock state・PLL有効状態を30秒ごとに出す。
計算・設定は変えず、専用binaryをRAMへ転送して試験中だけbind mountする。
製品image・vendor sourceは変更しない。各slot 1回で状態遷移を調べ、性能比較には用いない。
sys同期とkernel同期を別に記録し、1200秒で未成立なら未成立のまま残す。
block統計も前後で比べる。追加logは/runだけとし、通常の64 KiB上限は維持する。

## 再実行

```sh
docker/msd-dev python3 tests/msd-time/prepare-trace.py \
  --build output/r04-build --out output/nts-work/trace-ntp-01
docker/msd-dev python3 tests/msd-time/qemu.py --build output/r04-build \
  --out output/nts-work/qemu-trace-A-01 --slot A --trace \
  --trace-ntpd output/nts-work/trace-ntp-01/build/main/ntpd/ntpd \
  --trace-seconds 1200 --fresh-trace-seconds 180
docker/msd-dev python3 tests/msd-time/qemu.py --build output/r04-build \
  --out output/nts-work/qemu-trace-B-01 --slot B --trace \
  --trace-ntpd output/nts-work/trace-ntp-01/build/main/ntpd/ntpd \
  --trace-seconds 1200 --fresh-trace-seconds 180
python3 tests/msd-time/trace-results.py --work output/nts-work \
  --csv docs/experiments/2026-12-08-nts-kernel-sync.csv \
  --summary output/nts-work/trace-summary-01.json
```

元の出力は上書きしない。実測時はA/Bを同時に走らせた。hostはUbuntu 26.04.1、
OCI内のQEMU 11.1.3、raspi3ap、512 MiB、TCG、icount=off、slirpのIPv4/IPv6を使用した。
Buildroot・GCCは前回と同じwarm build。試験専用ntpdのbuildは成功し、config.hは製品と同一だった。
source treeの写しではloopfilterへlogだけを足し、製品targetとimageは再build・変更していない。

| 入力 | SHA-256 |
|---|---|
| QEMU | `d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36` |
| kernel Image | `57a0d491790c6811349787adb323c21f96285da81d817c7de05919c0e815c42f` |
| 製品ntpd | `b2285712abb64877bcccef17f74292b96231410dba2920fb92cdd617cd3d5796` |
| 試験専用ntpd | `6424abd451235caee94165836a97428dceef13816664ee511798d1f718c9a697` |

## 計測器

mode6のsystem変数、associationごとのoffset/jitter、adjtimexのraw値を照会した。
offsetはnano=1ならns、それ以外はus、freqは65536分の1 ppm、maxerror/esterrorはusである。
peerのoffset/jitter/delayとmode6のloop offset/jitterはms。loop frequencyはppmである。
内部logのoffset/jitter/driftは秒・秒・秒/秒、stateはNSET=1、FSET=2、SPIK=3、FREQ=4、SYNC=5。
利用者の表記S_NSET等に対応し、sourceの名前はEVNT_NSET等である。

照会器のnormal・空応答・control errorをhostで検査した。集計器はsys同期とkernel未同期を
同時に持つfixture、空capture、重複log、非有限値を検査した。
初回の解析ではmode6のleap=3をbit文字列と仮定して止まったため、decimal表記にも対応した。
測定中の照会器は終了値2でも全診断値を既に出力し、loopは終了値を無視して採取を続けた。
生logと当時のC sourceは保存し、測定後にhelperのdecimal 2/3判定もhost回帰試験で直した。
ntpdや製品imageの変更ではない。

周期はsleep 30秒に照会処理時間が加わる。restartは各41点、実際の間隔は概ね30〜31秒で、
labelの1200秒時点はntpd uptimeで約1210秒だった。時刻比較には保存したmonotonicも用いた。
freshは初回設定と180秒の観測だけで、kernel同期の再受入れ試験ではない。
再起動はQEMU processを正常に終了して再度起動し、RAMを使い回していない。

## 結果

| slot/phase | phase全体の秒数 | sample数 | ntpd sys同期の初観測 | kernel同期の初観測 |
|---|---:|---:|---:|---:|
| A fresh | 683 | 7 | 180秒までなし | 180秒までなし |
| A restart | 1291 | 41 | 330秒 | 420秒 |
| B fresh | 683 | 7 | 180秒までなし | 180秒までなし |
| B restart | 1292 | 41 | 330秒 | 390秒 |

初観測は30秒のlabelであり、正確な遷移時刻ではない。restart各41点は照会値がそろい、
query errorは0。両slotで最後はleap=0、stratum=2、選択peerあり、NTS-KE good=4、bad=0。
全96点でRAM drift fileは不在だった。毎bootで初期校正に入る条件はslotに依存しない。
資格情報・capability・NNP・seccomp・RTC不在待機の検査は4 phaseとも終了0。
rootfs A/Bとdata partitionの測定区間write増分は0。RTCへのI2C writeは測っていない。

内部logの主要点は次のとおり。uptimeはntpdの秒数で、sample labelとは少しずれる。

| slot | uptime | state | freq_cnt | kernelの状態 |
|---|---:|---|---:|---|
| A | 31〜301 | FREQ | 300 | STA_UNSYNC=1 |
| A | 331 | SYNC | 282 | STA_UNSYNC=1 |
| A | 421 | SYNC | 0 | STA_UNSYNC=0 |
| B | 31〜301 | FREQ | 300 | STA_UNSYNC=1 |
| B | 331 | SYNC | 292 | STA_UNSYNC=1 |
| B | 391 | SYNC | 0 | STA_UNSYNC=0 |

両slotでpll=1、kern=1を維持した。kernel statusは0x41から0x2001へ進んだ。
FSETとSPIKは30秒ごとのsampleにはなく、最初のstep以外の追加stepもなかった。
peer offsetはAで−4.161081〜1.844903 ms、Bで−2.985728〜3.140941 ms、
jitter最大はA 3.055171 ms、B 2.631670 msだった。
tcは初期化前の0を除き6で、maxpollの10ではない。30秒未満の一過性spikeは除外できない。

## 仮説の照合

### 初期周波数校正とclamp: 今回の待機では確認済み、旧Aの原因としては推定

1. `/run`のdrift不在とNSETを実測した。`init_loopfilter()`はfreq_cntを300に初期化する。
2. 初回stepでFREQへ入り、`mu < clock_minstep`の間は校正を待つ。両slotで301秒まで
   FREQ・freq_cnt=300、331秒でSYNCへの移行とcounter減少を観測した。
3. SYNC中もcounterが残ればkernel PLLの更新条件を満たさない。
   ntpdのleap=0・選択peerと、kernel STA_UNSYNC=1が同時に観測された。
4. `fabs(fp_offset) < CLOCK_FLOOR`の0.5 ms未満のsampleでcounterを早期に0へできる。
   Aは内部offset 0.209075 ms、Bは0.439258 msの記録でcounter=0になり、kernelも同期した。
   SYNCで待つ間はcounterを1秒ずつ減らすので、早期解除がなければさらに約300秒と次のsampleを待つ。

根拠は保存したloopfilterのsourceと上表である。今回のAは600秒未同期を再現せず、
旧A03のfreq_cnt・stateは採取していない。旧logの初回stepは起動13秒後、
周波数設定時のTIME_ERRORは322秒後で、600秒時点の校正待ちとは整合するが、同じ原因と断定しない。
旧B03の早期解除についても、当時のoffsetがないためCLOCK_FLOOR分岐だったかは未確認である。

### kernel PLL無効化: 今回は否定

実効logのpll/kernはともに1で、同じ製品設定のままkernel同期へ到達した。
`disable kernel`は製品設定になく、`start_kern_loop()`と実際のadjtimex更新まで到達している。
常時PLLを無効にする製品設定の欠落は見つからなかった。設定を足す修正はしない。

### QEMU TCGのclock jump: 原因とする証拠なし

追加stepや長いSPIKを示すsampleはなく、offset/jitterも上記範囲だった。
最初の概略時刻はhostで値を作ってからupload・認証・転送後に設定するため、
初回の数秒のstepだけをTCG jumpの証拠にはできない。
今回の待機はupstreamの校正で説明できる。TCG不安定性を原因として登録せず、
「600秒でkernel同期する」という保証のない旧観測窓を計測上の制約として残す。
旧Aの原因をさらに確定するには、同じ未成立をfreq_cnt/state付きで再現する必要がある。

## 同期の受入れとRTC

networkの同期はleapが3以外、stratumが1〜15、選択peerありを固定NTS/quorum設定と合わせて判断する。
NTS-KEの成功件数だけでは判定しない。旧JSONの`synchronized`はkernelの値なので意味を変えず保存し、
今回のCSV/JSONではntpd_syncとkernel_syncを分けた。前者だけでRTC書込み済みとは扱わない。

NTPsecの`clock_update()`は`local_clock()`のcase 1でleapを同期状態にし、wait-syncのparentも解除する。
kernelへの更新はfreq_cnt=0等で別に制約される。小さいoffsetで初回stepをしないNSET経路では、
最初のslewでsys同期を表示しても、FREQの約300秒と続くclamp・受信sample待ちが残る。
RTCが妥当な実機でも、早期解除の条件を満たさずsampleが遅れれば、sys同期からkernel同期まで
11分を超える経路はある。これはsource上の可能性であり、今回のQEMUや実機で11分超を実測した主張ではない。

kernelの`ntp_synced()`はSTA_UNSYNCを検査し、`sync_hw_clock()`は未同期なら書かない。
解除時にworkerをqueueし、成功後に11分周期を設定する。初回writeを「sys同期から11分以内」とする
旧説明は正確でない。[時刻設計](../design/time-sync.md)と[write台帳](../design/write-policy.md)を明確にした。
強制的なflag解除・永続drift・別のroot writerは足さない。期限のない現要件では保守的な条件を維持し、
早いRTC反映を要求する場合は明示writeと精度条件を別に決める。RX8130実機は引き続き未確認。

一次資料は[NTPsec loopfilter](https://gitlab.com/NTPsec/ntpsec/-/blob/NTPsec_1_2_6/ntpd/ntp_loopfilter.c)、
[protocolの同期通知](https://gitlab.com/NTPsec/ntpsec/-/blob/NTPsec_1_2_6/ntpd/ntp_proto.c)、
[製品kernelのRTC同期条件](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/kernel/time/ntp.c)。

## 証拠・未確認

[CSV](2026-12-08-nts-kernel-sync.csv)は4132行のmetricを生logから集計した。
[証拠archive](2026-12-08-nts-kernel-sync-evidence.tar.gz)と
[SHA-256](2026-12-08-nts-kernel-sync-evidence.tar.gz.sha256)を保存する。
archiveには各memberのmanifest、時系列・PCAP・process終了値・入力hash、
試験専用source、元のsourceとconfig一致記録、実行時のrunner/helperの写しを含む。
生logに重ねて表示された同じ内部log行はmonotonicで重複排除し、別の測定値には数えていない。

製品logicの原因は確認されていないため変更しない。今回の追加は計測器・集計・文書だけである。
実機のRTC保持・VLF・I2C write、実SDのFTL write、LCD表示、実機での同期所要時間は未確認。
