# data初期化・解錠の書込み監査台帳

[親文書へ戻る](write-policy.md)。条件・理由・失敗記録を含め、本文を節単位で移しました。

DNS段階3の`/data/msd-dns/root.key`保存は初期化ではなく、更新の同意後のprogress窓に限るserviceの操作です。
[service台帳](service-write-audit.md)と[受入れ](../experiments/2026-12-13-dns-stage3-timefix.md)に条件とQEMU確認を記録しました。
このbranchでは実装済みですが、実SDの耐電断性と実機表示は未確認です。

## Wi-Fi段階3の保存（QEMUと実機を区別）

保存先は`/data/etc/msd-network/profile`の1件だけ。
明示操作の同意後だけ一時file、rename又はunlink、directory同期を行い、
progress中にsyncfsでBtrfsのtransactionを待つ。
読込み時・通常接続時・取消時に作成や掃除を行わない。
QEMUのprogress中の増分は、WPA2保存880 sectors、SAE保存608 sectors、削除は各472 sectorsだった。
いずれも終了後40秒は全partitionで0。loader・自動接続・非保存操作も0だった。
有線待機・故障停止・強制停止と失敗も[追加受入れ](../experiments/2026-12-15-p1-wifi-persist-acceptance.md)へ条件別に記録する。
この変更で通常mountのmetadata書込みや実SDのFTLまで解決したとは扱わない。
BtrfsのCoWとSDのFTLによる残存は物理消去を保証できず、保護はLUKS2に依存する。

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

現在はGPIO6の電源断通知時に限り、既存の同期に続いてSysRq-UがBtrfsを読み取り専用にし、残るtransactionを確定します。
緊急処理のため進捗表示は追加せず、ユーザー空間の通知と通常の再マウントも維持します。
[QEMU試験](../experiments/2026-12-27-powerfail-btrfs-sysrq.md)を参照。実機での処理時間と書き込み量は未測定です。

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
