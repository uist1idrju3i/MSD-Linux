# RAUC移行後の標準QEMU起動の追補

## 事前登録

- 起点: `dc68c12`。標準run-qemuはRAUC slotとDTのbootloader情報を作らず、S99の照合失敗から再起動する。
- 変更: root A/Bに対応するcmdlineとDTの情報を渡す。専用RAUC harnessの既存trial値は保つ。同じslot指定は重複させず、矛盾する指定は拒否する。
- データ起動のhealth受入は旧commit stubをRAUC mark-goodと下限処理の成功へ置き換える。実RAUCの確定自体は前回05の範囲で、この受入のstubはhealth gateだけを分離する。
- 採否: 標準test-boot.shとtest-ab.shを各1回実行し、各々の初期化・再起動でloginに到達し、終了値0になる。構築可否の確認であり性能比較には使わない。
- 条件: 前回05と同じwarm SDK、dev image、kernel、製品imageを使う。製品S99は変更しない。QEMU同時1本、fs-compareなし。
- 出力: `output/rauc-standard-qemu-A-01`と`output/rauc-standard-qemu-B-01`。元imageは変更せず、harnessの複製だけを使う。

```sh
MSD_DEV_IMAGE=msd-dev:work-rauc docker/msd-dev env \
  OUTPUT_DIR=/work/output-rauc-backend QEMU_BOOT_TIMEOUT=1800 \
  QEMU_LOG_DIR=/work/output/rauc-standard-qemu-A-01 \
  board/cardputerzero/qemu/test-boot.sh
MSD_DEV_IMAGE=msd-dev:work-rauc docker/msd-dev env \
  OUTPUT_DIR=/work/output-rauc-backend QEMU_BOOT_TIMEOUT=1800 \
  QEMU_LOG_DIR=/work/output/rauc-standard-qemu-B-01 \
  board/cardputerzero/qemu/test-ab.sh
```

## 制約と未確認

この記録のQEMU試行時点では、S99が照合失敗から無条件に再起動し、同じ入力でloopを作る危険があった。
後続の修正では照合失敗時にtrybootだけをhelperと同じ方法で読み、確実に1のときだけ再起動する方針へ変更した。0・読取り不能・不正値では英語のerrorを出し、何も書かず非0で終わる。その起動ではmark-good・raise・reconcileを行わない。
この変更はhost試験で検査した。QEMUは再実行していない。以下のQEMU原票は変更前のS99を含むSDKの結果として保持する。
製品configはboot partition 2/3からA/B用cmdlineを選び、各fileには対応するrauc.slotがある。ただしfirmwareが実機DTへpartitionとtrybootを渡す動作は、このQEMUでは確認できない。実firmwareのtryboot・fallbackとLCDの表示も未確認である。

## 結果

最終の実VMは`6dc55ed`のlauncherとharnessを使った。製品imageは前回05で構築した`a28836c`のSDKで、製品S99は変えていない。以後の`c8b0e98`はYoctoのhost試験用fixtureだけの変更である。

|標準試験|初期化からloginまで|再起動からloginまで|終了値|
|---|---:|---:|---:|
|test-boot.sh / A-02|419秒|52秒|0|
|test-ab.sh / B-02|375秒|51秒|0|

4回ともQMP quit成功、returncode=0、reaped=true、fallbackなしだった。照合失敗の出力はない。初回A-01の2回と、中断したB-01の1回も含む7原票を、元のprocess JSONとbyte単位で照合して保存した。
[原票の索引とserialのhash](2026-11-29-rauc-standard-qemu/receipt.json)に、cmdlineと起動物のhashも収める。秒数は機能確認の経過時間であり、性能差の根拠にはしない。

### harnessの版とserial logの取得先

初回A-01/B-01は、各processの実行時点のscriptの写しやhashを保存していない。そのためharnessのcommit版は未確認とし、索引の各recordに明記した。cmdlineが一致しても、後のcommitと同じ版だったとは扱わない。最終A-02/B-02のharness版は各recordに`6dc55ed`の完全なSHAを記録した。

serial全文7件は合計253,462 bytesで、kernelとprogressの出力が多い。このため必要行の抜粋をUTF-8 textで保存した。
[A-02の初期化logの抜粋](2026-11-29-rauc-standard-qemu/A-02-serial-mmcblk0p5-fresh.excerpt.txt)のほか、各recordの`serial_excerpt`から対応するfileを取得できる。
全文はGitに収録していないが、7件すべて元fileのSHA-256が既存の`serial_sha256`と一致することを確認した。保存した抜粋のhashは`serial_excerpt_sha256`である。

抜粋には照合材料のcmdline・root mount・起動物のhash、readyとloginへの到達行、全文の秘密情報検査の結果を含む。行番号は全文をCR/LFで区切ったときの番号で、抜粋は行末のCRと空白を除いてLFへ統一した。既存の全文hashは変えていない。
B-01は中断前にloginへ到達していない。三者照合helperの成功出力そのものは採取していないため未確認であり、照合失敗の行が全文で0件だったことと区別する。

## 呼出し元とhost試験

直接参照する41fileを調べ、うち36fileにlauncherの呼出しがあった。残り5fileは入力hashや履歴用の写し、検査用文字列の参照だけだった。
[一覧](2026-11-29-rauc-standard-qemu/callers.json)には標準の3 wrapperとYoctoのrun-allも加えた。全fileのshell/Python構文を確認した。

標準CIの19 suiteに加え、Yocto、dm-verity、PQC、release-signing-qemu、write-inventory、zram、boottime、E1、storage-option、firmware-configの10 suiteを実行し、全29 suiteが成功した。
主な結果はqemu-boot 26件、qemu-acceptance 12件、fs-compare-v2 88件、Yocto 13件である。fs-compareはhost試験だけで、実験は始めていない。
各実験を実VMで再実行したわけではない。個別suiteがない呼出し元は構文と共通launcherのhost試験で確認した。実VMの対象は上表の標準A/Bだけである。

最初の修正後、fs-compareとYoctoの模擬DTBが不正形式だったためCIが失敗した。Yoctoの全条件用fixtureにも同じ修正が必要で、最終実行で解消した。
追加suiteの一部にはrun.shがなく、最初の呼出しは127になった。環境を確認し、既存のPython入口で実行した。新しいrunnerは追加していない。

旧commandの検索ではopenssl-cnf/guest.sh、openssl-features/guest.sh、release-signing-qemu/guest.sh、S97zz-s10testに旧tar writerの呼出しが残った。これらは過去の実験用で、現行RAUC imageの受入には使えない。本件では移植や削除をせず、履歴の記録も変えていない。
tests/rauc-backendの旧commit文字列と、qemu-acceptanceの旧成功markerは、旧経路を使わないことを確かめる負試験である。

## 実機経路の静的な照合

製品boot FATをmtypeで読み、config.txtとA/Bのcmdlineがrepoのsourceと一致することを確認した。boot partition 2はA、3はBのcmdlineを選び、それぞれrauc.slot=A/Bを持つ。
[firmwareの一次資料](https://github.com/raspberrypi/documentation/blob/c6a64966af136da21a1e55551c5a395cb6987fce/documentation/asciidoc/computers/configuration/reference.adoc#L1015-L1052)は、chosen/bootloaderのpartitionとtrybootを規定する。
ただし、この固定firmwareがCM0実機で両propertyを期待どおり渡すことは実測していない。実機での値の取得が別途必要であり、QEMUの成功をその代わりにはしない。

## 追加Review後の再試行の事前登録

初回Aは初期化420秒・再起動52秒でloginに到達した。Bの初期化中に追加Reviewを受けたため、SIGTERMで中断し、後始末を確認してからlauncherを直した。Bの結果は採用しない。
`36491fb`は非RAUCのroot deviceを維持し、`2770015`は一時DTBを出力先の外へ移す。標準harnessは専用の一時directoryを所有し、QEMU終了後にDTBも回収する。
`ab3bd4b`は模擬QEMUのDTBを有効な形式へ直し、`6dc55ed`はRAM logへ送られるstubの文字列ではなく、serialへ出るS99の確定成功行をhealthの条件にする。
これらの変更後、同じSDKでA/Bを直列に再実行する。出力先は末尾を`A-02`と`B-02`にする。採否とQEMU同時1本の条件は同じで、fs-compareの実験は行わない。
