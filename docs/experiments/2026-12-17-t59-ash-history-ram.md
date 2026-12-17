# task 59: ash historyを同じboot中だけRAMに残す

- 状態: 実装・QEMU受入れ済み、実機未確認
- 日付: 2026-12-17
- 関連: [以前のHOME監査](2026-12-17-t59-home-write-audit.md)、[書込み台帳](../design/write-policy.md)

## 目的と採否の基準

BusyBoxは変更せず、login profileがUID別のRAM fileをHISTFILEとしてexportする。
unsafe時は空文字をexportし、HOMEへのfallbackを抑える。既存の/dataのfileは削除しない。
基準は通常のlogin・idle・command substitution・継承するnon-login sh・sudo sh・logoutの
p7とdm-0の増分0、同じboot内の履歴保持、再起動後の消失である。
空HISTFILEの対話shellもfileを作らず増分0とする。
環境を消したmuromiのshellは対象外であり、1件を負の対照として測る。

fresh imageを5件使い、各diskを再起動する。機能の採否であり性能差の結論には使わない。
毎秒observerは/runへだけ保存し、後で回収する。意図的な永続historyを計測器の正の対照にする。
失敗も別runとして残し、成功件数へ混ぜない。

## 製品の変更と安全性

`S05msd-ash-history`がrootで/runのtmpfsを確かめ、root所有0755の共通dir下に
passwdのUID別dirを作る。新規dirだけを0700で作成してそのUIDへchownし、既存pathは修復しない。
他UIDは共通dirへentryを作成・置換できない。profileも共通dir、UID別dirの所有者・modeと
非symlinkを再検査し、historyが既存なら通常file・同じUID・0600を要求する。
/runがtmpfsでない、検査に失敗する、共通dir配下に別mountがある場合は空HISTFILEのままとする。
dirがない場合はprofileでも安全なmkdirを試すが、権限がなければ無保存とする。
boot後に追加したUID等も、安全なdirがなければ永続HOMEへはfallbackしない。

root initとprofileはRAMだけへ書く。既存の/dataの履歴を移動・削除・読取りしない。
製品fstabは/runを`tmpfs mode=0755,nosuid,nodev`とし、QEMUでもmount情報を採取する。
/runにはnoexecを付けていないが、historyは実行せずdataとして読み書きするため、
noexecの有無はRAM保存の成立条件ではない。script本体はROのrootfsに置く。

BusyBoxのashはprofileの後、HISTFILEが未設定の場合だけHOMEから既定名を作る。
空文字は設定済みとして扱い、libbbのhistory保存側も空のfilenameを無保存として扱う。
そこでunsafe時はunsetせず空文字をexportする。HISTFILESIZEは変更しない。
SAVE_ON_EXITのままなので、複数sessionの履歴を常時合流する保証はなく、
同じUIDの終了済みsessionから次のsessionへ読めることを受入れ条件とする。

## 条件

| 項目 | 値 |
|---|---|
| 基準 | origin/mainの`590b0442a194461df9a558fa7e0656c71aeece9c`から新branch |
| host kernel | Linux 7.0.0-48-generic |
| QEMU | 11.1.3、raspi3ap、512 MiB、TCG |
| QEMU SHA-256 | `d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36` |
| 開発image | `sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743` |
| Buildroot / GCC / kernel | 2026.11 / Bootlin 2026.08-1 GCC 15.3.0 / Linux 6.18.64 |
| squashfs tool | mksquashfs 4.7.5 |
| build tree | `output-kernel-hardening-product`の既存生成物を使用。full build・reconfigureはしない |
| 変更した写し | 今回のoverlay 3 file、現在sourceからcross compileしたauth・unlock・boot。authは既存fixtureの時刻診断だけ追加。全rootfs所有者をrootとして再pack |
| 再使用rootfsの版表示 | `e1829f1-dirty`。基準commitのfull imageを再buildしたものではない。入力hashと配置した写しの範囲を根拠とする |
| 元SD image SHA-256 | `f6346a5d13df57f87056b4c7b3313707b17c0a83a9e9b7822512d5bb28a4e25b` |
| 計測器 | 初期化前から1秒周期で/runにcounterを保存。UIへの周期出力はしない。最後にsudoで回収 |
| 単位 | p7・dm-0のsectorは512 bytes。実SDのFTL量ではない |
| 再起動 | 同じdiskのQMP終了・process回収後にQEMUを起動し直す。通常のOS shutdown処理の試験ではない |

### 再現command

run番号と出力先は再使用しない。各runはfreshなsdcard.imgの写しを使い、同じdiskを再起動する。

```sh
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- \
  python3 -u tests/home-write-audit/history_qemu.py \
  --build output-kernel-hardening-product --out output/t59-history-ram-19
docker/msd-dev python3 tests/home-write-audit/run.py
python3 tests/home-write-audit/history_report.py --out output/t59-history-recheck.csv \
  --json-out output/t59-history-recheck.json output/t59-history-ram-{01..18}
```

非rootの展開では所有者の復元に失敗するため、既存のT77と同じBuildrootのfakerootを使う。
source・instrumented squashfs・binaryのhashはrunごとのinputs.jsonとrun-qemuのlogへ保存する。
繰返しの性能比較は行わず、ccacheの効果も評価しない。

## 既知の制限

利用者指定によりBusyBoxは変更せず、全shellに対する強制はしない。
通常loginのexportを継承しない`sudo -u muromi sh`や、HOMEを再指定して環境を消すshellは、
永続HOMEの`.ash_history`へfallbackし得る。試験では
`env -i HOME=/data/home/muromi PATH=/bin:/usr/bin:/sbin:/usr/sbin /bin/sh`を使う。
`env -i sh`だけならHOMEも消えるので、同じfallback条件ではない。
rootの`sudo sh`はenv_resetで値を失うが、HOMEはRO squashfsの/rootであり/dataには保存しない。
HISTFILEの明示的な変更も防がない。残存する永続書込みを通常RAM経路の成功へ混ぜない。

## 結果・失敗・証拠

### 受入れ5件

14〜18を5並行で実行し、各diskでfresh・再起動の両方を完了した。
通常経路のlogin後から診断syncまで、全件でp7=79112、dm-0=12448のままだった。
診断syncでも増えず、RAM observerは保存progress終了からこのsyncまで同じcounterを保った。
その後の環境消去だけを別の永続書込み対照とした。

| run | fresh / 再起動 host秒 | 通常経路の増分 p7 / dm-0 | 環境消去後の増分 p7 / dm-0 | 再起動loginの絶対値 p7 / dm-0 | 再起動idle増分 p7 / dm-0 | 観測sample数 fresh / 再起動 |
|---|---:|---:|---:|---:|---:|---:|
| 14 | 746 / 104 | 0 / 0 | 336 / 336 | 0 / 0 | 0 / 0 | 240 / 35 |
| 15 | 744 / 104 | 0 / 0 | 336 / 336 | 0 / 0 | 0 / 0 | 240 / 36 |
| 16 | 749 / 103 | 0 / 0 | 336 / 336 | 0 / 0 | 0 / 0 | 240 / 35 |
| 17 | 748 / 104 | 0 / 0 | 336 / 336 | 0 / 0 | 0 / 0 | 241 / 36 |
| 18 | 750 / 104 | 0 / 0 | 336 / 336 | 0 / 0 | 0 / 0 | 240 / 36 |

sample数はfreshでは保存progress終了〜診断sync、再起動ではlogin〜40秒idleの範囲。
通常経路はidle・substitution・継承sh・sudo sh・空HISTFILE・logout/loginを含む。
通常の操作後は40秒待ち、診断syncは別に実行した。
集計はphase順序、時刻、counterの逆転、欠測、遅延writeも検査した。
時間はhost負荷とfixture操作を含み、起動性能の比較には使わない。

全5件で次を確認した。

- mountは/runがtmpfs、共通dirはroot所有0755、UID 1000のdirは所有者1000・0700。
  muromiのHISTFILEと子のnon-login shのHISTFILEは`/run/msd-ash-history/1000/history`。
- `sudo /bin/sh`はUID 0・HOME=/root・HISTFILE=/root/.ash_history。
  squashfsの/rootはROで、rootのsubstitutionとexitを含め/dataへ増分を出さなかった。
- `HISTFILE='' /bin/sh`で空文字を確認し、substitution後にexit。
  /data・/root・/tmp・/runの履歴候補一覧は前後で同じで、保存しないコードとも一致した。
  unsafeなmount・所有者・mode等のprofile分岐自体はhost試験で検査した。
- logout後のRAM履歴にsentinelがあり、再login後も保存fileから読めた。
  同じdiskの再起動後はRAM履歴がなく、負の対照で作った/dataの履歴は残った。
- 環境を消しHOMEを/dataへ指定したshellは実際に`.ash_history`を作り、
  40秒後にp7=79448・dm-0=12784となった。各336 sectorsを検出し、診断syncの追加増分は0。

host試験は既存分を含む38件が成功した。profileの安全・空・異常条件に加え、
計測markerと受入れvalidatorも試験した。
受入れ10 bootは全件QMPで終了し、returncode=0、fallbackなし、reap済み。

### 受入れ前の失敗・中断13件

製品の失敗率とは扱わない。全試行を[CSV](2026-12-17-t59-ash-history-ram.csv)と
[JSON](2026-12-17-t59-ash-history-ram.json)へ残し、部分計測も成功件数へ混ぜなかった。

| run | 結果と扱い |
|---|---|
| 01 | rootfs展開で所有者の復元がOperation not permittedとなりQEMU未起動。fakeroot使用へ変更。入力manifestはまだない |
| 02 | 58秒で手動中断。SIGINT=2、測定未完了 |
| 03 | login・idle・substitution・継承shまでは増分0。sudo後にroot promptを`# `と仮定してtimeout。実際は`$ `だった。641秒で終了 |
| 04〜08 | status markerを入力echoから拾う旧fixtureでValueError。06はSIGINT=2も記録。438〜447秒、受入れ未完了 |
| 09〜13 | 79〜80秒で予防中断。sudoのtgetpassがpassword読取り後にTCSAFLUSHするsourceを確認し、子のpromptを待ってからbodyを送るよう修正。実際のcommand消失は未観測 |

markerは入力中に完成形が現れないよう分割し、status行を改行境界で読む。
password前後とexit前後のprompt待ちもhost試験で検査した。
既存のraw logは修正せず、runごとのfixtureの写しを残した。
inputs.jsonのある17件はfixtureのhashと写しが一致した。01の写しは02と同じものを保存した。
失敗・中断12 processもreap済みで、受入れ分と合わせ全22 processを回収した。
失敗分はSIGTERM fallbackがあるため、QMP正常終了の実績へは数えない。

### 証拠の保存

生log・入力hash・診断source・fixtureの版・instrumented squashfs・元image等は
`output/t59-history-evidence-01.tar.gz`へ保存した。展開せず全542 memberのSHA-256をreadback照合した。
diskと元のrun directoryも保持する。JSONのsha256とarchive内の同名logを照合できる。
fixture.pyは各run時点の`tests/home-write-audit/history_qemu.py`の写しである。
archiveのSHA-256は`03c135adbe5c1c3bf29c4bc4c731218a90bd848806f12f37e8c35ec1e530006e`。
追跡する集計CSVはLFへ正規化した。archive内の初回集計CSVとは改行だけが異なり、生logは変更しない。

## 未確認

実SD・FTL、物理電源断、実LCD・内蔵keyboard、長期idle、全toolとoptionは未確認。
full製品imageの再buildも行っていない。画面文言・配置は変えず、見え方は検査していない。
