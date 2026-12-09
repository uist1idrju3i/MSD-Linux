# A/B 更新と書き込み領域

管理者が行うRelease保護と鍵の準備は [署名鍵の設定手順](RELEASE-SIGNING.md)、設計・未実装部分・確認結果は [Releaseの調査](research/release-client/release-security.md) を参照してください。RAUC bundleのCMS署名は、配布用SD image全体の署名ではありません。

## パーティション構成

SD カードは MBR 形式です。p4 を拡張パーティションにし、p5 以降を論理パーティションとして配置します。

| 番号 | 用途 | 内容 |
|---|---|---|
| p1 | 起動選択、FAT 16 MiB | `autoboot.txt` と `bootcode.bin` |
| p2 | ブート A、FAT 64 MiB | p3 と同一の boot image。`config.txt` が A 用 cmdline を選択 |
| p3 | ブート B、FAT 64 MiB | p2 と同一の boot image。`config.txt` が B 用 cmdline を選択 |
| p4 | 拡張パーティション | p5〜p7 を格納 |
| p5 | rootfs A、SquashFS 256 MiB | A 用 rootfs |
| p6 | rootfs B、SquashFS 256 MiB | 初期イメージでは A と同一 |
| p7 | 初期512 MiBのzero領域 | 初回設定でLUKS2とBtrfsの`/data`を作成 |

p1 を初期ブートパーティションとして使い、`autoboot.txt` を置く構成です。BCM2837 のブートフロー資料では ROM が SD などのブート元から `bootcode.bin` を探すと説明されているため、これも p1 に含めます。公式資料の A/B 例は、p1 に `autoboot.txt`、p2/p3 に firmware と kernel を置いています。ブート可能な FAT パーティションには `start.elf` が必要とされるため、p2/p3 に `start_cd.elf` と `fixup_cd.dat` を配置する設計です。

p1 には `autoboot.txt` と `bootcode.bin` の2ファイルだけを置きます。公式資料は p1 に追加の firmware ファイルが必要とは明記していません。p1 に bootcode を置く根拠と資料の限界は上記のとおりで、実機での確認が必要です。

初期の `autoboot.txt` は次のとおりです。

```ini
[all]
tryboot_a_b=1
boot_partition=2
[tryboot]
boot_partition=3
```

資料では `boot_partition` は 1 始まりで、`autoboot.txt` は初期ブートパーティションに置く仕様です。p2/p3 の共通 boot image に A/B 両方の cmdline を含め、`config.txt` の `[boot_partition=2]` / `[boot_partition=3]` 条件で選択します。A は `/dev/mmcblk0p5`、B は `/dev/mmcblk0p6` を指す設定です。Raspberry Pi の資料にも、同じ boot image を使い、`config.txt` の条件で cmdline ファイルを選ぶ例があります。

参照資料は Raspberry Pi の [autoboot.txt と A/B 更新](https://www.raspberrypi.com/documentation/computers/configuration.html#autoboot-txt) と、リポジトリ外にある `documentation/asciidoc/computers/raspberry-pi/bootflow-legacy.adoc` です。後者は BCM2837 の ROM がブート元を調べて `bootcode.bin` を読み込む流れを説明していますが、「最初の FAT パーティション」と明記した記述は確認できませんでした。p1 への配置は、初期ブートパーティションを selector とし、SD の先頭に置く構成として採用しています。実機での起動確認が必要です。

## 更新する前に

**現行実装を説明する開発用手順です。実機のtryboot・自動復帰・更新中の電源断は未確認です。**
[導入手順](INSTALL.md)のSD全体の書き込みはA/B更新とは異なり、`/data`も失います。

旧writer・旧公開鍵の端末は、別媒体へバックアップしてからSD imageを焼き直してください。
旧tarからRAUCへの自己移行、旧ext4からLUKS2とBtrfsへの変換、dataの引継ぎは実装していません。
新しいimageの初回設定では、progressの表示中に`rauc-version init`が`/data/rauc/min-version`を作ります。
通常起動では初期化しません。下限が無い・壊れている場合に、利用者が値を作って拒否を迂回する手順は案内しません。

- `/data`の重要なデータを退避し、安定した電源と復旧用のPC・カードを用意します。A/Bは共有データや設定まで巻き戻しません。
- 信頼する発行者の通常fileの`.raucb`、または本repoの公開Release assetのtag指定URLを用意します。token・private release・最新版検索・stdin・旧tar・別名command・`--allow-downgrade`は扱いません。
- HTTPSは接続済みnetwork、DNSと、このbootでのNTS同期を必要とします。入口は通信前に同期状態を検査し、不足なら拒否します。更新command自身はnetworkを設定せず、時計も補正しません。NTS同期は別の時刻serviceが行います。proxy対応はありません。TLS CAとCMS署名CAは別です。CMSの署名時刻設定でTLSの時計検証を省略しません。
- `cat /usr/lib/rauc/key-origin`を確認します。`dev`は開発用CAで、本番配布の認証ではありません。別のbuild出力では開発CAが異なる場合があり、対応しないbundleは拒否されます。
- [CAの照合手順](RAUC-PKI.md)に従い、ROの`/usr/lib/rauc/ca.pem`と信頼する公開CAを照合します。秘密鍵を端末へ置かず、署名エラー時にCAをbundle側のものへ差し替えません。
- bundleを`/data/update.raucb`などに配置し、`df -h /data /run`を確認します。検証からinstallまで同じ内容を使うため、入口はbundleをprivateなRAM directoryへコピーします。コピー失敗時はslotへ進みません。ただし、その後のRAUCの作業メモリを予約する仕組みはなく、install中にも資源不足で失敗し得ます。512 MiB機で最大slot相当のbundleを扱える保証ではありません。

公開SemVerと内部更新番号は別です。内部版はtag commitの`%ct`を使う10進の正整数で、ROの`/usr/lib/msd/version`に置きます。
Release buildで`MSD_UPDATE_VERSION`を上書きせず、SemVer文字列も渡しません。[Release対応表](releases/README.md)を参照してください。

## 更新の流れ

管理用consoleで次を実行し、通信前と署名済み版を表示した書込み前の2回、`y`で同意します。ローカルでも2回です。非対話の呼出しは拒否します。
`--test-confirm`は明示的なhost/QEMU試験用optionで、通常の操作には使いません。

```sh
/usr/libexec/msd/msd-boot-info
cat /usr/lib/msd/version
cat /data/rauc/min-version
df -h /data /run
msd-rauc-update install /data/update.raucb
```

HTTPSでは最後のcommandを次へ替えます。`v0.1.0`は明示tagの例で、公開済みassetの存在を保証するものではありません。

```sh
msd-rauc-update install https://github.com/uist1idrju3i/MSD-Linux/releases/download/v0.1.0/msd-update.raucb
```

tagとasset名は英数字・ピリオド・下線・ハイフンに限ります。query・fragment・percent escape、`latest`は拒否します。
URLのbundle全体をRAMへdownloadする経路や、Range失敗時の全量fallbackはありません。

入口は`/run/msd-rauc/update.lock`を単独で取得し、cmdline・DT・実rootの三者照合を行います。
試し起動中なら拒否します。署名と版の検査は固定のconf・keyringを使い、infoの作業先もRAMへ切り替えます。
`rauc-version check`は、実行中の版以下、または永続下限より小さい版を拒否します。
同じ版も拒否し、下限と同じでも実行中より大きければ受け付けます。下限の欠損・破損・読取り失敗も拒否します。

検査済みmanifestのhashをinstallへ固定し、差替えならslotのwrite前に拒否します。
RAUCがinactiveのbootとrootfsを書いた後、`rauc-readback`が保存済みmetadataの長さとSHA-256で全長照合します。URLは再取得しません。
成功したときだけbackendがtryingを保存し、`reboot '0 tryboot'`を要求します。独立した`try`操作はありません。
各段とRAUC callbackの段階・割合、経過時間、中断可否を英日表示します。割合はnetwork受信率ではありません。
書込み前のSIGINT/SIGTERMは中断します。install・readback中は要求を保留し、その段の終了後、非0・非activateで終えます。
trying保存からtryboot要求は「確定処理中・中断不可」と表示し、ローカルでもHTTPSでも取消を受け付けません。電源は切らないでください。
403・Range不可の200などの通信失敗ではactivateしません。429のRetry-Afterは最低1秒、最大30秒まで待ち、30秒超は短縮せず失敗します。各要求のretryは最大5回です。
失敗したらconsoleの英日表示を保存し、network・時計・版・署名・空き容量を確認して元のtag URLから再実行してください。TLS・署名検証は無効にしません。
RAMの一時metadataとlogは終了時に削除します。失敗したinstallやreadbackからtrybootへ進むことはありません。

⑥aはhost試験と製品buildの段階です。⑥bのQEMU install・故障注入・測定は利用者の確認後、別PRで行います。実機の電断・firmware tryboot・LCD表示は未確認です。

## 試し起動と確定

`S98msd-ready`は読取り専用の`msd-boot-info`を使ってslotと`(try)`を表示します。
試し起動では`S99msd-health`がpendingの一致、ROのSquashFS、`msd-data-boot health`、ready markerを検査します。
合格するとRAUCの`status mark-good booted`だけでp1のprimaryを確定し、その後に`rauc-version raise <実行中の版>`で下限を引き上げます。
利用者による周辺機能の確認を待つ仕組みではありません。確定・回復の表示だけは承認済みの案Cに従い英語です。

```sh
/usr/libexec/msd/msd-boot-info
/usr/libexec/msd/rauc-bootloader get-primary
cat /data/rauc/bootstate
cat /data/rauc/min-version
cat /usr/lib/msd/version
```

primaryが実行中のslot、tryingが空、下限が実行中の版になったことを確認します。
確定してもその起動中のDTは`tryboot=1`のままです。通常の`reboot`後も新slot・`tryboot=0`で起動するか確認してください。
通常起動は`rauc-version reconcile --check`だけで必要性を調べ、不要なら下限やRAM logを作成・更新しません。
mark-goodと下限の保存の間で中断した場合は、試し起動でなく、実行中のslotがp1のprimaryと一致するときだけ回復します。
回復が必要なときは更新と同じRAM lockを取り、英語のprogressの表示中に`reconcile`を行います。

未確定のまま通常再起動すると旧slotへ戻す設計ですが、firmwareが起動停止を検出して即再起動する保証ではありません。
watchdog有効前の停止や実SDの障害では電源操作や別媒体が必要になり得ます。旧slotでも共有`/data`は戻りません。
下限は通常の永続fileであり、耐改ざん領域のanti-rollbackでも、全SDの交換や保存状態の巻き戻しを防ぐ仕組みでもありません。

## 書き込み可能な領域

rootfs は Zstandard 圧縮 SquashFS で読み取り専用です。fstab が tmpfs としてマウントするのは `/dev/shm`、`/tmp`、`/run` です。`/var` 自体は tmpfs ではありません。Buildroot の skeleton では `/var/cache`、`/var/log`、`/var/spool`、`/var/tmp` が `/tmp` 配下を指し、`/var/lock`、`/var/run` が `/run` 配下を指します。`/var/lib/misc` も `/tmp` 配下を指します。

`S02msd-data`だけがLUKS2を解錠し、`/dev/mapper/msd-data`上のBtrfsを`/data`へmountします。fstabに`/data`行はありません。data・metadataともDUP、checksumはxxhash64、mount optionは`rw,nosuid,nodev,noatime,compress=zstd:3,ssd,space_cache=v2`です。DUPは同じSD内の2copyであり、別媒体へのバックアップの代わりにはなりません。ext4のfsck・mkfsや旧filesystemの再利用は行いません。

`/etc` は overlayfs で構成します。`/etc` と `/data/etc` を lower layer、`/run` 上の tmpfs を upper/work layer とするため、通常の `/etc` への変更は再起動で消えます。再起動後も残す設定ファイルは `/data/etc` に保存してください。サービスがその場所を直接参照しない場合は、個別の bind mount などを追加します。公開CAと由来は`/usr/lib/rauc/`、実行中の版は`/usr/lib/msd/version`に置きます。いずれもROで、`/etc` overlayの外です。永続下限は`/data/rauc/min-version`で、初期化・確定・必要な回復のときだけ保存します。

p7は初期imageで512 MiB（536,870,912 bytes）のzero領域です。初回設定のPIN入力とrecovery保管・照合後に限り、`msd-data-partition-grow`でp4とp7を拡張し、LUKS2とBtrfsを作成します。`ready`の通常起動やA/B更新ではgrowしません。`resize2fs`は呼ばず、初期化に失敗すると起動を止めます。未知の非empty領域はformatしません。状態の分類と復旧方法は[/dataの設計](design/data-unlock.md)を参照してください。実機での拡張は未確認です。

## 検証範囲

GitHub Releasesを端末から取得して更新するclientは未実装です。下表は既存A/B処理の検証範囲であり、新しい配信・metadata検証を含みません。候補比較と実装前の条件は[端末自己更新の設計](research/release-client/README.md)にあります。

| 方法 | 確認する内容 | 制約 |
|---|---|---|
| `tests/rauc-update/run.sh`、`tests/rauc-backend/run.sh` | 入口のlock・同意・拒否・段ごとの失敗、readbackとboot状態、版下限・health・回復 | hostの一時directoryとstub。実SDの電断耐性は確認しない |
| [RAUC writer受入](experiments/2026-11-29-rauc-writer-switch.md) | dev署名bundleによるA→B→A、healthと下限、拒否時のslot write counter | QEMUのDT・rootを明示する。実firmwareのtrybootではない |
| `board/cardputerzero/qemu/test-ab.sh` | QEMU で p6 を rootfs として起動し、marker と login prompt を確認 | 検出後に QEMU を停止する。GPU firmware の tryboot は実行されず、firmware の A/B 選択や自動フォールバックを確認しない |
| CardputerZero 実機 | firmware tryboot、rootfs 起動、watchdog、更新中の電源断、LCD・キーボード | 実機での検証が必要 |

## 電源スイッチに関する未対応事項

`vendor/m5stack-linux-dtoverlays/modules/CardputerZero/cardputerzero-v5-overlay.dts` の `powerfail` node は GPIO 6 の falling-edge IRQ を `cardputerzero,powerfail-suo` driver に渡します。確認した overlay には gpio-keys または userspace input event の定義がありません。driver の `powerfail_suo.c` は SysRq-U を実行し、backlight と disabled GPIO を扱います。既存 IRQ と競合する userspace handler は追加せず、入力イベントの仕様が確認できるまで TODO とします。
