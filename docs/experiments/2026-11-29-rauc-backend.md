# RAUC custom backendとhealthのtarget確認

- 状態: QEMU機能試験完了。実機待ち
- 日付: 2026-11-29
- 担当: Devin
- 関連: [RAUC導入契約](../design/rauc-update-contract.md)

## 目的と仮説

PR③のbackend・read-back helper・healthをtarget buildし、通常起動の無書込みと、試し起動時だけの確定を確認する。
基準はmainの`7f6d79c`、構築開始時の実装入力は`63ab54beb3b31ce75f38744f4431fa1944290edf`である。
手順3で発見したinfoの副作用を、承認後の`497ef4d`で修正した。buildのoverlay配置前に反映し、最終targetとのSHA-256一致を確認した。

## 採否の基準（実行前）

- 新しいO=でbuildが成功し、BusyBoxのstatと書式指定が設定とtarget実体の両方で有効である。
- squashfsのbyte数を基準の26,660,864 bytesと比較する。size差だけで機能の合否は決めない。
- 正の対照のSD block書込み増分が0より大きいことを先に要求する。その後の通常起動のS99とget操作では、測定区間のSD書込み増分が0 bytesである。
- Aの通常起動ではS99がRAUCとget-pendingを呼ばない。
- Bの試し起動ではhealth成功後にmark-goodが成功し、autobootの既定がB、tryingが空になる。次のB通常起動ではS99が書き込まない。
- health失敗ではrebootを要求し、autobootの既定が変わらない。
- 構築可否と状態遷移の検査なので各条件1回とする。時間やsize差を性能の統計的な結論には使わない。

## 条件と手順

専用の`msd-dev:work-rauc`を使い、出力先は新規の`output-rauc-backend`とする。既存のbuild出力と試行12は使わない。
downloadとccacheは既存cacheを使い、build treeはcoldから開始する。追加領域は30 GB以内を目安に監視する。
QEMUは同時1本までとし、測定用の複製imageだけを接続する。DTのtryboot代用と実firmwareのtrybootは区別する。

### 既存QEMU経路の調査

`run-qemu.sh`はkernelとDTBを直接渡し、`-append`でroot等を指定する。firmwareにp1のautobootを解釈させる経路ではなく、wrapperはchosen/bootloaderのpartition・trybootを設定しない。
`boot-test.py`は継承したQEMU_DRIVE_FILEとQEMU_DRIVE_FORMATを除去し、imageの複製を起動する。DTの試し起動情報は追加しない。
`test-ab.sh`が変えるのはroot p6とsquashfs指定であり、firmware trybootを要求しない。
今回のrunnerは元DTBを複製し、`fdtput`でpartition=2/3、tryboot=0/1の32-bit値を付ける。cmdlineにはrauc.slot=A/Bを明示し、root p5/p6と対応させる。
これをfirmwareの一回限りのtrybootや、失敗時のfirmware fallbackの検証とは扱わない。

### 再実行の手順

測定toolを含むこのbranchを、専用のcloneでcheckoutして実行する。出力先が既存なら新しい名前へ変え、過去の証拠を削除しない。

```sh
export MSD_DEV_IMAGE=msd-dev:work-rauc
export BR2_DL_DIR="$PWD/dl"
export CCACHE_MAXSIZE=2G
build=output-rauc-backend-rerun
run=output/rauc-backend-rerun-01
mkdir -p output
docker/msd-dev make -C vendor/buildroot BR2_EXTERNAL=/work O="/work/$build" msd_cardputerzero_defconfig
docker/msd-dev make -C "$build" -j2 > output/rauc-backend-rerun-build.log 2>&1
docker/msd-dev make --no-print-directory -s -C "$build" show-info > output/rauc-backend-rerun-show-info.json
stat -c '%s' "$build/images/rootfs.squashfs"
rg '^CONFIG_(STAT|FEATURE_STAT_FORMAT)=' "$build"/build/busybox-*/.config
docker/msd-dev python3 board/cardputerzero/tools/bench/rauc-backend-qemu.py \
  --build "$build" --output-dir "$run" --boot-timeout 1800
```

runnerが専用のrootfs複製にtraceと計数を挿入し、元imageの複製にだけp5/p6を配置する。
QEMU_DRIVE_FILEをその複製、formatをrawに固定し、継承した追加drive・root指定を消す。socketは短い一時directoryに分離する。
Aを初期設定して正規に/dataをmountした後、guest内でtrying=Bを保存する。p7をhostから直接編集しない。
通常起動の呼出し数は、手動のget操作や明示的なinfo試験より前のS99 traceで判定する。
infoのRAM overrideは、実target RAUCで存在しないbundleを指定して初期化の副作用を検査する。署名済みbundleのinstall成功試験ではない。
別のfake info JSONによる検査は、target BusyBoxでのhelper動作確認だけに使い、実RAUCの検証を代用しない。

## 捨てた試行と経緯

build-01はdownload先を明示し忘れたため、初期のhost package構築中に自前containerだけを停止した。終了値は137である。
そのlogを残し、build-02では既存のrepository内download cacheを環境変数で指定して同じ新規O=の構築を再開した。
未完成のhost packageからの再開であり、build tree全体を再作成してcoldの時間比較を行ったものではない。

## 未確認の点

実機のfirmware tryboot、実SDのFTL、実電源断、LCD・keyboardは未確認である。

## 手順3で見つかった契約未達

read-back helperの`rauc --conf=/usr/lib/rauc/system.conf info`は、infoのAUTO設定modeにかかわらず、明示confによってREQUIRED初期化へ進む。
そのため、設定したdata-directoryが無ければ作成する。RAUC 1.15.2の`src/main.c:2990–2991,3036–3045`、`src/context.c:457–460,518–524,339–340`で呼出しを確認した。
hostの実RAUCで、data-directoryだけを専用fixtureへ変えた設定と存在しないbundleを指定し、directoryが実行前Falseから実行後Trueになることを再現した。
bundleを開く前の副作用なので、署名検証に失敗しても取り消されない。調査時点のhelperはRAM限定の契約を満たしていなかった。
対照として`--confopt=system:data-directory=/dev/shm/rauc-info-override-case`を追加すると、永続側のdirectoryはFalseのまま、RAM側だけがTrueになった。
これはhostの再現であり、ARM targetのwrite量の測定ではない。
承認後、`497ef4d`でhelperにRAMのdata-directoryへのconfoptを追加した。fake argvと実host RAUCの回帰試験を追加し、43件のsuiteが成功した。
この43件には測定runnerの4件も含む。helper修正の独立commitにはrunnerの変更を含めていない。

## 結果

### buildと入力

新規`O=output-rauc-backend`のbuildは終了0だった。途中の中断後は同じ新規treeを継続したため、最終makeはwarmな再開である。再configureや基準側の再buildは行っていない。
host OSはUbuntu 26.04.1 LTSだった。downloadは`dl`、ccacheは`.ccache`を共有し、`CCACHE_MAXSIZE=2G`を指定した。
開始前のcache統計は採っておらず、終了後の統計は過去の呼出しも含むため、hit率の比較には使わない。
build treeは完了時6.2 GiB、測定用の写しを含めても追加領域は30 GB未満で、測定中の空きは約70 GBだった。
rootfs生成時のHEADは`b285f1b`、測定scriptは`21502fa`の内容である。helperのsourceとtargetのSHA-256はともに`298d09736356e577b3a974082af7204e2dea9ad66f1a401ff0047b12788f8c2d`だった。

| 項目 | 生の値 |
|---|---|
| 開発image ID | `sha256:3e45df0ab536bf9e143510609d4da48b15a3210d574947bf779f0f1c32f84a9b` |
| QEMU | 11.1.3、binary SHA-256 `82248f8b0b31dcdc63d59c3f21b1f57a74e3f57346c582d740d33c0e8edcef04` |
| Buildroot commit | `bbbdab36565d4941b6b0449a0eedb5aac8a10c2e` |
| target compiler / linker | GCC 14.3.0 / GNU ld 2.43.1 |
| target kernel | `6.18.64-v8` |
| 基準rootfs.squashfs | 26,660,864 bytes、PR②の既存測定値 |
| 今回rootfs.squashfs | 26,669,056 bytes |
| 差 | +8,192 bytes、約+0.0307% |
| 元SD imageのSHA-256 | `a3c993f29dc19c8b42a60d13257aa0a80849e1e88bc10da33bf54288afe1e4da`、実行前後一致 |

このsize差にはBusyBox設定と③のfile追加等が含まれる。圧縮blockや鍵等の条件も関わるため、RAUC単独の増分や性能の同等性とは解釈しない。
BusyBoxの`.config`では`CONFIG_STAT=y`と`CONFIG_FEATURE_STAT_FORMAT=y`を確認した。targetの`/bin/stat`はbusyboxへのsymlinkだった。
guestの`stat -c '%d' /`と`/bin/busybox stat -c '%d' /`はともに成功し、Aは45829、Bは45830を返した。

### 計測器

採用したのはguestの`mmcblk0/stat`第7欄の差×512である。S99の直前にsync、終了後にもsyncを置き、それぞれの直後に計数した。S99の前後には3秒の待機を入れていない。
初稿の「S99の前後にsyncと3秒待機」は誤記だった。保存した証拠の`metadata/measurement-binaries.txt`にあるrunnerのSHA-256は`f7163314e13674f9562d8402e8e01dd8a9684c97f165c36cbcf337bd2661a3d3`で、commit `21502fa`のrunnerと一致する。同じ証拠の`metadata/head.txt`と`metadata/measurement-extra.patch`でも、測定時のS99 wrapperにsleepがないことを確認した。
3秒の待機を入れたのは正の対照と手動get・infoの計数である。S99の値は3秒静置後の増分ではなく、sync直後までの増分として扱う。測定値・CSV・保存した証拠は変更していない。
同じguestで64 KiBのdirect write・fsync・削除・syncを正の対照とし、A/B各段階で0より大きいことを要求した。
QMPでは接続先imageに対応するfile/rawの2 nodeを特定できたが、正の対照でも両方のwr_bytes増分が0だった。そのためQMPの0を無書込みの証拠に使わない。
guestの値はSD全体の合計である。0なら同じcard上のp1と/dataを含む全partitionの増分も0だが、正の値をpartition別やFS metadata別には分解できない。

### a/b: 通常起動と確定

| 条件（各1回） | S99のSD増分bytes | 手動getのSD増分bytes | 正の対照bytes | primary / A / B |
|---|---:|---:|---:|---|
| A、p5、DT partition=2、tryboot=0 | 0 | 0 | 602,112 | A / good / bad |
| B、p6、DT partition=3、tryboot=1 | 349,184 | 0 | 602,112 | B / good / good |
| B、p6、DT partition=3、tryboot=0 | 0 | 0 | 634,880 | B / good / good |

A通常・B通常のS99 traceにはRAUCとbackendの呼出しがなく、Aでは/data/raucも存在しなかった。
明示した実target RAUCのinfoは、欠損bundleに対して終了1、RAM directoryだけを作り、SD増分は0だった。
続くfake JSONと4-byteの仮partitionによるhelper検査では、targetのsh・awk・dd・sha256sumで`format=1 / slot=B`の印を作れた。
これは実bundleの署名検証や実partitionのinstall試験ではない。

B試し起動ではS99がget-pendingを呼び、`rauc --conf=/usr/lib/rauc/system.conf status mark-good booted`、backendの`set-state B good`へ進んだ。S99の終了は0だった。
autobootの既定は3、[tryboot]は2へ変わり、bootstateは`format=1 / trying= / bad=`になった。
次のB通常起動でも状態は同じだった。QEMUがp1から自動選択したのではなく、外部kernel・root指定と測定用DTBでBを起動した結果である。

mark-good前後の/data/raucの全通常fileは次のとおりである。

| file | Aで準備後 | B確定後 | 次のB通常 |
|---|---:|---:|---:|
| bootstate | 23 bytes | 22 bytes | 22 bytes |
| その他のfile（central.raucsを含む） | なし | なし | なし |

新規fileは0件、論理長の追加は0 bytesだった。既存bootstateの更新とp1の変更に伴うSD合計は349,184 bytesであり、file長やその差とは別の量である。
今回はinstallをせずtryingだけを正規のguest内で準備した状態なので、将来のinstall履歴やadaptive indexを含む量へ一般化しない。

### c: health失敗

正常なB確定前の写しを別に保存し、測定用cmdlineの指定時だけS99の直前でRAM上のready印を消した。
reboot要求marker、kernelのrestart、再起動後のPIN promptを順に確認した。rebootの実行もkernelのresetもstubに置き換えていない。
p1全16 MiBのSHA-256は前後とも`b5be935cd8407b4382cce03e2d92518fba62280319d3d1b2630be55209d90eeb`だった。autobootは既定2、[tryboot]3のままだった。
再起動後もQEMUのroot/DTB指定はBのままであり、実firmwareがAへfallbackした検証ではない。

全4条件でQMP quit・終了0・process reapを確認し、強制終了のfallbackはなかった。元SD imageのhashも変わらなかった。
経過はA 444秒、B試し起動66秒、B通常58秒だが、初回設定の有無も違うため性能比較には使わない。
初期設定ではpartition table再読取りのEBUSY、BtrfsのDUP警告を記録したが、その後のdata healthとmount状態の検査は成功した。
mini UARTのprobe error、mmc1初期化失敗、欠損したRAUC system statusの通知も生ログに残す。これらからUARTやSDIO等の実機動作が合格したとは扱わない。

## 証拠の保存

生ログ、result.json、DTB、build log、設定とtool情報を、同じリポジトリの[data系branch](https://github.com/uist1idrju3i/MSD-Linux/tree/data/rauc-backend-experiments)に保存した。
[archive](https://github.com/uist1idrju3i/MSD-Linux/blob/fd9b7e0/2026-11-29-rauc-backend-evidence.tar.gz)は754,670 bytes、SHA-256は`6f04a055d2e2920675f214b12cfb690194c4685e00d5cc2ca0c4c410bdf16037`である。
38 memberの長さとhashを元file・圧縮後の読戻しで照合した。個別のhashは同branchのmanifest.json、archiveのhashはSHA256SUMSに記録した。
imageと秘密値は保存せず、入力hashを記録した。元の出力は消していない。
