# msd-timeのtimerfd取消通知

- 状態: host正負試験成功。製品buildとQEMUを実行予定。
- 日付: 2026-12-13
- 関連: [月別索引](2026-12-index.md)、[DNS branchの失敗診断](https://github.com/uist1idrju3i/MSD-Linux/blob/7f1db68/docs/experiments/2026-12-13-dns-stage3-acceptance.md)

## 目的と採否の基準

基準はorigin/mainの`c2d874278ed4113495c9c8600b460ef6636ede43`。
timerfd_settimeのECANCELEDを致命的なerrorにせず、readと同じ時計変更通知として扱う。
hostで単発・連続ECANCELEDによるtime-known作成、正常arm時の非作成、
EIO/EINVALの失敗を検査する。再armの試行は最大3回とし、無限loopを防ぐ。

QEMUでfresh 1回と同じdiskの再起動9回を行う。毎回NTS/DNSを停止してRAMのmarkerを消し、
1971年へ戻してからNTSを起動し、概略時刻を設定する。
全10回でroot所有0600のtime-known、Unboundの起動、unbound-checkconf成功を要求する。
privacy監視を維持し、1回でも失敗したら停止する。
天然のsettime取消競合が各回起きたとは扱わず、分岐の網羅はhost故障注入で確認する。
これは起動・通知の機能検査であり、NTS同期やDoT到達性、長期性能の検査ではない。

## 根拠と実装

[timerfd_create(2)](https://man7.org/linux/man-pages/man2/timerfd_create.2.html)のNOTESは、
取消通知をreadする前に再armするとsettimeもECANCELEDを返し、それでも新timerはarmされると説明する。
使用中kernelのfs/timerfd.cでも、timerfd_setupがhrtimer_start後にtimerfd_canceledを判定し、
ECANCELEDを返す順序を確認した。vendorは変更していない。

`package/msd-time/launch.c`は取消通知でRAMのtime-knownを保存し、
各再armでCLOCK_REALTIMEを読み直す。read側も同じmarker保存と再armを経る。
通常のtimer満了後に再armが取消を返した場合も、時計変更待ちへ戻らない。
連続3回の取消でも、kernelが最後のtimerをarm済みなので通知を受け入れて終了する。
その他のerrorは従来どおり失敗する。既知時刻の条件はRTC・既存marker・時計変更通知のままで、
通知をNTSの認証済み同期としては扱わない。永続storageへのwriteは増やさない。
packageとboardの自作C/Hを検索し、同じtimerfd利用は他に見つからなかった。

## 条件と手順

Debian 13.8の開発container、QEMU 11.1.3、raspi3ap・512 MiB・CM0 DTB、
kernel 6.18.64-v8・Buildroot 2026.11・GCC 15.3.0を使う。
warmなoutput-rauc-tls-productでmsd-time、msd-dns、BusyBoxをdircleanして再buildする。
sourceとimage内binaryを照合し、各guestでもtime/DNS launcherとBusyBoxのhashを照合する。
このbranchには別PRのBusyBox修正を含めず、DNS branchへは後で通常mergeする。

```sh
docker/msd-dev python3 tests/msd-time/run.py
docker/msd-dev make -C output-rauc-tls-product msd-time-dirclean msd-dns-dirclean busybox-dirclean
docker/msd-dev make -C output-rauc-tls-product all
docker/msd-dev python3 tests/msd-time/cancel_qemu.py --build output-rauc-tls-product \
  --out output/time-cancel-qemu-01 --boots 10
```

## 結果と未確認

hostは16件成功。取消注入は実fileのtime-known作成と0600を確認し、
連続取消はsettime 3回で戻ることを検査した。EIO/EINVALは非0終了してmarkerを作らない。
生logはoutput/dns-stage3/time-cancel-host.log。
QEMUとimageのhash、中央値・最小・最大は実行後に同名CSVとともに追記する。
実機RTC、LCD、I2C、物理電源断は未確認。以前のDNS初回失敗548秒との同一原因は未確定。
