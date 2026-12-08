# NTS時刻同期とRTC

[文書の索引](../README.md)へ戻る。

## 決定

clientはNTPsec 1.2.6。Cloudflareの`time.cloudflare.com`、Netnodの`nts.netnod.se`、
PTBの`ptbtime1.ptb.de`、TimeNLの`ntppool1.time.nl`をそれぞれ1 operatorと数える。
`ptbtime2.ptb.de`はPTBと同じoperatorなので4つ目の独立票にはしない。
全serverに`nts`、`tos minsane 3`を指定する。NTS-KEが成功しただけでは同期成功ではない。
3つ以上の認証済み時刻候補とntpdの選択・clock disciplineを必要とする。
networkの受入れでは、固定のNTS/quorum設定に加え、ntpdのleapが3以外、stratumが1〜15、
選択peerがある状態を確認する。leap 1/2の閏秒予告も同期状態である。
kernel PLLのSTA_UNSYNC解除は別の状態であり、RTC更新の条件として分けて測る。
平文NTP、証明書の時刻検証迂回、RTCをquorumの1票として数える構成は採らない。

## 初期時刻

RX8130はv5 overlayの`epson,rx8130`、I2C 0x32、`rtc-ds1307`で扱う。
driverはVLFを検出するとread_timeで`-EINVAL`を返し、set_time成功時にVLFを消す。
kernelのHCTOSYSに加え、起動launcherもRTC_RD_TIMEの成否を検査する。
RTC driverはbuilt-inにする。ただしI2C controller等のprobe順でHCTOSYSに間に合わない場合も、
S47の明示readで補う。実機でのrtc0の列挙とread成功は別途確認する。

RTC不正・不在ではntpdを起動しない。英語boot messageで時刻不明と
`sudo date -s`による概略時刻設定が必要なことを伝える。専用UIはR45で扱う。
build日時や適当な下限値を信頼済み時刻として採用しない。
待機中のlauncherはrealtime timerfdのCANCEL_ON_SETで明示的な時計変更を待つ。
単に時間が経過した場合は信頼状態を進めない。起動直前にfirewallを再検査する。
概略時刻がまだ誤っていれば、通常の証明書検証が失敗しNTSは再試行する。

## RTCへの書込み

kernel RTC_SYSTOHCの11分modeを選ぶ。ntpdの認証済み選択だけではRTCへ書かず、
kernelのSTA_UNSYNC解除を待つ。解除時はworkerがqueueされ、RTCの更新可能な時刻を待って
初回を書き、成功後は約11分周期で更新する。状態を監視してrootのhwclockを繰り返し
起動する別daemonを増やさない。

「ntpdのsys同期から11分以内にRTCへ反映する」という上限はない。
RAM driftがないbootでは初期周波数の測定とclampが入り、kernelへの移行は受信sampleにも
依存する。RTC errorや通信断でも延びる。実機でも初回RTC更新まで11分を超え得るが、
実機での所要時間は未測定である。根拠と時系列は[同期状態の実験](../experiments/2026-12-08-nts-kernel-sync.md)を参照。
この待機を解除するためにdriftをSDへ保存したり、STA_UNSYNCを強制的に消したりしない。
現要件には初回RTC更新の期限がないため保守的な条件を維持する。早期反映を必須にする場合は、
明示writeの認証・時計精度・再試行条件を別に決める。同期直後の電断では未反映になり得る。
hwclock applet自体はあるが、serviceからは呼ばない。fake-hwclockも選択しない。
`/etc/adjtime`を作らず、SDへ時刻を保存しない。RX8130CEの保持・VLF・I2C更新は実機未確認。
これはRTCのI2C register writeであり、SDのfile更新ではない。
SD writeが増えないことはblock統計でも確認し、実機RTC保持の確認とは分ける。

## 権限・write

ntpdは起動後に専用のlocked accountへ降格し、SYS_TIMEとNET_BIND_SERVICEだけを残す。
SYS_NICEは外部patchで外す。初期のroot launcherと定常ntpdの権限を区別する。
root launcherはfirewall検査にNET_ADMIN、bounding set削減にSETPCAP、
RTC読込み後の時計設定にSYS_TIME、ntpdの降格用にSETUID/SETGIDを使う。
ntpdへのexec前にNET_ADMIN/SETPCAPを除き、降格後は時計と低port bindの2つだけになる。
PIDは降格前にroot所有directoryへ書き、logfileは降格後の設定読込み時にntp所有directoryで開く。
これにより、DAC_OVERRIDEやCHOWNをntpdの起動権限に足さない。
S45の後にfirewallを検査して起動する。同期をboot・mark-goodの成功条件にはしない。
drift・PID・cookie・logはRAMだけとし、statistics・NTS server機能・補助scriptを使わない。
CAは製品の`/etc/ssl/certs/ca-certificates.crt`、設定はS03でread-only bindする。
client cookieはntpdのpeer構造体にだけ保持される。`nts cookie`の/run pathはserver用keyの
既定の永続pathを残さないための設定であり、NTS server自体は有効にしない。
再起動後の`/run/msd-time/time-known`は同じboot内での概略時刻確認だけを表し、同期成功markerではない。

## 更新との境界

RAUC HTTPS installを同期済み時刻がない場合に拒否するかは未決定とする。
推奨はHTTPS通信前に信頼時刻を要求すること。ただし毎bootのNTSを必須にするか、
妥当なRTCを許すか、同期の鮮度をどう扱うかを先に決める必要がある。
既存の証明書検証と署名検証を維持し、今回新しい同期marker必須条件を加えない。
妥当なRTCでoffline起動した直後やlocal bundle更新まで一律に拒否するかは、
[更新入口](rauc-update-entry.md)の同意・offline・復旧契約と合わせて別に決める。

## 検証

[実験記録](../experiments/2026-12-08-nts-time-sync.md)でhost、公開network、QEMU、実機を区別する。
QEMUのRTCなしは待機を検査する条件であり、RX8130の実動作確認ではない。
