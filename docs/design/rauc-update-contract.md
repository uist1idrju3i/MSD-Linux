# RAUC導入の契約とPR分割

[文書の案内](../README.md) / [調査の入口](../../RESEARCH.md) /
[全optionの採否](../research/component-options/rauc.md) /
[書き込みの台帳](write-policy.md)

slot・install・確定の契約は本書に残し、[署名・PKI・版下限の契約](rauc-trust-contract.md)、[PR分割と確認範囲の履歴](rauc-integration-history.md)、[現行の操作入口](rauc-update-entry.md)を分けました。

## 範囲と状態

[移動先](rauc-integration-history.md#範囲と状態)。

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
health・状態・mark-good・保存の失敗は成功とせずrebootする。R07のfirewall故障だけは、networkを開始せずbootを続ける利用者方針に従い、自動rebootせずmark-goodを保留する。trialは未確定のままで、次回起動のfallback契約は変えない。旧installed・旧commitへの分岐は無い。
mark-good後はその起動中のDTがtryboot=1のままなので、再実行して確定を繰り返す手順は案内しない。
通常起動は`reconcile --check`の必要0・不要1・不正2を区別し、必要時だけlockとprogressの下で`reconcile`する。
不要なら下限・RAM log・directoryを作成も保存もしない。不正なら失敗する。
p1が新primaryでbootstateに古いtryingが残る場合、backendのgetはprimaryを優先し、修復writeを行わない。
自動確定・回復の理由・時機・量・表示は[台帳](service-write-audit.md#rauc導入で追加する計画)に登録する。
QEMUで置いたDTのtryboot情報はfirmwareの一回限りの実trybootではなく、実機確認を代用しない。

## ローカルfile・HTTPS更新の入口

[移動先](rauc-update-entry.md#ローカルfilehttps更新の入口)。

## 配信・adaptive・Phase A

[移動先](rauc-integration-history.md#配信adaptivephase-a)。

### Phase Aの観測済み事項と残件

[移動先](rauc-integration-history.md#phase-aの観測済み事項と残件)。

<a id="将来計画-ml-dsa-87への移行"></a>

## CMS・PKI・橋渡し

[移動先](rauc-trust-contract.md#cmspki橋渡し)。

### ML-DSA-87への移行と残る受入

[移動先](rauc-trust-contract.md#ml-dsa-87への移行と残る受入)。

### 採用決定: 署名時刻と単調版

[移動先](rauc-trust-contract.md#採用決定-署名時刻と単調版)。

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

[移動先](rauc-integration-history.md#pr②⑦の範囲と受入条件)。

### QEMU測定の試験行列

[移動先](rauc-integration-history.md#qemu測定の試験行列)。
