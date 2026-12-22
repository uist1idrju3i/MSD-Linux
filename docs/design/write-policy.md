# 永続storageへの書き込みの台帳

[文書の案内へ戻る](../README.md)

本書は製品I/Oの規則と例外を扱います。操作別の理由・時機・条件は、[dataの監査台帳](data-write-audit.md)と[更新・serviceの監査台帳](service-write-audit.md)に、表を分けずに保存しています。

[AGENTS.md §10](../../AGENTS.md) の規則（利用者が意図しない時には書き込まない、2秒以上かかり得る処理はprogressを表示）に基づき、SDカードへの書込みを記録します。手順は[product-io-policy](../../.agents/skills/product-io-policy/SKILL.md)、firewallは[network契約](../research/security/network.md)を参照します。

書き込みの経路を調べた過去の記録は、[書き込み経路・read-only policy案・S3](../research/storage/write-policy-and-s3.md) にあります。この台帳では、現行の扱いと置換前の記録を分けて示します。

DNS段階3のRAM追跡と操作中checkpointはこのbranchで実装済みです。
[受入れ](../experiments/2026-12-13-dns-stage3-timefix.md)でfresh A/B各3回と同一diskの再起動採用を確認しました。
保存の時機と失敗の区別は[service台帳](service-write-audit.md)に従います。
初回QEMU失敗1件は原因不明のまま残し、実SD・LCD・長期rolloverの確認とは区別します。

Wi-Fi段階3は明示的なsaveとforget --savedだけに保存先の変更を限る。
syncfsをprogress中に待ち、QEMUで保存・削除後40秒のwrite増分0を確認した。
時機・権限・失敗は[network設計](network.md#wi-fiの明示保存p1段階3)、
有線待機・故障停止・強制停止と失敗の記録は[追加受入れ](../experiments/2026-12-15-p1-wifi-persist-acceptance.md)を参照する。
実SDのFTL、物理電源断、実機表示は未確認である。

版下限保存後の遅延commit（R50）は対応済み。
`save_floor`がdirectory fsync後に/dataのfilesystem同期を待つことで、
初回init・更新確定後のraise・回復reconcileのprogress内へ同期を収める。
回復不要の通常起動には同期を足さない。
[測定と未確認範囲](../experiments/2026-12-16-r50-floor-syncfs.md)は実SD・電断の確認と区別する。

対話中のHOMEへの自動保存は[task 59の棚卸しと対話計測](../experiments/2026-12-17-t59-home-write-audit.md)で区別する。
commandの入力・実行と明示logoutは利用者の操作中と分類するが、自動logのRAM配置とは別の条件である。
**通常のlogin shellのRAM化は対応済み・実機未確認**。
UID別の`/run/msd-ash-history/<uid>/history`をHISTFILEとしてexportし、同じboot中だけ保持する。
安全なtmpfs・所有者・mode・非symlinkを確認できない場合は空文字をexportし、HOMEへfallbackしない。
通常のloginから起動したnon-login shも値を継承する。既存の/dataの履歴は削除しない。
[実装と測定](../experiments/2026-12-17-t59-ash-history-ram.md)を以前の調査と区別する。

**既知の制限**：利用者が意図して環境を消す、またはHISTFILEを書き換えるshellは対象外。
例えば`sudo -u muromi sh`や、HOMEを/dataへ再指定した`env -i`の対話shellは
`$HOME/.ash_history`へfallbackし得る。`env -i sh`単独はHOMEも消すため、このfallbackとは条件が違う。
BusyBox自体の変更や全shellの強制はしない。rootのnon-login `sudo sh`は
env_resetでHISTFILEを失うが、HOMEはROの`/root`であり/dataの履歴へは保存しない。
これらは自動logの永続保存を一律に防ぐ保証ではなく、[service台帳](service-write-audit.md)にも制限を残す。

初回account保存後の336 sectorsは、[追加の切分け](../experiments/2026-12-17-t59-first-setup-commit.md)で
`msd-auth`のHOME作成・hash保存後のBtrfs遅延commitに帰属した。
loginとsudoより前にも発生した。**R54は実装済み・実機未確認**。
HOME作成を試みた保存経路では、成功・部分失敗とも/dataのsyncfsを認証保存のprogress内で待つ。
hashの一時fileのcleanup後も同期し、EINTRを再試行して他の同期失敗は成功表示にしない。
compose・設定済みinitialize・password照合失敗の読取り経路には同期を追加しない。
[製品修正の受入れと制限](../experiments/2026-12-17-r54-auth-syncfs.md)を原因調査と区別する。
[パスワード変更・回復リセット後のQEMU測定](../experiments/2026-12-22-r54-post-progress-writes.md)は、
A/B各1回でprogress終了後約62秒／92〜93秒の増分が0セクター、書き込み対照が各528セクターだった。
操作中には書き込みがあり、実機のSD内部や電源断後の状態は未確認。
R53の履歴保持方針とは分け、書込みの例外として承認しない。

## progressの共通要件

task 77で共通の端末出力に1回の送信全体で1秒の期限を設けた。
一時的なEAGAIN/EWOULDBLOCKとEINTRだけを再試行し、期限切れ・中断・
永続的な出力不良は処理失敗とする。progressを省略して保存を続ける変更ではない。
永続write・画面文言・読取り検査は変えない。
計測fixtureの毎秒counterは/runだけへ保存して後で回収する。
[実装とQEMUの受入れ](../experiments/2026-12-17-t77-terminal-retry.md)を参照。
実LCD・実SD・電断は未確認。

R52のfirewall検査は毎回libnftablesで実状態を読み、Cで構造を照合する。
check時のsnapshot一時fileと外部program起動を廃止し、永続書込みは追加しない。
loadのready/blockedは引き続き/runだけに置く。10秒の直接caller向けwatchdogと、
稼働中2秒・起動時5秒を最大2回のmonitor期限は独立に維持する。
S35/S45の既存progress表示は変えない。
[製品imageによる検証と測定区間](../experiments/2026-12-17-r52-product-firewall.md)を参照する。

wpa_supplicantの2.12.2更新でも、設定・control・logはRAM、update_config=0を維持する。明示save/delete以外の書込みを増やす設計変更はない。[更新後の受入れと失敗の記録](../experiments/2026-12-15-wpa-supplicant-2.12.2.md)を既存の保存試験と区別する。実機の無書込みを保証する記述ではない。

- 2秒以上かかり得る処理では、開始前に何をするかを表示し、実行中は進み具合（割合、件数、bytesのいずれか）を表示します。
- 中断してよいかどうかを表示します。電源を切ってはいけない間は、そのことをはっきり書きます。
- 終わったら、成功か失敗かと、次に何をするかを表示します。失敗の表示を、成功と区別できる形にします。
- 割合を出せない処理（mkfsなど）は、経過時間と、止まっていないことが分かる表示を出します。
- 表示先は、対話型ツールの画面とconsoleです。LCDでの見え方は、実機で確かめるまで未確認として扱います。

## 状態の意味

| 状態 | 意味 |
|---|---|
| 例外 | 規則の例外として認めた書き込みです。理由と時機を書きます |
| 未対応 | 規則に合わない可能性がある現行の箇所です。直すPRで状態を変えます |
| 未確認 | 書き込みがあるかどうかを、まだ測っていない箇所です |

## boot中の画面の文言（案C）

AGENTS.md §10の英日併記について、利用者の判断で案C（英語だけ）に決定しました。
理由は、kernel fbconでは日本語を描けないためです。
例外の範囲は、電源投入からinitの起動処理が終わるまでの自動表示と、起動失敗で待機している間の表示です。
early-ioのmarker・progress・中断可否・成功失敗、S02の/data診断、slot・ready表示も英語だけにします。
2026-11-26の決定で、起動中のPIN設定・解錠・recoveryの対話と警告もこの例外に含めます。[現行設計](data-unlock.md)の起動接続はPR C段1で実装しました。段2の[QEMU確認記録](../experiments/2026-11-28-data-boot-qemu.md)では、fresh初期化とready再起動を区別します。段3の[中断境界試験](../experiments/2026-11-28-data-boot-interruption.md)は64境界と12追加試験を確認しました。実機確認は残件です。
consoleへ届くkernel log、fbconとserial consoleの出力も同じ扱いです。実機LCDでの英語の可読性とprogressの見え方は未確認です。

文書とマニュアルは引き続き日本語だけです。起動完了後の対話toolの画面はこの例外に含めず、英日併記を維持します。
この決定は表示言語だけの例外であり、永続storageへの書込みやprogress・中断可否の表示義務を免除しません。

## R02 PR2のpassword保存（製品QEMUで確認・実機未確認）

[移動先](data-write-audit.md#r02-pr2のpassword保存製品qemuで確認実機未確認)。

## PR C段1の起動接続

[移動先](data-write-audit.md#pr-c段1の起動接続)。

## 旧ext4経路と共通処理の台帳

[移動先](data-write-audit.md#旧ext4経路と共通処理の台帳)。

## LUKS2+Btrfsの設計時台帳（2026-11-26）

[移動先](data-write-audit.md#luks2btrfsの設計時台帳2026-11-26)。

## RAUC導入で追加する計画

[移動先](service-write-audit.md#rauc導入で追加する計画)。

## RAMに置いているもの

有線readyの表示用状態、Wi-Fi操作の世代、profileと復元の一度限りのmarkerはRAMだけに置く。
有線readyによるWi-Fiの計画停止と切替logを削除した。通常の併用・切断・復帰では永続保存しない。
disconnect/forgetはRAM profileを消し、同じ起動中の保存設定の再読込みを抑止する。
製品併用の測定と未確認は[受入れ記録](../experiments/2026-12-15-dual-network-product.md)を参照する。

[移動先](service-write-audit.md#ramに置いているもの)。

### /dataより前の入出力準備

[移動先](service-write-audit.md#dataより前の入出力準備)。

## daemon・任意実行toolの棚卸し

[移動先](service-write-audit.md#daemon任意実行toolの棚卸し)。

## 任意のrootfs検査（設計のみ、2026-11-16）

[移動先](service-write-audit.md#任意のrootfs検査設計のみ2026-11-16)。

## 決定済み項目と残る測定・判断

| 判断 | 選択肢と推奨 | 今回の扱い |
|---|---|---|
| seedの保存 | 永続保存しない方針を実装。hwrngが弱い場合に保存seedのbackupはありません | 対応済み。crng初期化時刻はQEMUで採取しましたが、実機の時刻・品質、jitterの供給経路と起動時の保証は未確認です |
| zram | 初回からbuilt-in zramを採用し、RAM約50%、zstd優先、console開始後にbackgroundで有効化 | 対応済み。QEMUの圧縮可能な負荷でswap使用とOOMなしを確認。[y対m比較](../experiments/2026-11-15-zram-builtin-vs-module.md)はm側swap無効で機能非等価です。現行yを維持しますが、明示load後の利得は未測定。実機CPU負荷・thrash・metadata RAMの評価も未実施です |
| `/data` のmount・transaction | LUKS2+Btrfsへの移行は実装済み。rw期間・遅延transactionのwrite窓と例外を判断します | 実SD量・耐電断性は未確認。旧ext4のjournal/commit値を流用せず、idle 0を常時roの代用にしません |
| format・grow・fsck・tryboot commit・powerfail | 初期設定や更新のprogress付き処理へまとめるか、理由付き例外にするか。緊急flushと回復を黙って無効にしない案を推奨します | 未対応。今回の計測で例外を承認したとは扱いません |

実SD、FTL、Wi-FiやSSHの導入後、tryboot、shutdown、crash・電源断の書き込みは未確認です。

## `/data`のmount方針を決めるための資料と追加計画

### E34で新たに観測した判断待ち（2026-11-15）

[E34](../experiments/2026-11-15-fs-compare-matrix.md)のQEMU内test deviceでの記録です。現行製品のwriterを追加・変更したものではなく、例外の承認でもありません。

| 構成 | 新しい観測 | §10上の状態・必要な判断 |
|---|---|---|
| f2fs F3系・P044 | idle窓で各5,736・6,720 sector、各3回。最後のwriteは144〜268秒 | 未対応。writerの同定と、利用者操作・progressの完了まで含める設計か例外登録を判断する |
| I2/L3系と関連variant | 最大88 sectorの追い書き、最後は24秒以内 | 未対応。小さい量や収束だけで適合にはしない。write終了までの操作・progress、または理由付き例外が必要 |
| btrfs B2/P097 | idle窓で各3回0 | この条件の0だけで適合済みとしない。新設計LUKS+btrfsのdata/metadata DUP・xxhash64・zstdのwriter・format/grow/回復は未測定 |

T5は18 variant中17で差を反復し、P136の増加は再現しませんでした。反復可能性をoption単独の因果や採用判断と同一視せず、03914の台帳同期保留も維持します。

2026-11-13の決定は、既存の証拠から方針を選ぶことです。以下は判断材料と未実施の追加計画であり、mount optionの変更や新しい測定結果ではありません。

| 既存の証拠 | 方針を決める前に追加する比較 |
|---|---|
| [S03 ext4書き込み・電断](../experiments/2026-10-19-s03-data-ext4-writes.md)。4 KiB／`data=ordered`を採用したQEMU workloadと電断条件に限る | 同じ書き込み・fsync・rename負荷で常時rwと排他的なrw窓、journal方式、`commit=`の候補を一因子ずつ比較し、guest sectorと回復後の旧内容／新内容を記録します |
| [S4 fs-compare](../experiments/2026-10-30-s4-fs-compare.md)。QEMU内loop device、単一回の値 | 小さいvolumeの容量・metadata差と現在のfilesystem比較を照合し、同じ負荷で反復します。QEMUの速度を実SDの速度・耐久性に読み替えません |
| [rootfs-stay-ro](../experiments/2026-10-25-rootfs-stay-ro.md)。SquashFS rootfsのremount抑止であり、`/data`のro化ではない | 拡張前・拡張済みimageを分け、format・grow・fsck・journalの寄与、idle、起動・停止と書き込み窓の完了条件を測ります |
| [GPIO6 powerfail](../experiments/2026-10-20-qemu-powerfail-gpio6.md)。QEMUでの通知経路と実機eventは別 | 通知からsync完了まで、write中のcut時点、progress表示、復旧時のfsckと整合性を比較します。実機の電源保持時間・SD・FTLは別に測ります |

各実験は実行前に反復数・採否基準・対照を定め、raw値と失敗試行を保存します。既存の[起動直後の書き込み](../experiments/2026-11-12-write-inventory.md)の原因は未分離のままです。

[task 57の最終構成](../experiments/2026-12-18-t57-stage3-verification.md#最終構成の書き込み)では、通常ログイン後のQEMUで、120秒のアイドル区間5回とRAM対照の増分が全対象で0セクターでした。乱数SD対照はディスク全体とデータ区画で各4,232セクターでした。この結果は、起動直後の書き込み、別の運用条件、実SD内部の書き込みを検証したものではありません。
