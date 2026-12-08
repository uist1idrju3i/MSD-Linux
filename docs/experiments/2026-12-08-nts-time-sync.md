# NTS時刻同期とRTC gate

- 状態: host・製品build確認済み、QEMUは4 phase中3 phaseでkernel同期、実機未確認
- 日付: 2026-12-08
- 関連: [option採否](../research/component-options/nts-time.md)、[設計](../design/time-sync.md)

A restartの600秒未同期は[補測](2026-12-08-nts-kernel-sync.md)で追跡した。
以下は当時の測定値を保持し、ntpdのsys同期とkernel同期の区別は補測を参照する。

## 目的と採否の基準

NTPsecで4 operatorのNTSを使い、3つの認証済み候補なしでは同期しない。
RTC不正時は利用者による概略時刻設定まで待ち、証明書時刻検証を緩めない。
firewall不正時のntpdは0 process、正常時のntpdは専用UID、許可したcapabilityだけを持つこと。
QEMUの測定区間にboot・rootfs A/B・dataのblock write増分が0であること。
これらは機能の確認として各条件1回を基本とし、性能比較には転用しない。
公開serverの到達不可・hostのUDP制限は失敗として保存し、NTS同期成功に数えない。

## 条件

基準は`4480121df2bfbbc5efadfb7782eb7725978f6ef2`。
PR 360がmainへ未統合なのでnetwork branchから派生し、PR 360を変更しない。
NTPsec 1.2.6 archiveのSHA-256は
`c82f213532d2a5b5e9c368127287ba69a20e3116bc134e64a5c767f7c96565d8`。
Buildroot recipeと同じ値を確認した。固定版・CA・4 operatorは全正常試験で共通とする。
host測定はSYS_TIMEを削除した専用containerで行い、設定でもclock disciplineを無効にする。
host時計の変更は試験に含めない。QEMU内の時計変更だけを許可する。

## 手順と計測器の検証

host unit testでRTC valid・invalid・absent、手動設定待ち、firewall拒否を検査する。
NTPsec実行では通常・1 operator遮断・2 operator遮断・誤CA・平文serverを区別する。
QEMUではRTCなしの待機を負の対照とし、手動の概略時刻設定後の資格情報と通信を測る。
hostとQEMUの取得log、status、source・binary hash、集計CSVを別名で保存する。

## host実NTPsecの結果

各条件n=1の機能試験で、性能比較ではない。`public-02`と`public-03`の最終条件を示す。
遮断試験は対象の名前をloopbackへ向け、NTS-KEを成立させない。
`public-02`にも通常・遮断・誤CAの成功試行を保存した。

| 条件 | NTS-KE成功/失敗 | cookie保有peer | peer選択 | 判定 |
|---|---|---:|---|---|
| 4運用者 | 4/0 | 4 | あり | 成功 |
| 1遮断 | 3/1 | 3 | あり | 成功 |
| 2遮断 | 2/2 | 2 | なし | quorum不足を確認 |
| 誤CA | 0/4 | 0 | なし | 成功 |
| 平文only | 0/1 | 0 | なし | UDP要求0。認証なしのfallbackを拒否 |

全4 endpointでTLS 1.3とNTS-KEを確認した。事前のTLS probeだけでなく、
NTPsec本体のcounter、cookie数、associationの選択を観測した結果である。
TLS group listはOpenSSLの`SSL_CTX_set1_groups_list`へ渡り、製品と同じ指定を受理する。
これは全接続でpost-quantum groupを交渉したという意味ではない。
hostは`disable ntp kernel`とSYS_TIME削除の両方を使い、実時計を変更していない。

### 計測器の失敗と対照

- `public-01`の誤CAは存在しないfileを指定し、CA contextの準備で停止した。
  修正後は実在する製品RAUC CAを指定し、4接続とも認証拒否を測った。
- 初期の平文fixtureはbind競合と無効なloopback addressで失敗した。
  最終試行は別containerのUDP responderとし、通常のUDP要求には応答する正の対照を確認した。
  NTS指定のNTPsecからはUDP要求0だった。quorum不足だけを拒否の根拠にしない。
- QEMU 01の照会helperは異常終了した。資格情報・SD write検査は完了したが、
  同期照会は測定不成立で、CSVの`valid=0`にする。
  shellへ渡すbinaryを圧縮・改行付きbase64へ変え、転送後のSHA-256を照合する。
  mode6要求の4-byte paddingも修正し、正常・未同期・空・error応答のhost 4試験を追加した。
  異常終了の単一原因は確定していない。
- firewall不正QEMU 01はcontainerのPATHにfakerootがなく、image準備前に停止した。
  選択したbuildの`host/bin`をrunnerのPATHへ加え、同じBuildrootのfakerootを使う。
  製品への依存追加ではない。これらの失敗もraw archiveへ残す。

## 製品build・容量・依存監査

baselineはnetwork branchの生成物。warm build後のtargetとSquashFS内のntpdをhash照合した。
`metadata.py`は最終imageのaccountとlockを読み、秘密のhash自体は出力しない。
targetの`/etc/passwd`には最終のfakeroot account追加が反映されないため、imageから調べる。
正規化したkernel設定の差分はDS1307とREGMAP_I2Cのmoduleからbuilt-inへの変更だけ。
HCTOSYS・SYSTOHCとrtc0指定は既定でも有効だったが、fragmentへ明記した。
最終のpatchはcontext行の空白警告を避けるため0-contextへ整形し、clean sourceへ再適用した。
Cと試験sourceはbuild時と同じ。generated tests/Makefile.inの追加3行の末尾空白だけを除いた。
整形前後のpatch、適用結果とhashを証拠へ残し、binaryの変更とは扱わない。

| 生成物 | baseline bytes | NTS bytes | 差分bytes |
|---|---:|---:|---:|
| target通常file合計 | 57,584,531 | 58,084,072 | +499,541 |
| Image | 19,925,504 | 19,995,136 | +69,632 |
| rootfs.squashfs | 28,262,400 | 28,446,720 | +184,320 |
| sdcard.img | 1,241,513,984 | 1,241,513,984 | 0 |

targetのPython関連fileは0、ntpqと標準S49ntpdもない。
主な追加fileはntpd 273,376 bytes、libseccomp 157,448 bytes、
libcap 42,816 bytes、libpsx 14,024 bytes、launcher 14,112 bytes。
丸めたpartition容量やSquashFS圧縮率をtarget通常file合計と混同しない。

固定libseccomp 2.6.1へ2.6.2の4 security advisory修正をproduct patchで戻した。
host regressionは7,973成功、89 skip、失敗・error 0。target libraryも同じpatchでbuildした。
新規packageのlegal-infoを収集した。localのmsd-timeのhash fileなし警告は、
COPYINGのhashを追加して再収集し、hash照合成功を確認した。
全体legal-infoは既存ccache archive欠損で失敗した。全依存監査完了とは扱わない。

## QEMU結果

正常A/B 01のfresh・restartではRTCなしの待機、手動設定後の起動、
UID/GID 204、Groups 204のみ、CapEff/CapPrm `0000000002000400`、
CapAmb 0、NoNewPrivs 1、Seccomp 2、測定区間のSD write増分0を確認した。
Groups 204はntpdが設定するprimary groupと同じ値で、他のgroupはない。
全4 NTS-KEが成功し、A freshのlogでは認証peerによるclock stepも記録された。
ただし前記helper異常のため、この試行のmode6同期判定は使わない。
02は4 phaseとも資格情報とSD write検査が成功し、転送hashとmode6応答も得られた。
ただし150秒の観測ではleap 3・kernel STA_UNSYNC 1のままだった。
固定sourceの初期周波数校正は`CLOCK_MINSTEP=300`で、driftをRAMだけに置く製品では
再起動時にも周波数の学習が必要になる。03では観測窓を600秒へ延ばし、
peer選択だけでなくSTA_UNSYNC解除も同期成功の条件にした。
03の結果は次のとおり。全phaseで資格情報、RTC待機、block write増分0の検査は成功した。

| slot | phase | host経過秒 | kernel同期 |
|---|---|---:|---|
| A | fresh | 882 | STA_UNSYNC 0 |
| A | restart | 703 | STA_UNSYNC 1。600秒の観測では未成立 |
| B | fresh | 945 | STA_UNSYNC 0 |
| B | restart | 389 | STA_UNSYNC 0 |

A restartはNTS-KE成功4、leap 0、stratum 2、peer 10272を得たが、
kernelはTIME_ERROR 5のままだった。単なる外向き通信不可とは扱わない。
sourceには300秒の初期周波数校正があるが、600秒後も未解除だった原因は未確定。
この結果を全4 phaseの同期成功とは報告せず、追加の時間経過・校正状態の調査を残す。
firewall不正02はA/Bのfresh・restartとも起動拒否を確認した。

`/run/msd-time/time-known`は同一bootでRTC読込みまたは利用者の時刻設定が済んだ印であり、
NTSの認証済み同期を示さない。作成時にRTCへ書かず、RTC更新はkernelの同期状態に任せる。

## 再実行と証拠

基本commandは以下。公開serverの状態・DNSは実行時に変わる。

```sh
python3 tests/msd-time/run.py
python3 tests/msd-time/query_test.py
docker/msd-dev make -C output/r04-build
docker/msd-dev python3 tests/msd-time/qemu.py --build output/r04-build --out output/nts-work/qemu-A-new --slot A
docker/msd-dev python3 tests/msd-time/qemu.py --build output/r04-build --out output/nts-work/qemu-B-new --slot B
```

host実験は`public.py`へhost NTPsec build、対象source、product CA、出力先を指定する。
実行時のcommand・version・設定・log・観測JSONとCSVは証拠archiveに保存する。
`archive.py`がrawから[集計CSV](2026-12-08-nts-time-sync.csv)を照合し、
sourceとrawの各memberをSHA-256 manifestで検証する。
[証拠archive](2026-12-08-nts-time-sync-evidence.tar.gz)と
[archiveのSHA-256](2026-12-08-nts-time-sync-evidence.tar.gz.sha256)を併置する。
secret・image本体・core dump・RTC書込みの実測をarchiveへ混入させない。

## 採否と残件

NTPsec 1.2.6のC-only recipe、4運用者の3-of-4、TLS 1.3、製品CA、
RTC gate、/run状態、専用UIDとseccompを採用する。
`-g`は妥当なRTCまたは明示的な手動設定の後だけ許す最初の大幅補正であり、
認証なしpeerや証明書時刻の回避は許可しない。
RTC更新はkernelのSTA_UNSYNC解除後の11分modeを選ぶ。
利用者空間に常駐root writerを追加せず、I2C registerへのwriteだけでSD fileは触らない。
直後の電断では未反映になり得る。実機RTCの停電保持、VLF注入、
rtc0の実enumeration、11分modeのI2C write、Wi-Fi、LCDは未確認。
QEMUやhostの成功でこれらを代用しない。
RAUC HTTPSの信頼時刻gateは契約・鮮度の判断が残るため未実装とする。
