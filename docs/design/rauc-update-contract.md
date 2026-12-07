# RAUC導入の契約とPR分割

[文書の案内](../README.md) / [調査の入口](../../RESEARCH.md) /
[全optionの採否](../research/component-options/rauc.md) /
[書き込みの台帳](write-policy.md)

## 範囲と状態

利用者が承認したRAUC導入計画を、後続PR②〜⑦の受入条件として固定する。
PR①で固定した契約に観測結果と利用者判断を追記した文書である。
②ではRAUCとhost-rauc、必要なkernel設定、RO設定の配置を実装した。
③ではcustom backend、read-back helper、S99のhealth連携を実装した。通常起動とshutdownからRAUCは呼ばない。
④aではP-256のoffline発行script、dev/releaseのCA配置、dev署名bundleと週次の期限通知を実装した。
④bで公開証明書とproductionのSecretを接続し、release workflowをRAUC署名だけにした。旧版の端末はSD imageを焼き直す。
⑤aで内部版・永続下限・読取り専用boot情報のhelperとhost試験を追加した。
⑤bでローカルbundle用の更新入口を有効にし、RAUCを唯一のwriterとした。
旧msd-update・Ed25519公開鍵・旧version path・tar生成・S99旧経路は撤去した。
S98、S99、初回/data初期化の下限initも接続した。⑥aで公開Release assetのHTTPS入口を追加した。性能・故障注入の行列は⑥bで利用者の確認後に別PRとする。
現在の入口は`msd-rauc-update install <local .raucb | https URL>`である。
入力の制限・同意・通信・中断は[更新入口の契約](rauc-update-entry.md)に従う。
⑤bのdev署名による受入範囲は[writer切替えの記録](../experiments/2026-11-29-rauc-writer-switch.md)を参照する。
固定対象はBuildrootが収録するRAUC 1.15.2である。
既存の[framework比較](../research/alternatives/updates.md)、
[配信比較](../research/alternatives/update-delivery.md)、
[adaptive調査](../research/alternatives/update-delta.md)を根拠として再利用する。
②の検証条件と結果は[Buildroot統合の記録](../experiments/2026-11-28-rauc-buildroot.md)を参照する。
③の新規target buildと、計測用DTBによるA通常・B確定・B通常・health失敗の結果は、[backendの記録](../experiments/2026-11-29-rauc-backend.md)を参照する。
通常起動のS99とget操作はSD書込み増分0 bytesだった。mark-good時のSD合計は349,184 bytesで、既存bootstateは23から22 bytesへ変わり、新規fileはなかった。
これはinstall履歴のない測定用状態の結果であり、以後のinstallがRAUCのstatusやindexを作らないという保証ではない。実firmwareのtryboot・実SD電断・表示は未確認である。
それ以外の計画を、build・QEMU・実機で合格した結果とは扱わない。

## slotとRO設定

| 組 | 親slot・bootname | 子slot | bundle外 |
|---|---|---|---|
| A | `rootfs.0`、`A`、`/dev/mmcblk0p5` | `boot.0`、`parent=rootfs.0`、`/dev/mmcblk0p2` | 共通p1 bootsel、p7 `/data` |
| B | `rootfs.1`、`B`、`/dev/mmcblk0p6` | `boot.1`、`parent=rootfs.1`、`/dev/mmcblk0p3` | 同上 |

四つのslotは`type=raw`とし、完成したFAT boot imageとSquashFS rootfs imageを書き込む。
manifestのimage typeはbootが`raw`、rootfsが`squashfs`。
二つのimageを同じbundleに含め、active group、mount中のslot、容量超過は拒否する。
p1・p7のslot宣言やimage sectionは作らない。p7へのstatus保存まで禁止する意味ではない。

`system.conf`はRO rootの`/usr/lib/rauc/system.conf`に配置した。
③以降のwrapperから`--conf`で固定して読む。可変な`/etc` overlayによるpolicyの隠蔽を避ける。
設定は`bootloader=custom`、`bundle-formats=verity`、
`data-directory=/data/rauc`、`activate-installed=false`、
一時mount点は`mountprefix=/run/rauc`、`[keyring]`は`use-bundle-signing-time=true`、`check-purpose=codesign`として配置した。
利用者が承認した機種識別値は`compatible=msd_cardputerzero`とする。
後でこの値を変えるとbundleの互換性が失われるため、単なる表示名として変更しない。
公開CAは④aのpost-buildで`/usr/lib/rauc/ca.pem`へ配置する。由来は同じdirectoryの`key-origin`へ記録する。
custom backendは`/usr/libexec/msd/rauc-bootloader`に実装した。
非常駐の構成は維持し、通常起動ではRAUCを実行しない。S99がRAUCを呼ぶのは、後述のtryingに一致する試し起動を確定するときだけである。
read-back helperの`rauc info`はこの固定設定を明示し、data-directoryだけをRAMへ上書きする。
`rauc status`はservice=falseでも、`--conf`なしで必須設定modeとなる。
書込み可能な`/data`に`/data/rauc`がなければ、status処理に入る前にこのdirectoryを作る。
後続処理が失敗しても、この作成は取り消されない。`--conf`の明示指定だけが書込みの条件ではない。
一般のRAUC command全体やstatusを無書込みとは扱わない。
③のS99は通常起動ではstatusを呼ばず、このdirectoryも作らない。
backend自身が`/data/rauc`を作るのは、三者照合と条件検査を通過して状態を保存するset操作の中だけである。
一方、RAUCの`status mark-good booted`はstatusの初期化を経由するため、directory作成とRAUC自身のstatus保存を伴い得る。
RAUCの初期化によるwriteと、backend単体のget操作・拒否したset操作のwrite 0を混同しない。利用者の手動statusも無書込みではない。
rootfsの`bootname`に対応してkernel cmdlineへ`rauc.slot=A`又は`rauc.slot=B`を渡す。
cmdline、firmwareのDT情報、実際にmountしたroot partitionを照合し、
不一致・欠落・曖昧な場合は永続書込みとactivateの前に拒否する。
`--override-boot-slot`を製品経路へ公開しない。

### 起動時の照合失敗

`S99msd-health`で`msd-boot-info`が失敗した場合、`/proc/device-tree/chosen/bootloader/tryboot`だけを別に読む。
helperと同じ`read_be32`で4-byteのbig-endian整数として解釈し、値が確実に1のときだけ試し起動と判定する。
この場合は再起動し、one-shotのtrybootを終えてfirmwareの確定済みslotへ戻る経路を使う。
0、欠損、読取り失敗、不正値の場合は再起動せず、英語のerrorをconsoleへ出して非0で終わる。
どちらの場合もRAMのdirectory・lock・logを作る前に終了し、mark-good・raise・reconcileを行わず、永続状態も書き換えない。
照合成功後の`fail()`も検証済みのtryboot=1の場合だけ再起動する。同じ照合を使う更新の入口は引き続き拒否する。

## install・試し起動・確定

1. 利用者の同意後、RO設定・slot照合・空き容量・対象版を検査する。
   bundleのCMS署名、chain、compatibleの検査が失敗した場合、p1・全slot・`/data`のwriteを0にする。
   download buffer、検査log、lockはRAMに置く。
2. RAUC標準の入力検証とwriterを使い、inactiveのbootとrootfsを更新する。
   `adaptive=block-hash-index`を両imageに指定する。
   verityが保護するのは取得したbundleであり、installed rootのdm-verity policyとは別である。
   installed-root dm-verityの設計・変更は本計画の範囲外とする。
3. 両imageのwriteと同期の完了後、書いた長さの全体を再読取りし、
   署名されたmanifestのsize・SHA-256と照合する。
   RAUCのinstall成功だけでactivateせず、一方だけの成功・read-back不一致では試し起動しない。
4. その後の明示的なactivateで`set-primary`を呼び、候補を`trying`として保存する。
   これを確定済みprimaryへの昇格としない。
   firmwareの一回限りのtryboot要求と、p1の確定書換えを分離する。
5. 新slotの`S99msd-health`成功後にだけ`rauc --conf=/usr/lib/rauc/system.conf status mark-good booted`を実行し、
   backendの`set-state <A/B> good`を通じてp1の`autoboot.txt`を書き換え、確定する。
   health失敗、slot照合失敗、状態保存失敗を成功へ読み替えない。

### custom backendの責務

| 呼出し | 契約 |
|---|---|
| `get-primary` | 確定済みprimaryのbootnameを返す。p1・slot・`/data`へのwrite、修復、mkdir、log保存を行わない |
| `get-state <A/B>` | `good`又は`bad`を返す。判定不能は非0終了とし、読取りのついでに修復しない |
| `set-primary <A/B>` | `trying`だけを保存する。p1の確定primaryを変更せず、両imageのread-backを前提条件にする |
| `set-state <A/B> bad` | 認証済み更新中又は明示した失敗処理で候補の不良を保存する。旧primaryを無条件に書き換えない |
| `set-state <A/B> good` | health済みの試し起動に限り確定する。通常起動で毎回同じ状態を書き直さない |
| `get-current` | cmdline識別を使うため通常は不要。追加するなら同じ三者照合を守り、書込みは禁止する |
| `get-pending` | S99用の読取り専用command。tryingが起動中slotと一致し、三者照合とtryboot=1を満たすときだけA/Bを返す。該当なしはstdout空・終了0、状態破損や照合異常は非0。p1をmountせず、mkdir・修復・永続writeも行わない |

RAUC 1.15.2の`src/bootloaders/custom.c`に合わせ、getのstdoutはA/B又はgood/badだけ、setの成否は終了値で伝える。
installは対象へのwrite前に`set-state bad`を呼ぶ。mark-goodは`set-state good`、mark-activeは`set-primary`になる。
cmdlineの識別で足りるため`get-current`は実装していない。

#### primaryとbootstate

確定primaryの真実はp1の`autoboot.txt`の既定boot_partitionだけである。2がA、3がBであり、bootstateにはprimaryを保存しない。
`tryboot_a_b=1`と既定・[tryboot]の2:3又は3:2の組を要求し、不正な内容は拒否する。
backendのmount点はRAM上の`/run/msd-rauc/p1`で、既にmount済みなら拒否する。getではp1をroでmountする。

状態は`/data/rauc/bootstate`に次の3行で置く。tryingはA/B又は空、badはA/Bの重複しない空白区切りである。

```text
format=1
trying=B
bad=
```

同じdirectory内の一時file、fileの`fsync`、`rename`、directoryの`fsync`で保存し、失敗は非0で伝える。
RAUC自身の`central.raucs`とbackendのbootstateは役割を分ける。
primaryは常にgoodとする。非primaryはbadに含まれるかtryingと一致すればbadである。
有効なbootstateで両方に含まれなければgoodとし、確定後の旧primaryをfallback候補として残す。
状態fileが無いか空なら非primaryはbad、壊れた状態fileは非0とする。getで修復しない。

| 操作 | 条件と遷移 |
|---|---|
| `set-primary X` | 三者照合に成功し、Xが起動中でも既定primaryでもなく、autobootの[tryboot]がXを指し、read-back印も有効な場合だけtrying=Xを保存してbadからXを外す。p1は変えない |
| `set-state X bad` | 起動中又は既定primaryのXは拒否する。それ以外はbadへ追加し、trying=Xなら空にする。同じ状態なら保存し直さない |
| `set-state X good` | tryboot=1、起動中=X、trying=X、autobootの[tryboot]=Xと三者照合の成功を要求する。p1の`.new`→file同期→rename→directory同期の後でtryingを空にし、badからXを外す |
| 確定済みXへの通常起動時のgood | 既定primary=Xかつtryboot=0なら、書込みなしで成功する |

FAT上の`autoboot.txt`と`/data`の間に原子性は仮定しない。
p1入替え前の電断では旧primaryが真実であり、p1入替え後・bootstate保存前では新primaryが真実になる。
後者では古いtrying=Xが残ってもget-primary/get-stateは新primaryを優先し、通常起動に修復writeを追加しない。
次のset-primaryはtryingを上書きできる。この電断状態と冪等性はhost testで検査し、実SDの電断検証とは区別する。

#### read-back印とhealth

`/usr/libexec/msd/rauc-readback <A/B> <署名検証済みbundle path>`は、RAUC 1.15.2の`info --output-format=json`からimageのsizeとchecksumを読む。
JSONの`images`配列のclass名は`boot`と`rootfs`であり、system.confのslot名`boot.N`／`rootfs.N`ではない。
jqは使わずawkで解析する。三者照合とinactive判定の後、Aならp2/p5、Bならp3/p6の先頭から宣言size分を読み、長さとSHA-256の両方を照合する。
両方の一致時だけ、RAM上の`/run/msd-rauc/readback-ok-X`を一時file→renameで作る。

```text
format=1
slot=B
```

backendは通常file・非symlink・この2行と対象slotの一致を検査する。helperは異常時に古い印も消す。
明示したconfはinfoのAUTO設定modeより優先され、REQUIREDの初期化を行う。
手順3では、これによる永続directoryの作成を避けるため、infoに`--confopt="system:data-directory=$WORK_DIR/rauc"`を追加した。
固定confのkeyring等は変えず、この呼出しのdata-directoryだけをRAM上の作業directoryへ変える。fake argvと実host RAUCで回帰試験を行う。
helper自身はslotのwriteやactivateを行わない。⑤bの入口が呼出しを統括し、全長readback中も英日併記の経過秒と中断不可を表示する。

S99は三者照合を行い、tryboot=1ではget-pendingと実行中slotの一致、squashfs root、`msd-data-boot health`、`/run/msd-ready`を要求する。
同じRAM lockを取得し、成功時だけRAUCの`status mark-good booted`を呼ぶ。その後に`rauc-version raise <実行中の版>`を行う。
health・状態・mark-good・保存の失敗は成功とせずrebootする。旧installed・旧commitへの分岐は無い。
mark-good後はその起動中のDTがtryboot=1のままなので、再実行して確定を繰り返す手順は案内しない。
通常起動は`reconcile --check`の必要0・不要1・不正2を区別し、必要時だけlockとprogressの下で`reconcile`する。
不要なら下限・RAM log・directoryを作成も保存もしない。不正なら失敗する。
p1が新primaryでbootstateに古いtryingが残る場合、backendのgetはprimaryを優先し、修復writeを行わない。
自動確定・回復の理由・時機・量・表示は[台帳](write-policy.md#rauc導入で追加する計画)に登録する。
QEMUで置いたDTのtryboot情報はfirmwareの一回限りの実trybootではなく、実機確認を代用しない。

## ローカルfile・HTTPS更新の入口

⑥aは二段階同意、署名済みmanifestへのinstall固定、保存済みmetadataのreadbackを共通RAM lock内で行う。
入力制限、処理順序、TLS・retryと中断境界は[更新入口の契約](rauc-update-entry.md)にまとめる。
trying保存開始からtryboot要求までは、ローカルでもHTTPSでも取消を受け付けず、英日で「確定処理中・中断不可」と表示する。

## 配信・adaptive・Phase A

GitHub Releasesへbootとrootfsを含むfull `.raucb`を置き、
⑥aではRAUC自身のstreamingで必要部分を取得する。targetのinstall・adaptive再利用の受入は⑥bに残す。
RAUCへ渡す前にcurlで全量downloadする構成を、streamingの合格と数えない。
署名CAとHTTPSのTLS CAを分け、redirect先へ認証情報を漏らさない。

Phase A PoCは⑤の最初に行い、**実RAUC 1.15.2**で次を確かめる。

| 条件 | 必須の観測と判定 |
|---|---|
| Release assetのredirect | 初期URLからassetまでの経路、TLS検証、Rangeと再要求、headerの伝播を記録 |
| HTTP 206 | 実際のRAUC要求と応答範囲・byte数を取得。以前のcurl観測で代用しない |
| signed URLの期限切れ | 転送途中で失効させ、再解決・再接続又は明示失敗を観測。壊れた候補をactivateしない |
| 429 | Retry-After、再試行の回数と上限、中断表示を記録。無限retryや黙った成功は禁止 |
| 切断・再接続 | 認証・入力verityを維持した再開又は明示失敗を観測。再起動後の再開と同じ保証にしない |
| Range拒否・200応答 | 既定は失敗。full-downloadへ自動変更しない |

full-download fallbackは、全量と一時領域の容量検査、保存先の書込み規則、
利用者の明示同意、異常時の非activateを満たす別経路としてだけ許す。
現時点でfallbackを実装済みとは扱わない。

### Phase Aの観測済み事項と残件

[2026-11-23のstreaming PoC](../experiments/2026-11-23-rauc-streaming-poc.md)では、
host上の実RAUC 1.15.2の`info`とlocalhostの模擬HTTP serverを使い、各条件を5回試した。
`install`は実行していないため、製品のinstall経路全体の合格とは扱わない。

| 条件 | 観測した事実 | Phase Aの状態 |
|---|---|---|
| Range拒否・200 | RAUCは非0で失敗し、full-downloadで成功するfallbackは行わなかった | 既定失敗の契約に適合。server側の送信量は0ではない。RAUC側の受信量は集計が得られず未計測 |
| redirect・206 | 302後に206を取得し、CMS検証済みで終了0 | 模擬serverで確認済み。実GitHub assetの観測とは分ける |
| 切断・再接続 | 一度の切断後に再接続し、同じ8-byte Rangeを再要求して検証成功。毎回切断では上限後に失敗 | 確認済み。残り4 bytesからのresumeや再起動後の再開は未確認 |
| 429・Retry-After | 指定3秒に対し次要求は約1.0秒後。一度だけなら回復、継続時は5回retry後に失敗 | OPEN。Retry-Afterを遵守していない |
| 期限切れsigned URL・403 | 同じobject URLを5回retryして失敗。元URLの再解決や新しい署名queryの取得は観測せず | OPEN。再解決による回復は未実装 |
| activation | 全試行でbackendのset-primary/set-state呼出し0、架空slot・状態fileのhash不変 | `info`試験で確認。実slotや実/dataへのwrite量の証明ではない |

429への対応は、wrapperによるbackoff、RAUCへのpatch、現挙動を制約として受容する案から選ぶ。
403への対応は、wrapperがURLを再解決してRAUCを再実行する案と、RAUCへのpatchを比較する。
いずれも未決定であり、wrapperの停止・再実行やpatchの安全性を確認済みとはしない。

Phase Aには`install`、adaptiveのblock再利用、端末側index生成・再生成のwrite量、
実GitHub Release assetのredirect・206・期限切れ挙動の観測が残る。
bundle作成時のindex生成を、端末での再利用やwrite量の測定に読み替えない。

hash indexは4 KiB blockごとのSHA-256を持ち、RAUCの
`data-directory`配下、すなわち`/data/rauc`内へ置く。
index生成・再利用・破損時の再生成に伴うread/write量を別々に測る。
hash一致の候補blockも読取り検証し、古いindexだけを根拠に信用しない。
backgroundのindex再生成や起動ごとの再生成は行わず、同意された更新のprogress区間内に限る。
adaptiveは転送を減らす仕組みであり、SD writeも同率で減ると仮定しない。

## CMS・PKI・橋渡し

CMS/X.509を使い、offline root CAからrelease証明書を手作業で発行する。
中間issuing CAと短命証明書を前提とした旧計画は置き換える。
④aはECDSA P-256、SHA-256、CAの`keyCertSign`、leafの`digitalSignature`とEKUの`codeSigning`を使う。
固定版の用途検査と署名時刻の設定は[option調査](../research/component-options/rauc.md)、運用は[PKIの手順](../RAUC-PKI.md)に分ける。
root CAの秘密鍵はofflineだけに置き、GitHubへ置かない。
GitHub Secretへ登録するのはrelease秘密鍵とrelease証明書だけとし、Environment productionに限定する。
端末が信頼設定として持つのはCAの公開部分だけで、署名秘密鍵は置かない。
bundle内のrelease証明書まで端末が受け取らないという意味ではない。
再現可能なbuild成果物と、鍵を持つ署名処理を別環境・別権限に分ける。

release証明書は365日有効とし、期限の1か月前にofflineで更新・発行する。
④aの週次workflowは公開release証明書が未登録なら成功して何もしない。残り30日以内と期限切れをIssueで知らせ、同じ期限のIssueを重複作成しない。
④bでは利用者が発行した公開証明書を配置し、登録済みとの申告を受けたSecretへrelease-sign.ymlを接続する。Secretの値やliveの保護設定は未確認である。
公開CAのfingerprint、同一runの署名入力、Secretの証明書との一致と鍵の対応、署名後のrauc infoを検査する。
host RAUCの受渡しと公開CAのfingerprintは[PKIの手順](../RAUC-PKI.md#公開証明書とproductionの署名)を参照する。
指定がなければgitignore済みoutput内の`msd-rauc-dev/`にdev鍵を保存し、再利用する。秘密鍵をtarget・images・配布物へ渡さない。
公開CAを指定したrelease buildではdev鍵を生成・使用せず、既存のdev秘密鍵が残っていれば拒否する。
公開CAだけなら署名bundleを出さず、署名するときはrelease証明書と対応する秘密鍵を別途渡す。
devのpost-imageはboot・rootfsのverity bundleを作り、旧tarの生成も維持する。

release鍵の漏洩時は署名・配信を止め、GitHub Secretを無効化して新しいrelease鍵へ入れ替える。
offline CAで新しいrelease鍵と証明書を発行する。旧署名の失効には別のtrust更新・復旧が必要であり、④aはその実装を含めない。
assetの削除やSecretの交換だけで、端末が既に持つ旧bundleを失効できるとは扱わない。
署名時刻の利用では、漏洩鍵による過去時刻の署名を期限だけで防げない。
CRL等の失効情報の配布・更新と、信頼できない時計での評価は④の残件とする。
root CA漏洩時はrelease鍵だけの交換では足りず、新CAへの信頼切替と安全な復旧手段を別途用意する。
鍵保管・手動発行・失効・復旧の担当者は未割当である。

旧Ed25519方式による橋渡しreleaseは作らず、旧版の端末はSD imageを焼き直す。
④bのrelease workflowからEd25519署名、旧tarの配布、旧署名Secretの参照を外す。
④bでは端末側のwriterを切り替えず、.raucbをmsd-updateへ渡す更新経路も作らない。
⑤bでRAUCを唯一のwriterにし、msd-update本体・旧公開鍵・S99の旧経路をまとめて削除する。
writerの排他・永続下限の接続と復旧経路も⑤bで試す。④bで端末側だけを先に削除しない。

### 将来計画: ML-DSA-87への移行

2026-12-07の利用者決定（Q1）: まず固定OpenSSL/RAUCのhostでML-DSA-87のroot CA・codeSigning証明書、bundle生成・検証、可能ならinstallを確認する。成立すれば直接ML-DSA-87へ、不成立ならP-384/SHA-384へ移る。[成立確認](../experiments/2026-12-07-mldsa87-host.md)では製品鍵を変更しない。移行実装はroot CAを含む鍵・証明書を更新し、targetの受入も確認する。CMS content digestとML-DSA内部処理、image/hashの変更範囲は分ける。

Q2: TLS groupsはSecP384r1MLKEM1024、X25519MLKEM768を優先し、X25519やP-256/384等も許す。証明書はSECLEVEL=2を維持し、設定変更は次PR。Q3: LUKS KDFとBtrfs checksumは現状維持する。[決定記録](product-decisions.md#暗号移行の決定2026-12-07)を正本とし、移行計画だけで現行設定は変更しない。

host結果はML-DSA-87の標準bundle署名が不成立のため、次の製品移行はP-384/SHA-384。P-384鍵でもRAUCの既定CMS digestはSHA-256だったので、digest指定か外部署名の結合を別PRで実装・検証する。診断用ML-DSA CMSの検証成功を標準bundleの成立に読み替えない。install完了はloop不足で未確認。

2026-11-29時点の一次資料による確認は次のとおり。実行試験ではなく、製品の移行可能判定でもない。

| 固定対象 | 確認済み | 未確認 |
|---|---|---|
| RAUC 1.15.2 | [署名実装](https://github.com/rauc/rauc/blob/v1.15.2/src/signature.c)は`CMS_add1_signer`と`CMS_verify`でOpenSSLを使う | ML-DSA-87のbundle作成・検証・install、codeSigning用途検査を含む組合せ動作 |
| OpenSSL 3.5.9 | [製品override](../../board/cardputerzero/package-overrides.mk)の固定値。[署名API](https://github.com/openssl/openssl/blob/openssl-3.5.9/doc/man7/EVP_SIGNATURE-ML-DSA.pod)はML-DSA-87対応。[変更履歴](https://github.com/openssl/openssl/blob/openssl-3.5.9/CHANGES.md)にML-DSA等のCMS対応を明記。[CMS試験](https://github.com/openssl/openssl/blob/openssl-3.5.9/test/recipes/80-test_cms.t)はML-DSA-44の署名・検証、[発行試験](https://github.com/openssl/openssl/blob/openssl-3.5.9/test/recipes/25-test_req.t)はML-DSAの自己署名証明書と87のCSRを定義 | ML-DSA-87でのroot CAからrelease証明書の発行・chain検証・CMS署名検証を通した製品での実行 |
| Buildroot 2026.08.2 | 固定commitは`bbbdab36565d4941b6b0449a0eedb5aac8a10c2e`。[Makefile](https://github.com/buildroot/buildroot/blob/bbbdab36565d4941b6b0449a0eedb5aac8a10c2e/Makefile)で版、[recipe](https://github.com/buildroot/buildroot/blob/bbbdab36565d4941b6b0449a0eedb5aac8a10c2e/package/libopenssl/libopenssl.mk)でOpenSSL 3.6.5を確認。ただし製品は上記3.5.9へoverrideする | 製品のbuild option・providerを含めたhost/target双方のML-DSA-87対応と、更新・回復までの動作 |

OpenSSL単体の対応記述だけで、3部品を組み合わせた移行条件を満たしたとは扱わない。
RAUCの署名は`CMS_sign`系の経路で、CMSの既定のdigestに頼る。一方、OpenSSLのML-DSAのCMS試験は`-md sha512`を明示している。このため、RAUCの署名経路で既定のdigestがML-DSA-87の鍵に使えるかどうかを、移行前に確かめる。使えない場合は、RAUCでdigestを指定する手段を、変更点の確認またはupstreamへの提案で用意する。
端末の信頼切替えでは、次を検討し、方式を決めてから実装する。

- 現在信頼する旧CAで検証可能なbundleに、新CAの公開部分と対応する検証runtimeを同梱する案を検討する。どのbundleで届けるかは未決定。新CAだけで署名したbundleは、新CAをまだ信頼しない端末への切替えの起点にはできない。
- 両CAの併置期間、旧CAを外す時機、A/Bの切戻し・中断回復・版下限との整合は未決定である。
- 旧Ed25519版の端末をSD imageの焼き直しで移行する既定方針は変えない。RAUCをwriterとして使う端末の将来のCA切替えも焼き直しにするか、上記の段階的なbundle更新にするかは未決定である。

[固定版の更新確認](../../.github/workflows/pins-check.yml)は、[check-pins.py](../../.github/scripts/check-pins.py)で版・保守期限の表を生成する。
機能要件を登録する確認一覧はないため、今回はworkflowや自動判定を追加しない。
RAUC・OpenSSL・Buildrootの固定版を更新する際は、上表の未確認項目、CMSとX.509の対応、digestの制約を一次資料で再確認し、
host/targetの正負対照を含む検証計画を更新する。版番号の更新だけで移行可としない。

### 採用決定: 署名時刻と単調版

時計は案3を採用する。`use-bundle-signing-time=true`でbundleの署名時刻を基準に証明書を評価する。
証明書期限を完全に無効化する案は採用せず、`--no-check-time`を製品経路で使わない。
RAUC 1.15.2の`install`には同option自体が存在しない。
`use-bundle-signing-time`が変えるのはCMS検証の時刻だけであり、HTTPSのTLS証明書は端末の時計で検証される。
端末の時計がTLS証明書の有効期間外なら、取得はCMS検証の前に失敗する。
時計がずれた状態でのHTTPS取得と、時刻の補正（NTP、手動設定）の要否は⑤の試験対象とする。

replayとrollbackは、署名対象manifestに含めた内部版と`/data/rauc`の永続下限で拒否する。
内部版は[版の規則](../../.agents/skills/release-versioning/SKILL.md)どおりtag commitの`%ct`とし、
releaseごとに厳密に増加させる。同じ値・過去の値は通常の更新として受理しない。
署名検証後、slotへのwrite前に下限と比較し、版の欠落・不正や下限の読取り失敗・破損では更新を止める。
`min-bundle-version`はSemVer比較であり、この内部版の永続下限を自動更新する機能ではない。
比較・保存部品は[`rauc-version`](../../board/cardputerzero/rootfs-overlay/usr/libexec/msd/rauc-version)である。
ROの実行中の版は`/usr/lib/msd/version`から読む。⑤bで旧`/usr/share/msd-update/version`は撤去した。
RAUCのbundle作成とrelease署名入力は新pathを使い、tag commitの`%ct`との一致検査を維持する。
永続下限は`/data/rauc/min-version`へ、次の2行と末尾改行で保存する。

```text
format=1
version=<10進の正整数>
```

版はASCIIの数字だけとし、0・先頭0・符号・空白・空行・余分な行を拒否する。
同じ桁数でも浮動小数点数に変換せずに比較する。読取りでは残存する`.min-version.*`を無視する。

| subcommand | 処理と終了値 |
|---|---|
| `check <版>` | 読取りだけ。実行中の版以下、下限未満、下限の欠損・破損・読取り失敗を拒否する。成功0、失敗2 |
| `init` | 初回/data初期化の同意・progress内で使う。下限が無い時だけ実行中の版で作る。有効な既存fileは変更せず、破損やsymlinkは上書きしない |
| `raise <版>` | health・mark-good成功後、完了表示前だけ呼ぶ。下限を超えれば保存し、等値は無書込みで成功する。下げる要求、欠損・破損は失敗 |
| `reconcile --check` | 読取りだけ。引上げが必要なら0、不要なら1、不正・読取り失敗なら2。実行中の版が下限を超え、三者照合が一致し、DTのtrybootが0で、実行中slotがp1の確定primaryである時だけ必要とする |
| `reconcile` | 同じ条件で実行中の版まで引き上げる。不要なら無書込みで成功。不正・読取り失敗は失敗 |

書込みは同じdirectoryの一時file、`fsync`、`rename`、directoryの`fsync`で行う。
directoryを新設した場合は親も同期する。版下限helperでは`init`・`raise`・`reconcile`だけが`/data/rauc`を作れる。
通常起動での同値再書込みはしない。複数の書込み要求はRAMの`/run/msd-rauc/update.lock`で直列化し、helperの同時起動を許さない。
試し起動前に下限を上げず、旧slotへの回復を妨げない。
mark-goodと下限保存の間で中断した場合は、次の更新を許す前に必要性を調べ、表示付きのreconcileを完了させる。
保存失敗を更新完了としない。rename前の中断では旧値、rename後では新値が残るhost境界試験を追加したが、実SD電断は未確認である。

reconcileは既存の空directory `/mnt`へp1をread-only mountし、終了時にunmountする。directoryを作成せず、使用中・欠損時は失敗する。
host試験では`MSD_RAUC_P1_DIR`で既存directoryを指定する。
[`msd-boot-info`](../../board/cardputerzero/rootfs-overlay/usr/libexec/msd/msd-boot-info)は既存のcmdline・DT・実root三者照合を使い、
`slot=A|B`と`tryboot=0|1`を各1行で出力する。照合不一致は失敗し、file・directoryは作らない。

⑤aでは部品だけを追加し、⑤bで起動経路・更新commandと表示を接続した。
初回/data初期化のprogress内でboot coordinatorがinitを呼び、通常起動では呼ばない。S99はmark-good後のraiseと必要なreconcileを表示付きで行う。
時機・量・表示は[書き込みの計画](write-policy.md#rauc導入で追加する計画)に登録した。
SDの複製・巻戻しに耐えるhardware単調counterはない。実SDの電断・破損境界は⑥で確認する。

## progress・中断・書込み

2秒以上かかり得る取得、認証、index生成、write、read-back、状態同期、確定・回復は、
開始前に対象を示し、bytes又は割合と経過時間を表示する。
起動後のcommandは、RAUC標準の英語出力だけを§10適合とせず、製品wrapperでconsoleと対話画面を英日併記する。
起動中の確定・回復は[案C](write-policy.md#boot中の画面の文言案c)どおり英語だけで表示する。progressと電源断不可の表示義務は変わらない。

| 段階 | 表示の例 | 中断条件 |
|---|---|---|
| 取得・認証 | `Verifying update / こうしんを けんしょうちゅう` | cancelを受け付け、非activateで終了する。streamingはwriteと重なるため段階名を正確に出す |
| slot書込み・read-back | `Writing inactive slot / たいきスロットに かきこみちゅう` | SIGINT/SIGTERMは実行中の段の終了まで保留。その後は非0・非activateで終える |
| trying保存〜tryboot要求 | `Finalizing; cancellation unavailable / 確定処理中・中断不可` | 取消を受け付けず最後まで進める。ローカル・HTTPS共通 |
| 状態同期・mark-good | `Do not power off / でんげんを きらないでください` | 原子的でないp1と/dataの更新が完了するまで通常cancelを遅延し、電源断後はreconcileする |
| 失敗 | `Update failed / こうしん しっぱい` | 原因、使用可能な旧slot、次の操作を表示。失敗を完了成功へ変更しない |

③のbootstateに残る古いtryingは、上記のprimary優先の読取り解釈で扱い、起動時の修復writeを必要としない。
永続下限の回復は⑤bで接続した`reconcile`を使う。indexの回復を、この読取りだけで実装済みと数えない。

LCDと日本語fontの可読性は実機未確認である。
service=false構成にはCLIの`--progress`がないため、
⑥aではCLIのcallbackと経過秒を英日表示する。割合をnetwork受信率と呼ばない。targetの境界注入は⑥bに残す。
表示が取れない場合を無表示で許容せず、⑤の受入条件未達として止める。

## PR②〜⑦の範囲と受入条件

④cのwriter切替え・排他と、⑦の移行後の整理は⑤bへ統合する。④cと⑦を独立したPRには分けない。

| PR | 範囲 | 受入条件 |
|---|---|---|
| ② Buildroot統合 | 固定RAUC、host-rauc、network・streaming・JSON、非常駐構成、必要kernel設定、RO設定と公開CAの配置準備 | Meson最終値・依存・uid・NBDのconfigを採否表と照合。vendorを編集せずbuild。license/SBOM、常駐なし、defaultのidle writeを確認。ENGINE強制はOpenSSL削減と別件 |
| ③ custom backendとhealth | slot三者照合、read-back gate、trying、mark-good、bootstate、電断後の読取り解釈、S99連携 | get-primary/get-state/get-pendingのwrite 0、照合異常の拒否、各保存失敗、冪等な再実行、health失敗時非確定をhost試験。実firmware trybootは実機待ちと明示 |
| ④a PKIの準備 | offline CAの手動発行、P-256評価、dev署名bundle、公開CA配置と週次期限通知 | hostの正負対照とtarget info、容量・生成時間を検証。本番鍵は未登録、writerは旧方式のまま |
| ④b release署名 | 公開証明書・productionのSecretとRAUCだけの署名workflow。旧版はSD焼き直し | root秘密鍵を渡さず、公開CAとleafの対応、秘密鍵の保管境界を検証。端末の旧経路は残す |
| ⑤a 版下限の部品と試験 | RO内部版の新path、永続下限とboot情報のhelper、host試験 | S02・S98・S99・boot coordinator・更新入口には未接続。msd-updateと旧公開鍵を残す。無書込み照会・単調な下限・中断境界をhost試験 |
| ⑤b ローカル更新入口と旧経路の撤去 | ローカルbundle用の更新入口、RAUCだけのwriter、排他・下限・回復・表示の接続。旧command・公開鍵・S99旧経路と残るtar・CI経路・操作文書を整理 | 旧版・同版・旧入力の拒否、中断と復旧、RAUCだけがwriterであることを検査。旧版はSD焼き直し。tryboot・実SD電断の実機証拠をQEMU結果で代用しない |
| ⑥a HTTPS入口・streaming・表示 | Phase Aに続く公開assetのRange取得、二段階同意、manifest固定、英日progress/cancel。製品buildと容量比較 | hostでHTTP異常と非activateを検証。無断fallbackなし。QEMUはtest-bootだけとし、installの受入とLCDは未確認 |
| ⑥b QEMU測定 | 利用者の確認後、別PRで下表の比較と故障注入、証拠保存 | baselineと候補の同条件・各5回・A/A、生値と失敗を実験記録へ保存。容量・RAM・時間・取得量・write量を比較し、未測定を埋めず利用者へ報告 |

### QEMU測定の試験行列

| 条件 | 必須の測定・不変条件 |
|---|---|
| full対adaptive | 同じboot/rootfs、配信経路、圧縮、機種・版で各5回。変更なしA/Aを含める。順序・cache条件を記録 |
| index cold / warm / corrupt | create・reuse・破損拒否又は再生成を分け、index自身とslot/statusのwrite byte数を測る |
| 悪署名・誤CA | p1、p2/p3、p5/p6、p7 `/data`のwriteが全て0。RAUC service起動など事前writeと混ぜず、認証開始前からblock traceを採る |
| 境界ごとの中断 | 認証前後、index保存、各image write中・同期後、両read-back間、trying保存、tryboot要求、health前後、p1と/dataそれぞれの確定直前直後を注入点にする |
| HTTP異常 | redirect、206、期限切れURL、429、切断・再接続、Range拒否・200をRAUC自身で再現。取得byte・再試行・非activateを記録 |
| 状態異常・領域不足 | bootstate/status/index破損、p7満杯、fsync/rename失敗、slot容量不足、cmdline/DT/root不一致。曖昧な成功を返さない |
| 費用とidle | binary・image・依存容量、peak RAM、起動時間、経過時間、読取り・取得・block writeを分ける。background writerの有無も観測 |

QEMUのblock traceとprocess停止による故障注入は、実SDのFTL・flush・物理電断ではない。
GPU firmwareのtryboot、LCD、実SDでの電源断・復旧は実機専用の受入試験とする。
実験は[experiment-record手順](../../.agents/skills/experiment-record/SKILL.md)に従い、
commit・設定・入力hash・binary・反復・失敗試行・証拠取得方法を保存する。
