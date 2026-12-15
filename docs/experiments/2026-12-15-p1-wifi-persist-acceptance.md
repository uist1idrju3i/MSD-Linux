# P1段階3の残る受入れ

[実験の一覧へ戻る](README.md)

## 目的と事前の条件

基準は`83bac2af52536be011f2c3f976b82c4855869320`。
製品の有線待機方式は変えず、保存profileの復元・故障停止・非保存操作を検査する。
両方を接続する将来の方式は別の変更とし、試験の`expect_wired_ready`関数を差替え箇所にする。
当初は製品sourceを変えず、warmの製品imageを使った。
途中で制御socket準備の競合が見つかり、利用者の承認後に修正imageへ切り替えた。

WPA2とSAEの保存・再起動・復元・削除を各1回再実行する。
保存profileがある状態で、有線ready起動と切断後の復元、手動disconnect後の非再接続を検査する。
firewall検査失敗とmonitor killは別の起動で検査し、supplicantとdhcpcdが止まることを条件にする。
USB切断はguestのauthorizedを使い、使えない場合だけdriver unbind/bindで代える。
QEMUのdevice_delは過去にabortしたため使わない。carrierだけの喪失は今回も対象外。

保存の中断はtemp作成、部分write、file fsync、rename、directory fsync、syncfsの6境界で行う。
初回保存と上書きを各境界1回ずつ止め、各回を再起動する。
これは構築・正当性の検査で、性能比較には使わない。
試験専用の共有libraryは写したS45のrestoreから管理processにだけ読み込ませる。
各境界でwriterを止め、progressが4秒間に3回以上出ることを確かめてからQMP quitする。
guestのshutdownや追加syncは行わない。このVM停止を実機の電源断とは扱わない。
旧内容または完全な新内容だけを認め、初回保存だけは未保存も認める。
内容の全byteを試験専用checkerで比較し、秘密を表示しない。
復元時のRAM profileの有無も検査する。

全partitionのsector counterを使い、既知のwriteで校正する。
保存と削除は操作の区間と、その後40秒を分ける。
非保存操作、確認拒否、loader・自動接続、idleはwrite増分0を採用条件にする。
強制停止では未完了のprogress区間を記録し、操作完了後とは扱わない。
patch適用検査に成功した後でだけQEMUを起動する。
失敗した試行は理由と生logを残し、新しい出力先で再試行する。

## 実行

以下は83bac2aで実行した最初の試行の記録である。修正後の結果は後段に分ける。

### 成功した試行

- `output/p1-persist-qemu-04`：WPA2とSAEの保存・再起動・解錠・自動接続・削除が成功した。
  保存のprogress区間はWPA2が880 sectors、SAEが608 sectors、削除はどちらも472 sectors。
  各操作後40秒、確認拒否、loaderと自動接続の増分は0だった。
- `output/p1-persist-runtime-01`：seed、wired、firewall、monitor、ordinaryの5回が終了0。
  有線ready時は待機し、USB論理切断後にWi-Fiへ復帰した。disconnect後は再接続しなかった。
  USBの切断はすべてauthorizedを使った。firewall検査の失敗とmonitor killではdaemonの停止を確認した。
  status、retry、disconnect、connect、保存拒否、削除拒否、再connect、plain forgetは各0、
  idleの40秒と有線・故障試験全体も増分0だった。
- `output/p1-persist-cuts-02`：上書きのtemp、部分write、file fsyncの停止と再起動に成功した。
  3回とも完全なOLDだけを採用し、loaderの増分は0だった。
  rename後の停止も成功したが、その再起動は次の理由で失敗した。

### 失敗した試行

1. `output/p1-persist-accept-host-01.log`：83試験中、
   `test_address_notification_before_link_is_not_ready`が期待したaddress failureではなく
   `Control unavailable`を返した。原因は未確定。
   単独の再試験は1試験成功。最終sourceの再試験02は83試験成功、49.085秒だった。
2. `output/p1-persist-cuts-01/replace-temp-cut`：境界へ到達せず失敗した。
   製品はopenat64を呼ぶが、最初の試験用libraryにはopenatしかなかった。
   openat64のhookを追加し、PTY helperの出力を逐次flushするよう直した。
   試行02では境界の到達と、停止中のprogressを確認できた。
   修正前の試験sourceは`output/p1-persist-inputs-01`に保全した。
3. `output/p1-persist-cuts-02/replace-rename-verify`：fileの全byte照合は
   `PERSIST_ADOPTED=OLD`だったが、起動時のrestoreが`Control unavailable`になり、
   RAM profileがpresentであるという検査に失敗した。
   bootには`Saved Wi-Fi unavailable; remaining offline.`もある。
   部分fileの採用を示す結果ではないが、自動復元の成功とも扱えない。
   rename以前の3境界では同じ復元検査が成功しており、原因は未確定である。

この時点では試行02をrenameの再起動で停止し、残りの境界は実行しなかった。
出力先を保全し、利用者の承認を受けて次の修正と再試験を行った。

## 制御socketの競合と修正

修正commitは`6522ccd30ac8ae8ee1c35d5ff07618113605961e`。
修正前のserverはumask 077を継承してbindするため、制御socketは0700で作られ、
後続のchmodで0600になる。clientがその間にlstatすると、厳格な0600検査が失敗し、
RESTOREやCONNECTのrequestを送る前に`Control unavailable`で終了する。

`admin_bind`でbindの間だけumaskを0177とし、作成時から0600にした。
成功時も失敗時も元のumaskとerrnoを戻す。clientのmode検査は変えていない。
native試験ではchmod前の0600、既存pathと無効fdでの失敗、umaskの復元を検査する。
既存のprelink host試験にもbind直後の150 ms停止とmode採取を加え、
0600のまま本来のaddress failureへ進むことを確認した。

### 原因を確認した負の対照

hostの`output/p1-socket-negative-03`ではbind時のumaskだけを旧方式へ戻したsourceを使い、
同じprelink試験で0700を採取した。結果は`Control unavailable`となり、
SELECT_NETWORKは一度も送られなかった。1試験は3.999秒で成功した。
負の対照01と02も障害自体は再現したが、後処理の停止要求が届かず、
`manager did not stop`で失敗した。いずれも記録を残し、
03ではlistenの開始を待ってから後処理するようにした。

QEMUの`output/p1-socket-qemu-negative-01`では試行02に残る83bac2aの実バイナリを使い、
bindからchmodまでを試験hookで1.5秒止めた。
S45のrestore失敗直後のRAM診断は、次を採取した。

```text
socket 0:0 700 /run/msd-network/admin/control
MANAGER_PID=473
MANAGER_ALIVE=yes
MANAGER_FOUND=yes
```

この試行では完全なOLD fileが存在するのにrestoreが失敗した。
この対照の原因はmanagerの不在ではなく作成直後の0700をclientが拒否する競合である。
負の対照のVM受入れ終了1とSIGTERMによる後処理は予期した結果であり、
外側の再現検査は`QEMU_SOCKET_RACE_REPRODUCED=PASS`で終了0だった。

ただし、最初のhost失敗1回と試行02には当時のsocket属性がない。
同じ障害を起こす経路はhostとQEMUで再現したが、過去の2件も同じ原因だったかは未確定である。
過去の原因を確認できたものとして書き換えない。

### 試験専用の失敗時診断

`persist-diagnostic.sh`を写したrootfsのS45だけから呼び、
失敗直後のsocket・directory・lockの所有者とmode、Unix socket一覧、
managerのPID・生存・statusを`/run/hwsim/restore-failure`へ保存する。
argvやenvironmentは採取しない。通常の製品S45には追加していない。
存在する0700のsocketと既知の試験processを使う単独probeも
`PERSIST_RAM_DIAGNOSTIC_PROBE=PASS`だった。

## 修正imageでの再試験

warmの製品buildでmsd-network-reconfigureとimage生成を行った。
製品バイナリのSHA-256は
`687ad0db33d759cfa7e3f9bb4f25489ee42d44a493b189b37d8dbd9e25fd545c`。
実行開始時のHEADは83bac2aだったが、metadata内のsource hashは上記修正commitの内容と一致する。
試験source、入力、imageと実行順はmetadataと証拠archiveで照合する。

```sh
docker/msd-dev make -C output-kernel-hardening-product msd-network-reconfigure
docker/msd-dev make -C output-kernel-hardening-product -j2
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- python3 tests/msd-network/persist_accept_qemu.py --suite cuts --stages rename temp write file-fsync directory-fsync syncfs --build output-kernel-hardening-product --prepared output/p1-dhcp-fixture-02 --seed output/p1-tcp-qemu-02/disk.img --out output/p1-persist-cuts-03
```

同じbuild・prepared・seed引数で、runtime suiteは`output/p1-persist-runtime-02`、
既存の`persist_qemu.py`は`output/p1-persist-qemu-05`へ出力した。
すべてpatch適用の事前検査を通した後で起動した。
各条件は機能の採否を調べる1回の試験で、時間の比較や耐久性の統計には使わない。

hostの最終試験04は83試験が53.330秒で成功した。
cross-buildとimage生成も終了0。修正後のWPA2/SAE保存・復元は4回とも成功し、
保存・削除のprogress区間と終了後40秒の値は最初の試行と同じだった。
runtime試行02も5回すべて成功し、個別の非保存操作、有線・故障試験全体とidleは増分0だった。

renameを先に実行した試行03では、上書きの6境界すべてで停止・再起動・RAM復元に成功した。
失敗時のRAM診断も付けたままで、renameの再起動は`RESTORE_DIAGNOSTIC=NONE`だった。
初回保存の6境界も停止・再起動に成功した。
seedを含む25起動すべてが終了0で、失敗時診断はすべて`RESTORE_DIAGNOSTIC=NONE`だった。

### 各境界の結果

試行03の結果を示す。progress欄は操作開始から停止直前までのguest親block counterの増分で、
単位は512-byte sectors。OLDとNEWは106 bytes全体が期待値と一致したものだけを指す。
NEWには試験専用の異なるpasswordを使い、AP接続成功ではなく完全一致とRAMへの採用を判定した。
通常の自動接続は前記のWPA2/SAE試験で別に確認した。

| 境界 | 上書きの採用 | 上書きprogress | 初回の採用 | 初回progress | 再起動後のloader増分 |
|---|---|---:|---|---:|---:|
| temp作成直後 | OLD | 0 | ABSENT | 272 | 0 |
| 部分write後 | OLD | 0 | ABSENT | 272 | 0 |
| file fsync後 | OLD | 136 | ABSENT | 408 | 0 |
| rename後 | OLD | 136 | ABSENT | 536 | 0 |
| directory fsync後 | NEW | 272 | ABSENT | 136 | 0 |
| syncfs後 | NEW | 608 | NEW | 880 | 0 |

12条件ともpartial・mixed・未知のprofileを採用せず、RAMの有無も一致した。
強制停止の操作は完了していないため、「操作後40秒」の値はなく、0とは記録しない。
表のloader増分0は再起動後にmountと試験用calibrationを済ませてからの読込み区間であり、
強制停止後のfile system回復を含む起動全体のwrite 0を意味しない。
初回は未保存も許容する条件であり、directory fsync後のABSENTを耐久性の成功例とは扱わない。

## 判定と残る確認

このimageで依頼されたhostとQEMUの受入れは成功した。
有線ready時の期待値は`expect_wired_ready`へ分離し、今回はmainの待機方式だけを試した。
有線とWi-Fiを同時接続してmetricで選ぶ将来の変更は、別PRとして残す。

未確認は過去2件の一過性失敗の同一原因かどうか、carrierだけの喪失、
実機のAP・SD・FTL・物理電源断・省電力・LCDと実画面である。
QEMUのQMP quit、guest block counterとTTYのprogress検査を、これらの証拠とは扱わない。
CIはpush後のHEADを指定して確認し、完了報告に結果を記す。

## CSVと証拠の取得

[CSV](2026-12-15-p1-wifi-persist-acceptance.csv)の初回分は68行で、失敗・負の対照・欠損も区別して残した。
後記のReview修正後の追試12行を追記し、現在は80行である。
[証拠archive](2026-12-15-p1-wifi-persist-acceptance-evidence.tar.gz)には
WPA2/SAE試行04〜05、runtime試行01〜02、cuts試行01〜03、hostの失敗と再試験、
負の対照01〜03、QEMU負の対照、診断probe、試験sourceと新旧バイナリを収録した。
disk imageそのものは含まない。seedとimageはmetadataのhashで識別する。

```text
PERSIST_ACCEPT_EVIDENCE_MATCH files=341 rows=68
SHA-256 252e916d5d8add8bd57f0f5fca680fb622ca05961bcac25797c46272efb03b04
```

archiveを展開すると、本文に記した`output/`以下の相対pathで生logを取得できる。
`manifest.json`は収録341 fileのSHA-256を持ち、pack後に全fileを読み直して照合した。
集計のsourceは`output/p1-persist-accept-report.py`。
VMを再実行せずに、metadata・guest log・生counterからCSVを再生成する。
生成物が既存なら上書きせず終了するため、再集計では出力定数を別の名前に変えた写しを使う。
元の失敗logや既存archiveは削除していない。

納品CSVは`git diff --check`でCRLFを検出したため、生成後にLFへ正規化した。
archive内は初回のCSV原本を保全し、改行を除く全列・全行の一致を確認した。

## Review修正後の追試

### 計画

対象は`48d5206964b74b293409efb890e9f54fe77a33ca`。
`msd-network-dirclean`と`msd-network-patch`を実行し、local patch検査の後に製品imageを再生成する。
他のpackageは既存のbuild出力を使う。性能比較ではない。
既存と同じprepared fixtureと再利用可能な試験専用seedを使い、
WPA2・SAEの保存と復元、runtimeのwired・firewall・monitor・ordinaryを各1回確認する。
合否は既存runnerの終了0と完了markerで判定し、保存・削除後40秒、
非保存操作ごと、loader・自動接続・idleのguest block counter増分0を要求する。
特にordinaryではmanagerを起動し得るdisconnectとforgetも個別に確認する。
既知のcalibration書込みでcounterが増えることも既存runnerが検査する。
試行は`output/p1-persist-qemu-06`と`output/p1-persist-runtime-03`へ分け、
失敗・中止も新しい試行番号で残す。QEMUの値を実SD・FTL・実電源断の証拠とは扱わない。

### 再構築と条件

以下はすべて終了0だった。`msd-network`にはlocal patchはなく、
共通検査は他の対象packageの適用済みpatchをmanifestと照合した。

```sh
docker/msd-dev make -C output-kernel-hardening-product msd-network-dirclean
docker/msd-dev make -C output-kernel-hardening-product msd-network-patch
docker/msd-dev python3 -c 'import sys; from pathlib import Path; sys.path.insert(0,"tests/msd-network"); import qemu; qemu.require_local_patches(Path("output-kernel-hardening-product").resolve()); print("LOCAL_PATCH_PREFLIGHT=PASS")'
docker/msd-dev make -C output-kernel-hardening-product -j2
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- python3 tests/msd-network/persist_qemu.py --build output-kernel-hardening-product --prepared output/p1-dhcp-fixture-02 --seed output/p1-tcp-qemu-02/disk.img --out output/p1-persist-qemu-06
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- python3 tests/msd-network/persist_accept_qemu.py --suite runtime --build output-kernel-hardening-product --prepared output/p1-dhcp-fixture-02 --seed output/p1-tcp-qemu-02/disk.img --out output/p1-persist-runtime-03
```

出力先は`output-kernel-hardening-product`。packageはdircleanから再構築し、
kernelなどの他の出力とccacheは既存のwarm状態を使った。
Linux hostは7.0.0-48-generic、guest kernelは6.18.64-v8、
Buildrootは2026.11、GCCはBootlin 2026.08-1の15.3.0、QEMUは開発用image内の11.1.3。
開発用image IDは`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`だった。
binary・sourceとimageのhashを示す。QEMUとkernelの値は起動logでも確認した。

```text
run-qemu: sha256 d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36  /usr/local/bin/qemu-system-aarch64
kernel Image: be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19
rootfs.squashfs: 5767719a91dac691347a41549d6f0caed44926ff4a480d81522f71bf63183a3e
msd-wifi: 6efd1680f9a47935780cbedeee907180df319ae041d942e3866afbb41bd4d4af
wifi.c: a0528846cd19f6d3fa64d910fc3ad49c3ddcaf879c70586729133cb559a23cb3
```

同期後のpackage sourceは元の`wifi.c`と同じhashだった。
製品targetと各試験rootfsの`msd-wifi`も同じhashだった。
既存のsort listが存在しないmoduleを指定する`Cannot stat sortlist entry`警告は残った。
前回のbuild logにも同じ警告があり、kernel版は一致している。
例示された`xor-neon.ko.xz`については`CONFIG_XOR_BLOCKS=y`でbuilt-inだった。
sortの優先度を適用できないという警告であり、今回shared build設定は変更していない。

### 結果と書込み

WPA2・SAEの4起動、runtimeのseedを含む5起動はいずれも終了0。
新しいQEMUの失敗・中止試行はなかった。各条件1回の機能確認であり、
所要秒から性能や耐久性の結論は出さない。

| 試験 | 終了状態 | 所要秒 | progress増分（sectors） | 操作後40秒の増分 |
|---|---:|---:|---:|---:|
| WPA2 save | 0 | 143 | 1152 | 0 |
| WPA2 restore | 0 | 172 | 対象外 | 0 |
| WPA2 delete | 0 | restore内 | 472 | 0 |
| SAE save | 0 | 147 | 608 | 0 |
| SAE restore | 0 | 173 | 対象外 | 0 |
| SAE delete | 0 | restore内 | 472 | 0 |
| runtime seed | 0 | 144 | 880 | 0 |

単位はguest親block counterの512-byte sectorsで、全partitionのcounterも比較した。
WPA2・SAEとも確認拒否、起動時loaderと自動接続の増分は0だった。
保存中のWPA2増分1152は前回の880と異なるが、操作後の増分は0だった。

| runtime | 終了状態 | 所要秒 | 非保存操作と試験全体の増分 |
|---|---:|---:|---:|
| wired | 0 | 182 | 0 |
| firewall | 0 | 129 | 0 |
| monitor | 0 | 128 | 0 |
| ordinary | 0 | 168 | 各操作0、idle 40秒も0 |

有線ready時の待機、USB論理切断後の復帰、手動停止後の非再接続、
firewallとmonitorのgateを既存の待機方式のまま確認した。
ordinaryのstatus・retry・disconnect・connect・保存拒否・削除拒否・
再connect・plain forgetは、それぞれ増分0だった。

通常のordinaryでは起動時restoreがmanagerを既に起動しているため、
manager不在からの起動も別の1起動で補った。
追試用driver`output/pr380_manager_start_qemu.py`は既存runnerと
runtime試行03の保存済みdiskを使い、ordinaryの後にmanagerを終了させる。
socketが消えたことを待ってからdisconnectを実行し、socketの再作成とRAM profile不在を確認する。
forgetでも同じ手順を繰り返し、操作の前後と最後の40秒idleでcounterを比較した。
変更したguest scriptは試験用のコピーだけで、製品imageと追跡中のrunnerには入れていない。

```sh
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- python3 output/pr380_manager_start_qemu.py
```

```text
PERSIST_ACCEPT_QEMU name=ordinary-manager-start status=0 seconds=213
PERSIST_OPERATION_WRITES=disconnect-manager-start:0
PERSIST_OPERATION_WRITES=forget-manager-start:0
PERSIST_MANAGER_START_IDLE_WRITES=0
PERSIST_MANAGER_COLD_START=PASS
```

この1起動も終了0で、manager起動のための永続書込みは観測されなかった。
強制停止の全境界は今回の対象外であり、再実行していない。
実機・SD・FTL・物理電源断・LCDは引き続き未確認である。

### 追試の証拠

[追加archive](2026-12-15-p1-wifi-persist-review-evidence.tar.gz)に
今回の生log・metadata・入力source・実行binary・driver・集計器と、追記後のCSVを収録した。
旧archiveは変更していない。`manifest.json`の全75 fileをpack後に読み直して照合した。
集計器は`output/pr380_review_report.py`で、初回の68行を変更せず12行を追記した。
同じCSVへ再度追記しようとすると停止する。

```text
LOCAL_PATCH_PREFLIGHT=PASS
REVIEW_EVIDENCE_MATCH files=75 added_rows=12 total_rows=80
REVIEW_ARCHIVE_SHA256=2daabc732b9c56b5bd74b793dd9cac6302ccce19dab9439668f23d55283c090a
```
