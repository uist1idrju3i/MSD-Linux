# msd-timeのtimerfd取消通知

- 状態: host正負17件、製品build、QEMUのfresh 1回と再起動9回で確認。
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
  --out output/time-cancel-qemu-02 --boots 10
```

## 結果と未確認

hostは当初16件、runner CLIの正常help・引数なし・10回未満の拒否を追加して17件成功。
取消注入は実fileのtime-known作成と0600を確認し、
連続取消はsettime 3回で戻ることを検査した。EIO/EINVALは非0終了してmarkerを作らない。
生logはoutput/dns-stage3/time-cancel-host-02.log。
初回commitの文書検査はDNS記録がmainに存在せず失敗し、DNS branchへのpermalinkに訂正した。
build完了前の検証がsource不在で失敗した後、shellが続行した準備試行01も無効として残す。
この試行は22秒で手動中断し、process記録のinterrupted=15とreaped=trueを確認した。
修正の回帰とは扱わず、buildの終了0とimage照合後に別IDの02でやり直した。
実行中のrunnerは変更していない。

```text
TIME_CANCEL_BUILD_EXIT=0
TIME_CANCEL_IMAGE_SOURCE_BINARY_MATCH=1
TIME_CANCEL_QEMU phase=fresh status=0 seconds=568
TIME_CANCEL_QEMU phase=restart-01 status=0 seconds=117
TIME_CANCEL_QEMU phase=restart-02 status=0 seconds=125
TIME_CANCEL_QEMU phase=restart-03 status=0 seconds=123
TIME_CANCEL_QEMU phase=restart-04 status=0 seconds=120
TIME_CANCEL_QEMU phase=restart-05 status=0 seconds=124
TIME_CANCEL_QEMU phase=restart-06 status=0 seconds=127
TIME_CANCEL_QEMU phase=restart-07 status=0 seconds=121
TIME_CANCEL_QEMU phase=restart-08 status=0 seconds=119
TIME_CANCEL_QEMU phase=restart-09 status=0 seconds=122
TIME_CANCEL_QEMU boots=10 status=0
```

全10 logでtime-known・DNS起動marker、unbound-checkconf、秘密漏出検査の成功を照合した。
再起動9回は最小117・中央値122・最大127秒。freshは568秒で、初回formatを含むため混ぜない。
これらは再現時の所要時間であり性能比較には使わない。
製品sourceの基準は`45442ef`で、後のCLI試験追加は製品binaryを変えない。
元のDNS branchから残っていたtarget内のanchor binaryは、mainにない生成物なので
保存済みのDNS diskを残して削除した。launcherとBusyBoxもdircleanし、branchのsourceへ戻した。

| 対象 | SHA-256 |
|---|---|
| msd-time source | `f25814b292a767a752f2cc24bc3bb2f50d1e7d2849271d262b7c5122f3f15b01` |
| image内time launcher | `103461d81f4dbcf1ab8e8aa094cf8c4cff46c0330eaa2b500719dc1a6fa95f92` |
| rootfs | `c076b6d14411fe8de106740ac2b6f9d1dd1f8ac237d7dafcef959f1ace7da75a` |
| SD image | `2c6a5a65b22a513266b119186160f16ecb038abfb89cf40bdd6985b3f220dfd9` |

QEMU 11.1.3のbinary hashは`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。
終了後に同じ開発image内の実行binaryで再確認し、time-cancel-runtime-meta.logへ保存した。
ccacheのbuild直前の統計は未採取。終了後の累計はcacheable 245942、hit 131148、
miss 114794、cache size 3.1 GiBで、今回のbuild単体の値ではない。
DNS再buildの容量確保のため、この後に1日超の再生成可能なccacheだけを削除した。
build logと照合値はoutput/dns-stage3/time-cancel-build.logとtime-cancel-image-hashes.json、
各起動のlog・process記録・結果はoutput/time-cancel-qemu-02に保存した。
全10回の生logを読み、time-known・DNS・privacyの成功と照合したfile一覧とhashは
output/dns-stage3/time-cancel-final-evidence.jsonに保存した。
一覧のSHA-256は`52a069647b9498088cbe01daf8c4523bc2016db0b817b1fa2bee67967361f035`。
容量確保のため、過去の保全用SD image 2個をlossless xzへ変換し、
解凍streamのSHA-256一致を確認してから元の保全用コピーを削除した。
対応先と元hashはoutput/dns-stage3/time-cancel-archive-map.jsonに記録した。
元のQEMU diskと失敗logは削除していない。
実機RTC、LCD、I2C、物理電源断は未確認。以前のDNS初回失敗548秒との同一原因は未確定。
