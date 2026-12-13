# DNS段階3の最終受入れ

後続の[時刻修正後の受入れ](2026-12-13-dns-stage3-timefix.md)は成功した。
以下は修正前の失敗とrunner選択の誤りを残す記録である。

- 状態: A-01のDNS起動待ちで失敗し停止。後続5回とcheckpointの再起動採用は未実施。
- 日付: 2026-12-13
- 関連: [以前の失敗と診断](2026-12-09-dns-stage3.md)、[BusyBoxの修正](2026-12-13-busybox-noecho.md)

[月別索引へ戻る](2026-12-index.md)。

## 目的と採否の基準

DNS branchへ最新origin/mainとBusyBox修正branchを通常mergeし、製品imageを再buildする。
anchorとBusyBoxのsource・target・SquashFS、SDのA/B rootfsをhashで照合する。
同じimageから別々のdiskを作り、診断付きfresh Aを3回、fresh Bを3回実行する。
Aの1回目では同じdiskを再起動し、保存したcheckpointの採用を確認する。
1回でも失敗したら診断を保存して後続を止める。privacy監視は無効化しない。

受入れは全6回の終了0、DNSSECの正負、RAM追跡、操作なしのSD write増分0、
操作中のcheckpoint保存、不正checkpointの拒否、英日併記の省略表示を満たすこととする。
再起動では保存前後のhashとcheckpoint選択markerを照合する。
過去の初回QEMU失敗1件は原因不明・再現せずとして分離し、今回の成功で説明し直さない。

## 条件と手順

環境は以前と同じQEMU 11.1.3・raspi3ap・512 MiB・CM0 DTB、containerはDebian 13.8、
Buildroot 2026.11・kernel 6.18.64-v8・GCC 15.3.0とする。
`msd-dev:local`のimage ID確認値は
`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
warmな`output-rauc-tls-product`でBusyBoxとmsd-dnsをdircleanして再buildする。
前のimage・SquashFSは新しい保全先へ写し、以前のhashと一致することを確かめる。
依存の版、fixture、既存のprivacy監視は変えない。

```sh
docker/msd-dev make -C output-rauc-tls-product busybox-dirclean msd-dns-dirclean
docker/msd-dev make -C output-rauc-tls-product all
docker/msd-dev python3 tests/msd-dns/anchor_qemu.py --build output-rauc-tls-product \
  --out output/dns-stage3/accept-busybox-A-01 --slot A --fixture --checkpoint-reboot
```

A-02・A-03・B-01・B-02・B-03はoutとslotを替えて実行する。
再起動検査はA-01だけに付ける。各回のlog・process情報・PCAPを別々に保全する。
fixtureは前回と同じ試験CA付きDoT endpointとGoogle DoHを使う。
試験用launcherとCAだけをguestのRAMへbindし、anchorとBusyBoxは製品binaryのままとする。
runnerはdiskの写しを2 GiBへzero拡張する。初回のformat・account作成はwrite測定窓の外である。

## 結果と限界

origin/mainは`c2d874278ed4113495c9c8600b460ef6636ede43`で既に取り込み済みだった。
BusyBox branchの`6675e2c92d7c7cc3d0c3acc2f5ed4296f73e0685`を通常mergeし、
月別索引の競合は両方の記録を残して解消した。
imageの基準はmerge commit `7ba8899805a2b345407f803c2769c5225636acf8`。
実験索引の未commit差分があるため、imageの表示は`7ba8899-dirty`である。
以前のimage・SquashFSの写しは保存済みhashと一致し、再buildは終了0だった。

```text
DNS_RESUME_BASELINE_ARCHIVE_MATCH=2
DNS_RESUME_BUILD_EXIT=0
DNS_IMAGE_VERIFICATION_EXIT=0
DNS_QEMU slot=A fresh=1 status=1 seconds=652
ACCEPT_SEQUENCE_STOPPED_ON_FIRST_FAILURE=1 slot=A repeat=01 status=1
```

| 試行 | 結果 |
|---|---|
| A-01 | freshのDNS起動待ちで失敗。再起動へ進まず停止 |
| A-02・A-03 | 未実施 |
| B-01・B-02・B-03 | 未実施 |

入力と生成物のSHA-256は次のとおり。anchorとlauncherのsourceはrepoとbuildが一致した。
BusyBoxはrepoのpatchをupstream fixtureへ適用したsourceとbuildを照合した。
targetとSquashFSのbinary、SD imageのA/B rootfsの一致も確認した。
更新入口のscriptもoverlay・target・SquashFSで一致した。

| 対象 | SHA-256 |
|---|---|
| anchor source | `f7a9a413a54cccb1488c6e7189315656f93523f89a8073ffaae5eae81601291e` |
| BusyBox askpass source | `b5e0d4cbf718416d1fd04788c261881711b4faecf0ca799077dcf34bced1c6fb` |
| image内anchor | `ec5e2cd4114ebf805a796de687b32138e8b2111aa7e4e6eba23fb23458cec309` |
| image内BusyBox | `1a5d232981733ba270aca4959da894f61c7d322c55261758ff463e5db969d6ea` |
| rootfs SquashFS | `463e6bb79afac48196001ae4fc77f787d6362723ab11c369ac6b1d9a58ef8692` |
| SD image | `d207f6cb999dab8fa02e8f126865f309b3d324e48a8cce48bfb886cb72ac7c0f` |
| QEMU binary | `d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36` |

### 今回の失敗で得た診断

DHCPv4・RAの確認とfixtureの設置後、概略時刻を設定した。
Unboundの起動を30回待って失敗し、診断が完了してからQEMUを終了した。
process記録はmeasurementのValueError、reaped=true、returncode=0、終了にSIGTERMを使用したと示す。
privacy監視は最後に`harness: secret leakage check passed`を記録した。

```text
DNS_RTC_ABSENT_WAIT=1
DNS_LOCAL_DOT_FIXTURE=1
DNS_DHCP4_RA_STATE=1
DNS_FAILURE phase=unbound-start status=1
ls: /run/msd-dns/anchor: No such file or directory
time change notification: Operation canceled
DNS_FAILURE_DIAGNOSTICS_DONE=1
```

`/run/msd-time`にtime-knownはなく、NTS launcher logに上記のerrorがあった。
診断が採った関連processのstatusには、待機中のrootのmsd-dns-launchだけがある。
msd-time-launchとntpd・Unboundは記録されていない。
PCAPは20 packets、平文53とTCP 853は0だった。fixtureの任意portの通信を853の数で評価しない。
DNSSEC、NTS同期、書込み測定、checkpoint、unbound-checkconfには到達していない。

`package/msd-time/launch.c`のarm_time_changeはtimerfd_settimeの非0を
`time change notification`という唯一のlabelでperrorして終了する。
一方、wait_for_timeのreadが返すECANCELEDは通常の時刻変更として処理する。
error labelが異なるため、今回はreadのECANCELEDではなく、timerを設定する側のfatal経路に対応する。
このsourceとbuild内source、targetとimage内のNTS launcherも一致した。
time-knownがない間は`package/msd-dns/launch.c`が待ち続け、その後のanchor初期化や
Unbound起動へ進めないことと診断は一致する。今回、DNS processのcrashを示す証拠はなく、
外部DoTの失敗を直接示すpacketも採れていない。
kernelがtimerfd_settimeでECANCELEDを返した詳細な競合条件と、
以前の548秒の失敗も同じ原因だったかは未確認である。

### 計測器の手順訂正と未実施

今回のA-01では誤って基底runnerの`tests/msd-dns/qemu.py`を直接呼んだ。
段3の検査を追加する正しい入口は上記の`anchor_qemu.py`である。
両者のDNS起動までの処理は同じであり、今回の起動失敗の観測は残す。
ただし直呼びでは後段のcheckpoint検査が追加されないため、段3の受入れとしては無効とする。
最初の失敗で停止する指示に従い、入口を訂正しての再試行も行っていない。
正本・pending-work・Wikiは完了状態へ変更せず、今回の記録は未commitで保持する。
失敗後に製品コードの修正、commit・pushは行っていない。

証拠は`output/dns-stage3/accept-busybox-A-01/`と隣接するconsole log、
`resume-06-build.log`、`resume-06-image-verify.log`、`resume-06-build-hashes.json`へ保存した。
sourceとbinaryの追加照合を含む`resume-06-failure-evidence.json`のSHA-256は
`498c1b25afe0bc6a325d116ac53d9b3044c37e54d03097dae1475c18a00a7708`。
manifest内の各fileのhashは実体から計算した。QEMU processは残っていない。

実機、LCD、keyboard、I2C、firmware tryboot、
物理電源断、長期間のRFC 5011鍵更新は今回の検証対象ではない。
