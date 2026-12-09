# 永続storageへの書き込みの台帳

[文書の案内へ戻る](../README.md)

[AGENTS.md §10](../../AGENTS.md) の規則（利用者が意図しない時には書き込まない、2秒以上かかり得る処理はprogressを表示）に基づき、SDカードへの書込みを記録します。手順は[product-io-policy](../../.agents/skills/product-io-policy/SKILL.md)、firewallは[network契約](../research/security/network.md)を参照します。

書き込みの経路を調べた過去の記録は、[書き込み経路・read-only policy案・S3](../research/storage/write-policy-and-s3.md) にあります。この台帳では、現行の扱いと置換前の記録を分けて示します。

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

[認証台帳](auth-write-policy.md)の初回設定・passwd・recoveryを製品QEMUで確認済み。実機・通常起動のblock書込み量は未確認です。

## PR C段1の起動接続

固定確認長は[data-layout.conf](../../board/cardputerzero/data-layout.conf)の536,870,912 bytesです。
image生成と[boot coordinator](../../package/msd-data-unlock/boot-main.c)のbuildで共用します。
`S02msd-data`がgate成功後にcoordinatorを呼び、失敗するとexitせず待機します。
製品の対話先は`/dev/tty1`だけで、欠損時はconsoleとkernel logへの停止通知以外を代用しません。
以下は実装した書込み区間であり、QEMU・実SDの書込み量、LCDの表示、実電源断の確認結果ではありません。

段3の障害注入は[試験専用rootfsの作成処理](../../board/cardputerzero/tools/bench/data-boot-acceptance/build.py)で写しへ組み込みます。製品のpackage・rootfsへhookを入れません。試験の境界名だけをcmdlineで指定し、秘密は通常の対話からRAM内だけへ入力します。試験用のhealth検査ではcommitとrebootを専用のstubへ置き換え、firmwareへの確定や実際の再起動を検査済みとはしません。

外部commandのstdout・stderrは固定端末を別にblockingで開いて渡します。対話用のnonblocking FDをそのまま継承させません。端末の一時的な出力待ちをpartition操作の失敗に変えないためであり、command失敗後の再試行や書込み区間の追加ではありません。

| 操作 | 書込み先・時機 | progressと失敗時の動作 |
|---|---|---|
| LUKS2判定 | gateと固定端末の準備後。`crypt_load`は片側headerを修復して書く場合があります | metadata検査の前から経過秒と中断不可を表示。未知label、破損、I/O errorは初期化へ進めません |
| 固定範囲zero確認 | headerが無い場合だけ先頭から固定長全体を読みます。書込みなし。通常のready起動では省略します | 読取り専用、電源を切ってよい旨、bytes/総bytesと経過秒を表示。後方の非zero、短い読取り、read error、表示失敗は停止します |
| partition拡張 | PIN2回とrecovery照合又はskip再確認後の`grow`要求だけ。[partition専用helper](../../board/cardputerzero/rootfs-overlay/usr/sbin/msd-data-partition-grow)がp4/p7を拡張します | 経過秒と中断不可を表示。kernel反映まで成功した時だけ`grown`を返します。`resize2fs`と毎起動のgrowは廃止しました |
| LUKS2初期化・slot操作 | 既存helperがpending format、slot 0/1追加、mapper openを実行します | 既存helperの経過秒・中断不可表示を維持。初期化中断のpendingは新しいPINとrecoveryでやり直します |
| Btrfs作成・mount・directory作成 | `filesystem`要求後にmapper上でdata/metadata DUP、xxhashを指定して作成。`noatime,nodev,nosuid,compress=zstd:3`でmountし、`/data/etc`と`/data/msd-update`を作ります | 各処理の経過秒と中断不可を表示。失敗した段階で止め、後続を実行しません。ready起動ではmkfs・directory作成を行いません |
| 同期・ready更新 | `msd-syncfs /data`成功後だけ`synced`を返し、helperがslot検査・ready更新・device同期を行います | 同期中も経過秒と中断不可を表示。`synced`後のhelper失敗も同じbootで再試行せず待機。次回は実際のlabelで判定します |
| 通常解錠・recovery復旧 | readyから既存helperの認証・slot 0復旧を経てmountします。10回後のslot 0削除は下の設計時台帳の例外を維持します | helperとmountのprogressを表示。認証失敗以外のerrorを誤PINへまとめません |
| mount同一性・tryboot | [health](../../board/cardputerzero/rootfs-overlay/etc/init.d/S99msd-health)はBtrfsのmount元と意図したmapperのblock major/minorを比較します | 正しいmountと既存ready条件を満たす時だけcommit。firmware trybootとcommit中の既存progress不足は未確認・未対応のままです |

socket、診断、入力と進捗用の作業領域はRAMだけに置きます。
新しいbackgroundのscrub・balanceは追加しません。
mount後の遅延transaction、idle、shutdownの書込みは未確認で、表示区間だけで全書込みを覆ったとは扱いません。
旧benchmarkの結果はlegacy条件の証拠として保持し、LUKS2+Btrfsの書込み量へ読み替えません。

## 旧ext4経路と共通処理の台帳

次の表はPR C段1より前のext4経路の記録を含みます。
S02のext4 format・fsck・resize・毎起動mkdirは廃止し、現在の接続は上の表に示します。
過去の更新処理と測定値は残します。旧writerは⑤bで撤去し、現行の更新・下限のwriteは下のRAUC表に示します。powerfailは共通処理です。

2026-11-12に基準commit `d7d9d622eae2f5f78dc0b891203f3641f334123b` の外部tree、生成rootfs、BusyBox・kernelの生成configとsourceを棚卸ししました。[今回の実験](../experiments/2026-11-12-write-inventory.md)ではQEMUの起動後idleにもp7への書き込みがあり、規則への適合は未達です。実機、shutdown、tryboot、障害回復の量は未測定です。

| 箇所 | 書き込み先と時機 | progress | 状態 | 扱いの案 |
|---|---|---|---|---|
| [S02msd-data](../../board/cardputerzero/rootfs-overlay/etc/init.d/S02msd-data) の `mkfs.ext4` | 空の `/data`（p7）を初回起動でformatします。`lazy_itable_init=0,lazy_journal_init=0` でinode tableとjournalの初期化をformat中に行います | なし（未対応） | 未対応 | 同期化しても表示は未実装です。初期暗号化とともにprogressを表示する処理へ置き換えます |
| S02msd-data の `fsck.ext4 -p` | `/data` に問題があれば、起動のたびに修復を書き込みます | なし | 未対応 | 電源断の後の回復は必要なので、例外にする案です。修復した時は、そのことを表示します |
| S02msd-data の `mkdir -p` | `/data/etc`、`/data/msd-update` を、起動のたびに作ります（既にあれば書き込まない見込み、推測）。seed用directoryの作成は削除しました | なし | 未確認 | 残るdirectory作成の寄与は未分離です |
| [旧msd-data-grow](https://github.com/uist1idrju3i/MSD-Linux/blob/73b7f3d6db239186c617c713b36bad53494cb96b/board/cardputerzero/rootfs-overlay/usr/sbin/msd-data-grow) | 初回起動でpartition tableを書き換え、`resize2fs` で `/data` を広げます。S02の `noinit_itable` mountにより新規inode tableをgrow中に同期初期化します | なし（未対応） | 未対応 | 待ち時間と書き込みをgrow内へ移しましたが、利用者の操作やprogressはまだありません。初期暗号化と同じ処理で表示します |
| seedrngの自動保存（旧`S05seedrng`） | post-buildでS01・S05のseed initと既定設定を除去し、S02の`/data/seedrng`作成も削除しました。起動・停止・reloadからseedrngを呼びません | なし | 対応済み | [QEMU記録](../experiments/2026-11-13-seedrng-zram.md)で新規imageのdirectory・init・設定の不在を確認しました。内蔵hwrngは維持しますが品質は未確認です。既存SDの古いseedは自動消去しません |
| [msd-update](https://github.com/uist1idrju3i/MSD-Linux/commit/0e8dc74b499d767528fc31199fbab3c2aa2b1cd8#diff-ddd66b0799c17f11ba9622ee5f9fb28ac6af75b4e128d985b3547ff3d48196ec) の `install` | 利用者が実行した時に、待機中のslot（p2/p3、p5/p6）へ `dd ... conv=fsync` で書き、`/data/msd-update` に状態を書きます | なし | 未対応 | RAUCかSWUpdateへ移る時に、progressを表示します。利用者の操作で始まる点は規則に合います |
| [S99msd-health](../../board/cardputerzero/rootfs-overlay/etc/init.d/S99msd-health) からの `msd-update commit` | 試し起動（tryboot）の時だけ、`/data/msd-update` とFATの `autoboot.txt` を書きます | なし | 未対応 | 利用者が始めた更新の続きです。例外にする案で、起動の画面に更新中であることを表示します |
| ext4のjournal commit | 書き込みがある時に、既定で5秒ごとにcommitします。書き込みがなければ動かない見込みです（推測） | 対象外 | 未確認 | QEMUの記録で確かめます |
| ext4の `lazy_itable_init` | 通常imageはgenimage、fallback formatはS02が `lazy_itable_init=0,lazy_journal_init=0` を指定します。S02とfstabの `noinit_itable` はbackground初期化を抑止します | なし（未対応） | 未対応 | [固定版sourceの調査](../research/storage/data-inode-initialization.md)を参照。既存SDの `INODE_UNINIT` を伴う未zero tableは未zeroのまま残ります。zero完了の判定は別flagの `ITABLE_ZEROED` です。既存tableの完了処理は未対応で、後日init_itable付きmountをすると書き込みが再開し得ます |
| online resize後の書き込み | 変更前の[帰属測定](../experiments/2026-11-15-data-first-boot-writes.md)はp7計16,952 sector。新table寸法の16,384 sectorは寄与量の推定です。新規tableをgrow中に同期初期化した[追試](../experiments/2026-11-17-data-sync-itable.md)は全3回boot 16,848＋idle1 88 sector、idle2・3は0。全groupのITABLE_ZEROEDと観測時点のext4lazyinit不在を確認しました。[残量の帰属](../experiments/2026-11-17-data-idle-residual.md)はdirectory 24、bitmap 24、inode table 16、superblock 16、GDT 8 sectorの計88。[末尾syncfsの5回比較](../experiments/2026-11-18-data-syncfs.md)はbefore boot 16,848〜16,880＋idle1 88、after boot 16,936〜16,968＋idle1・2とも0。pilotで11 home-location blockの計88 sectorがhelper終了前へ移ったことを確認しました | なし（未対応） | 未対応 | S02がgrow・mkdir等の変更後に`msd-syncfs /data`を呼び、失敗を記録して非zeroを返します。変更なしなら省略します。総量の範囲は同じで、削減・規則への適合ではありません。発行worker・timerの実値、操作別の按分、progress、実機、既存SDの残存tableは未解決です |
| [powerfail-notify](../../board/cardputerzero/rootfs-overlay/usr/libexec/msd/powerfail-notify) | power-failのmdev eventでbackgroundの `sync` 後に `/data` を通常のmountでread-onlyへ切り替えます。BtrfsはSysRq-Uの対象外です | なし | 未対応 | 緊急退避の例外候補です。許容時間・実機event・表示は未確認で、mdev開始前の通知も保証しません。[Reviewの確認記録](../experiments/2026-11-28-data-boot-review.md)でSysRq-Uの要求と実mountのread-onlyを区別します |
| `/data` の常時rw | アプリや利用者が `/data` に作ったfileの更新に加え、ext4のmetadata・journalも永続書き込みになります | なし | 未対応 | 書き込み窓、roへの切替、`commit=`、discard等を、この調査だけで変更しません |

## LUKS2+Btrfsの設計時台帳（2026-11-26）

[現行設計](data-unlock.md)に対応する設計時の台帳を残します。PR Bでは[helper単体](data-unlock-helper.md)を実装し、PR C段1では上記の起動接続を実装しました。以下の「計画」は設計時の状態で、当時はQEMUと実SDの受入確認・書込み量の測定は未実施でした。既存台帳が20,000 byteを超えるため分割を検討し、今回は旧ext4経路・設計時の条件・現在の接続を比較できるよう一つに保ちます。

| 操作 | 書込み先と時機・理由 | progress・中断可否 | 状態・受入条件 |
|---|---|---|---|
| LUKS2 headerの検査と自動復旧 | helperの`crypt_load`が片側のheader損傷を検出すると、認識できるもう片側からheaderを復旧して書く場合がある。label・slot検査の前に起こり得るlibraryの動作 | 検査の開始前から経過秒と中断不可を英語表示する。read-onlyのzero確認とは別の処理 | PR Bのhelperでprogressを実装。hostのfileで片側損傷からの復旧を検査する。両側の判定不能やlibraryのI/O errorはformatへ進めず停止。S02への接続と実SDの確認はPR C以降 |
| 初期化前の固定範囲zero確認 | LUKS2 headerが無いときだけ、p7先頭からgenimageが作ったp7の固定長`N`までを読む。現在のp7容量には依存しない。`N`は512 MiB以上、PR Cで定数化。確認範囲にdataが残る領域を初期化しないため。SD書込みなし | 数秒〜数十秒かかり得るため、読取り済みbytes・総bytes又は割合と経過時間、読取りだけなので電源を切ってよい旨を英語表示 | 計画。通常のLUKS2起動では行わない。`N` bytes内の後方の非zeroと読取り失敗は停止。grow後・header書込み前の電断後も同じ`N`を確認 |
| 初期化開始とpartition grow | PIN2回とrecovery照合又はskip再確認の後だけ、p4/p7のtableを書き換える。初期化の中でdisk終端まで広げるため。`N`より後ろの拡張領域に古いdataがあっても初期化の対象とする | 拡張中の進捗又は経過時間と中断可否を英語で表示 | 計画。通常起動でgrowせず、resize2fs相当の毎起動経路を無くす。gate失敗前はwrite 0。暗号化前のdataは消去せず、LUKS等で上書きしない部分には古い平文が残り得る |
| LUKS2 format・slot 0登録 | 初期化中だけp7のheader・keyslot領域へpendingとPINで保護したvolume key等を書く。端末固有の暗号領域を作るため | formatの進捗又は経過時間を英語表示。電源断後は通常は次回に初期化をやり直すが、判定不能ならformatせず停止する旨も表示 | 計画。PIN平文はSDへ保存しない。LUKS2 headerが無い場合は、p7先頭からimageが作った大きさ`N`までに非zeroがあればformatせず停止。`N`より後ろは古いdataが残っても初期化の対象とする |
| recovery slot追加 | 初回設定のformat後にslot 1へ追加する。PIN slot無効化後も復旧可能にするため | keyslot追加中の経過時間と中断可否を英語表示 | 計画。recovery平文はSDへ保存せず紙などSD外へ保管。slot 1の追加失敗は停止 |
| Btrfs mkfs・directory作成 | mapping上にDUP・xxhash64のFSと`/data/etc`・`/data/msd-update`等を作る。初期化中だけ | mkfs・作成中の進捗又は経過時間と中断可否を英語表示 | 計画。利用者dataを作る通常起動はreadyまで禁止 |
| 同期とready更新 | FS変更の同期後だけLUKS2 labelをreadyへ更新し永続化する。中断した初期化を区別するため | 同期・完了処理中と電源断可否を英語表示 | 計画。同期又はlabel更新の失敗時は完了とせず停止。headerを識別不能なら自動再formatしない |
| 10回後のPIN slot消去 | RAM内の連続誤入力が10回になった時だけslot 0を消す。PIN経路を無効にする自動writeとして登録 | 消去中の経過時間と電源断可否、完了後はrecoveryが必要と英語表示 | 計画・自動writeの例外。利用者が採用した案A。slot 1を残し、最後のslotを消さない。削除失敗時は停止 |
| recovery後のPIN再設定 | recovery解錠後、新PIN2回の一致を確認してslot 0を消去・追加する。以後のPIN解錠を再設定するため | 再設定中の進捗又は経過時間と電源断可否を英語表示 | 計画。slot 1を維持し、volume key再暗号化はしない。中断でslot 0が無ければ次回もrecoveryへ進む |
| 解錠後のBtrfs mount・回復 | unlock後のmountに伴うmetadata、transaction、log replay等のwriteを含む。必要な回復を黙って無効化しないため | mount・回復・同期の間も進捗又は経過時間と電源断可否を英語表示 | 計画・回復writeの例外登録。発生量と終了時機は未測定。解錠後write 0やidle適合を仮定せずPR Cと実機で確認 |

PIN入力、回数counter、blocklist照合、recovery入力、診断logはRAMだけに置きます。空Enter、通常の誤入力ごとの回数更新、電源再投入時のcounter初期化ではSDへ書きません。PIN認証の`-EPERM`以外のmetadata・I/O・OOM等は回数に含めず、その場で止めます。recovery照合のskipは警告後の再確認を必須とし、完了前の中断で作り直したrecovery keyは旧keyを無効にすると表示します。

Btrfsの遅延transactionやidle、shutdownのwrite量は未確認です。表示終了後にもwriteがあれば未対応として残し、progressの処理区間に含めるか、追加の理由付き例外を判断します。scrub・balance等のbackground処理をこの計画で承認しません。実装PRで各行の書込み時機・量・画面・失敗時停止を検査してから状態を更新します。QEMUの観測を実SDのFTLや耐電断性の保証にしません。

## RAUC導入で追加する計画

[導入契約](rauc-update-contract.md)に従い、配置済みの処理と後続の計画を分けて記録する。
②の[観測](../experiments/2026-11-28-rauc-buildroot.md)はidleとversion/infoだけで、install・status・indexや実SDを保証しない。
RAUC 1.15.2のstatusはservice=false・conf未指定でも必須設定modeとなり、処理前に欠損した`/data/rauc`を作り得る。手動statusを無書込みとは扱わない。
backendのgetは修復せず、p1・slot・/dataにmkdirしない。mount用directoryだけをRAMの`/run/msd-rauc/p1`へ置く。setの保存前には三者照合と条件検査を行う。
readbackは署名済みの長さ・SHA-256から両imageを全長照合する。印・JSON・計数用file・pipeとinfoのdata-directoryはRAMだけに置く。infoに固定confを渡すだけでは永続directoryが作られるため、data-directoryを明示的に上書きする。
⑤bではRAUCを唯一のwriterとし、旧command・旧公開鍵・旧version path・旧tar生成を撤去した。
入口は同意後にRAMへbundleをコピーし、署名・版下限の検査、install、両imageの全長readback、trying保存、tryboot要求を同じRAM lock内で行う。
各段に英日併記の開始・完了・経過秒と中断可否を表示する。画像別のbyte率は未対応。⑥aで中断をinstall/readback終了まで保留し、trying保存開始後は受付を止める処理を接続した。
通常起動のS99は必要性の読取りだけを行い、必要な回復時だけlock・progressの下で保存する。
単体helperの呼出しを製品の更新入口として案内しない。fake argv・実host RAUC・hostの保存失敗と無書込みを検査し、QEMUの受入は[⑤bの記録](../experiments/2026-11-29-rauc-writer-switch.md)に分ける。実SDの電断は未確認である。
RAUCの自動mark-goodは利用者が始めた更新をhealth成功後に完結するためのwriteとして登録する。

| 対象 | 書込み先・時機・量の目安 | progressと見え方 | 状態・受入条件 |
|---|---|---|---|
| RAUC install | 通信前と署名済み版を示した書込み前の2回同意し、署名・版下限・manifest hashを固定した後だけinactiveのboot・rootfsへwrite。status/indexも操作中に保存 | callbackの段階・割合と経過秒を英日表示。割合はnetwork受信率ではない。SIGINT/SIGTERMはinstall終了まで保留し、その後は非0・非activate | ⑥aでHTTPS入口を追加。全量fallbackなし。target install・full/adaptiveの量比較は利用者確認後の別PR⑥b |
| 利用者によるRAUC status | 既存の`/data/rauc`がなければdirectoryを作成。FS metadataを含む量は未測定 | 利用者が明示実行。progress管理は未対応 | sourceで作成経路を確認。通常起動からは呼ばず、S99はtrying確認後のmark-goodに限る |
| read-back | 入口がRAMへ保存した検証済みmetadataで両imageの全長・hashを照合。URLは再取得しない。単体の旧file入力はRAMのdata-directoryでinfoする | 英日progressを表示。SIGINT/SIGTERMはreadback終了まで保留し、その後は非0・非activate | metadata・lock・log・読取り済みmarkerはRAMだけ。readback失敗からtryingへ進まない |
| status・adaptive index | `/data/rauc`。更新操作中にstatusと4 KiB block hash indexを生成・再利用。概算32 byte/4 KiB、FS metadata量は別 | 更新のprogress区間に含める | adaptive指定は実装済み。cold/warm/corruptの量は未確認。background再生成なし |
| custom backendのtrying | 両imageの同期・全長read-back後、`/data/rauc/bootstate`へ候補を保存。fsync・rename・directory同期とFSの量は未測定 | 試し起動と中断不可を英日表示。LCDは未確認 | ⑤b/⑥aで表示・中断制御を接続。印はRAMのみ。`set-primary`ではp1の確定primaryを書かない。get-primary/get-state/get-pendingは永続write 0 |
| health後の自動mark-good | tryingと実slotが一致しhealth成功後だけp1とp7を確定 | ⑤bで段階・経過秒と中断・電源断不可を英語表示 | 更新を完結する自動write。[③の実測](../experiments/2026-11-29-rauc-backend.md)は349,184 bytes、bootstate 23→22 bytes、新規fileなし。install履歴なしの値でstatus/index量とは別。実SD電断は未実施 |
| 内部版の永続下限 | 初回/data初期化中に`min-version`を実行中の版で作り、mark-good後に引上げる。`format=1`と`version=<正整数>`の2行 | 初期化・確定のprogress内。boot中は英語、起動後は英日 | ⑤bでboot coordinatorのinitとS99のraiseを接続。同値は無書込み、欠損・破損はcheck拒否。initは破損を上書きせず、raiseは下げない。一時file・fsync・rename・directory同期。実SD電断は未確認 |
| 起動時reconcile | 実行中の版が下限を超え、三者照合・p1 primaryが一致し、trybootでないときだけ引上げ | 同じRAM lock内の回復progressと電源断不可を英語表示 | ⑤bで接続。`--check`は必要0・不要1・不正2、既存/mntへp1をRO mountし、directoryを作らない。不要なら下限・RAM logとも無書込み。実SD電断は未確認 |

RAUCのevent log・download buffer・lock・一時fileはRAMへ置く。
ローカルとHTTPSの中断境界は共通とする。書込み前は中断し、install・readback中は実行中の段の終了まで保留する。
取消要求がなければtrying保存開始からtryboot要求まで受付を止め、「確定処理中・中断不可」と英日表示して最後まで進める。
TLS CAはROの公開CA store、CMS keyringは別fileである。HTTPS失敗から検証の無効化や全量downloadへ切り替えない。
index生成をbackgroundへ移す変更はない。実SD電断・idle writeとLCDの見え方は⑥aでは未確認である。
④aの公開CAと由来はbuild時にRO rootへ配置する。dev秘密鍵とbundle生成の作業fileはhostのoutputだけに置く。通常起動の処理は追加しない。手動info検証はdata-directoryをRAMへ上書きする。
非常駐の構成を計画し、service起動時のboot ID保存を持ち込まない。
LCD、起動完了後の対話toolの日本語fontと実SDのFTL writeは未確認で、QEMUの0件をその保証にしない。
実装PRで各行のwrite量・起動条件・表示・失敗時の動作を照合して状態を更新する。

## RAMに置いているもの

### /dataより前の入出力準備

[早期I/O](early-io.md)はS02より前に必要なmoduleだけを読み、firmware・keymapを読取り、
deviceの登録とdevtmpfsのinput symlinkを確認します。状態はtmpfsの`/run/msd-early-io/state`、
診断はconsoleとkernel logだけです。永続writeやPIN保存は追加しません。
準備期限は既定20秒で、開始・段階・待ち時間・成功失敗・中断可否を案Cに従って英語だけで表示します。
失敗時はS02のformat・fsck・mountへ進みません。QEMUのdevice不在は明示された試験状態へ分けます。
LCDにまだ表示できない間はconsole出力だけです。実機画面のprogress・中断可否・英語の可読性の適合確認は未対応で、入力・SD writeも未確認です。
この変更は既存S02の永続writeやprogressの未対応を解消するものではありません。

S02の末尾同期の成功・失敗表示も案Cに従って英語だけにします。実機LCDでの見え方は未確認です。
boot中の日本語fontの選定は行いません。この言語の決定はprogressの未対応を解消するものではありません。

2026-11-15のslot表示追加は、[03914の最終判断](../research/verification/session-decisions-2026-11-15.md#03914の判断と最終slot表示)に従います。`S98msd-ready`が`MSD/Linux ready`直前の別行に`Boot from slot A`/`Boot from slot B`、試し起動は` (try)`付き、不明は`Boot from slot ?`を表示します。この行の英語のみは当時、利用者が承認した限定例外でした。現在は上記の案Cとしてboot中の画面全体へ適用し、起動完了後の対話toolの画面は英日併記を維持します。既存のserial出力経路と利用可能な`/dev/tty1`へ表示し、tty1がなければ作成せずskipします。⑤bから読取り専用`msd-boot-info`でcmdline・DT・実rootを照合し、失敗時のfallbackはしません。追加の保存先はなく、既存の`/run/msd-ready`はRAMのまま、`/etc/issue`と永続storageは変更しません。LCD/firmware trybootは実機待ちです。

| 対象 | 置き場所 | 根拠 |
|---|---|---|
| `/var/log`、`/var/cache` | `/tmp`（tmpfs）へのsymlink | Buildrootのskeleton |
| `/var/tmp`、`/var/spool`、`/var/lib/misc` | `/tmp`へのsymlink | 生成rootfs。`/var/lib`全体がtmpfsという意味ではありません |
| `/var/run`、`/var/lock` | `/run`、`/run/lock`へのsymlink | 生成rootfs。daemonのpid、ifupdownのifstateもここです |
| `/tmp`、`/run`、`/dev/shm` | tmpfs | [fstab](../../board/cardputerzero/rootfs-overlay/etc/fstab) |
| `/etc` の変更 | overlayのupperが `/run/etc-overlay`（tmpfs） | [S03msd-etc-overlay](../../board/cardputerzero/rootfs-overlay/etc/init.d/S03msd-etc-overlay) |
| `/dev`、`/dev/log`、inputのsymlink | devtmpfs上のnode・socket | mdev、syslogd、cardputer-keyboard。SD上のdevice fileではありません |
| hwinfo、ready、keyboard処理 | `/run/msd/hardware`、`/run/msd-ready`、`/dev/input` | S97msd-hwinfo、S98msd-ready、cardputer-keyboard |
| watchdog、sysctl、keymap、module load | device・kernelの状態。pidや診断logは `/run`・`/tmp` | S01msd-watchdog、S02sysctl、S04msd-keymap、S10mdev、S11modules。SDへの保存処理ではありません |
| 更新の一時状態 | local bundleは`/run/msd-rauc/.update.*`。HTTPS/NBDはUID 201・RAM cache | [更新入口](rauc-update-entry.md)。永続writeは上のRAUC表 |

tmpfs自体は圧縮していません。2026-11-13にzram swapを実装し、memory pressure時にRAMのpageを圧縮して保持します。tmpfsの配置は変えません。[今回の記録](../experiments/2026-11-13-seedrng-zram.md)と[過去のQEMU実験](../experiments/2026-10-21-qemu-zram.md)を分けて参照します。

## daemon・任意実行toolの棚卸し

生成rootfsのinitは `rcS` がS番号順、`rcK` が逆順に呼びます。startup scriptと、binaryが存在するだけのtoolを分けます。任意のアプリが任意のpathへ書く動作まで網羅した保証ではありません。

| 経路 | 現行の到達条件と書き込み先 | 判定・残る範囲 |
|---|---|---|
| firewall | markerは/run | [S35](../../board/cardputerzero/rootfs-overlay/etc/init.d/S35nftables)。SD writeなし |
| syslogd / klogd | S01syslogdとS02klogdが起動。default引数は空で、klogd→syslogd→`/var/log/messages`、rotation先も同じdirectory | QEMUのprocess一覧で両daemonを確認。RAM配置を維持し、設定変更後の外部log先は再確認します |
| crond | S50crondが起動。既定は`/etc/cron/crontabs`、logはsyslog | jobなし。S03はRO etcとRAM upperを使い、data lowerは撤去済み。追加jobの保存先は別途審査します |
| utmp / wtmp / lastlog | `FEATURE_UTMP`・`FEATURE_WTMP`が有効。`/var/run/utmp` と `/var/log/wtmp` はRAM。BusyBoxのwtmp処理はfileを自動作成しません | lastlogを永続化するinitや専用daemonはありません。loginの実行とSDへの記録を同一視しません |
| DHCP / resolver | S45/S48のcache・log・profile・status・resolv.confはRAMのみ。永続writeなし | [DNS段1/2](network.md)は実装済み。静的anchorはrootfs。RFC 5011は未実装・作業中断中 |
| Wi-Fi保存 | 明示的な保存だけを将来/data/etc/msd-networkへ許可する[決定](product-decisions.md) | stage 3で実装。現在のsupplicantは空のRAM設定で保存しない |
| NTS・RTC | 同期markerも/run、統計無効。RTC無効時は手動設定待ち | STA_UNSYNC解除後のI2C更新。SD writeなし。実機未確認。[初回の期限と11分mode](time-sync.md) |
| SSH / host key / known_hosts | Dropbear・OpenSSH・PuTTYは製品未選択。`/etc/dropbear`、host key生成init、SSHのknown_hosts更新は現行経路にありません。[client限定比較](../experiments/2026-11-23-ssh-client-compare.md)はRAM内の別rootで実行しました | 未対応。clientの秘密鍵・known_hostsとserverのhost keyを分け、保存先・利用者の登録操作・progressを設計します。PuTTYのrandomseed更新も対象です。実験で永続writeの例外を承認したものではなく、鍵を毎回RAMで作る案も採用していません |
| shell history | BusyBox ashの保存機能は有効。既定HISTFILEは`$HOME/.ash_history`。muromiのHOMEは`/data/home/muromi` | 永続書込みの候補。保存時機・量・§10適合は未確認。HOME/HISTFILE変更とアプリの書込みも別途審査します |
| swap / zram / zswap | `CONFIG_ZRAM=y`、zstd backendとzsmallocもbuilt-in。S99msd-zramのbackground workerがPID 1のconsole getty／login／shell開始を待ち、1秒後にMemTotalの約50%をpriority 100でswaponします | 対応済み。QEMUでlogin prompt後の有効化と負荷時のswap使用を確認。圧縮はzstd優先、なければlzo-rle。writebackはkernelで無効にし、disk swapやbacking deviceを使いません。zswapも既定で無効です |
| core dump | `CONFIG_COREDUMP=y`、既定patternは `core`。QEMUのshellのsoft limitは0。kernelの初期RLIMIT_COREも0 | 任意のprocessがlimitと作業directoryを変えれば `/data` へcoreを書けます。全processのlimitsとcrash動作は未測定です |
| pstore / ramoops | kernel設定は有効。予約RAMを使い、SDへ回収するdaemonはありません | RAMの保持とSD永続化を区別します。panic・再起動後の回収は今回未測定です |
| atime / periodic metadata | `/data` は `noatime`、rootはSquashFS ro。tmpfsのrelatimeはRAMだけ。ext4 journal、resize、修復、`sync` は上表の経路です | atime・commit・flush・SD内部FTLを同じ量と扱いません。mount optionは変更していません |

## 任意のrootfs検査（設計のみ、2026-11-16）

[任意検査command設計](rootfs-integrity-check.md)は未実装です。利用者が開始した時だけ全mapped dataを読み、SDの全partitionへの書込みを禁止します。log・lock・中間値はRAMのみで、FECは読取り結果を訂正するだけです。slot修復・切替・再起動・boot flag変更を検査から自動実行せず、書込みの例外は追加しません。2秒以上かかり得るためbytes/割合/経過と中断可否を英日表示します。panic/restart modeの危険とPhase C判断待ち、EIO・中断・観測欠損を成功にしない扱いもリンク先で定義します。commandの間接writeと既存writerの区別、QEMUでの時刻付き計測、実機SD/LCD・電断は未確認で、この行は§10適合確認済みを意味しません。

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
