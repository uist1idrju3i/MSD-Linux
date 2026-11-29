# A/B 更新と書き込み領域

管理者が行うRelease保護と鍵の準備は [署名鍵の設定手順](RELEASE-SIGNING.md)、設計・未実装部分・確認結果は [Releaseの調査](research/release-client/release-security.md) を参照してください。以下のmanifest署名は、配布用SD image全体の署名ではありません。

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
| p7 | `/data`、ext4 64 MiB | 更新状態と永続データ |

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

**現行実装を説明する開発用手順です。実機のtryboot・自動復帰・更新中の電源断は未確認です。** [導入手順](INSTALL.md) のSD全体の書き込みはA/B更新とは異なり、`/data` も失います。

この手順は、現行のLUKS2とBtrfsで`/data`を初期化済みのカードだけを対象にします。
**旧ext4の`/data`を持つカードはA/B更新せず、別媒体へバックアップしてから[カード全体を新規導入](INSTALL.md)してください。** 移行・変換・data引継ぎは実装していません。旧ext4のまま新slotを試験起動すると、S02が不明な非empty領域として停止し、readyや自動commitへ進みません。

- `/data` の重要なデータを別の媒体へ退避し、安定した電源と復旧用のPC・カードを用意します。A/Bは共有データや設定の変更まで巻き戻しません。
- 端末に配置された公開鍵に対応する `msd-update-bundle.tar` を用意します。自分で構築した場合は `output/images/` に生成されます。現行の `msd-cardputerzero-build` artifactはSD image等を保存しますが、更新tarは保存しません。Releaseからの自動ダウンロードも未実装です。
- `cat /usr/share/msd-update/key-origin` で由来を確認します。`development` は開発用鍵であり、本番配布の認証ではありません。未指定なら別のbuild出力で別の開発鍵になる場合があり、対応しないbundleは既存端末で拒否されます。
- 公開鍵のDER表現のSHA-256を、信頼する発行者の公開鍵fingerprintと照合します。秘密鍵を端末にコピーせず、署名エラー時に公開鍵をbundle側のものへ差し替えたり、検証を迂回したりしません。

  ```sh
  openssl pkey -pubin -in /usr/share/msd-update/update-key.pem -outform DER |
      openssl dgst -sha256
  ```

- bundleを手元で `/data/update.tar` に配置し、`df -h /data /tmp` で空き領域を確認します。現在はtarを一時ディレクトリへ展開して検証するため、保存先だけでなく通常tmpfsの `/tmp` にも展開分が必要です。512 MiB機で最大slot相当のbundleが扱える保証ではありません。

公開SemVerと、現行manifestの10進整数の更新番号は別です。対応は承認済みで、内部更新番号はtag commitのcommit時刻です。対応表は[Release対応表](releases/README.md)を参照してください。SemVer文字列を現行 `MSD_UPDATE_VERSION` に渡しません。

## 更新の流れ

`msd-update status` は `/proc/device-tree/chosen/bootloader/partition` と `tryboot` を読み、現在の A/B スロットと試験起動中かどうかを表示します。値は 32 bit big-endian です。BusyBox の `od` には `--endian=big` がないため、`od -An -v -t x1` でバイト列を読み、16 進数として変換します。

以下は端末に残っている旧msd-update経路の説明です。④b以降の[保護された署名job](RELEASE-SIGNING.md#3-tagと署名jobの実行)はRAUCの.raucbだけを署名し、旧tarは配布しません。旧版の端末はSD imageを焼き直します。msd-update本体と旧公開鍵、S99の旧経路は、次の④cのwriter切替え時に削除します。

post-imageは開発鍵または互換用の秘密鍵を使う場合、`output/images/msd-update-bundle.tar`を生成します。`MSD_UPDATE_PUBLIC_KEY`だけを指定すると署名なしの3 fileの`msd-update-bundle.unsigned.tar`を作りますが、現在のrelease workflowはこれに署名しません。旧経路が受理するbundleは次の4 fileで、`manifest.sig`は`manifest`のEd25519署名です。未署名tarやRAUCの.raucbをmsd-updateへ渡しても受理されません。

```text
rootfs.squashfs
boot.vfat
manifest
manifest.sig
```

`manifest` の 1 行目は `version <番号>` で、2 行目以降は `sha256sum` と同じ形式の各イメージの SHA-256 です。番号は 10 進の整数とし、build ごとに増加させます。post-build では環境変数 `MSD_UPDATE_VERSION` を使います。未指定時は本リポジトリの HEAD の commit 時刻（UNIX 時間）を採番に使う仕様です。同じ番号の保存先は rootfs の `/usr/share/msd-update/version` です。

```text
version 1761400000
<SHA-256>  rootfs.squashfs
<SHA-256>  boot.vfat
```

同一の `boot.vfat` を p2 と p3 のどちらにも使います。両方の cmdline を含み、選択中の boot partition に応じて root を p5 または p6 に切り替えます。`install` はこの boot image を非アクティブなブートパーティションへそのまま転送するため、同じ bundle を A/B のどちらにも適用可能です。

端末の管理権限で一行ずつ実行します。`install` が正常終了しなければ止め、`try` は実行しません。ほかの更新処理と同時に実行しないでください。

```sh
msd-update status
msd-update install /data/update.tar
msd-update try
```

`install` は稼働中の rootfs/boot を維持し、非アクティブスロットを更新先にする処理です。bundle のメンバー名、署名、SHA-256 を確かめ、`manifest` の番号を稼働中の `/usr/share/msd-update/version` と比べます。番号が稼働中より小さい bundle と、番号のない bundle は、既定では書き込まずに拒否します。古いバージョンへ戻すときだけ、`--allow-downgrade` を付けてください。番号が同じ bundle は受け入れる仕様です。確認後、`dd conv=fsync` でイメージを転送します。同じバイト数を読み戻し、ハッシュが一致することを確かめます。双方の検証後、`/data/msd-update/installed` に試験対象を記録する流れです。

`try` は検証済み更新の状態ファイルと `autoboot.txt` のスロット指定が一致する場合だけ、`reboot '0 tryboot'` を実行します。firmware は p1 の `[tryboot]` で指定されたブート領域を一度だけ選びます。次回の通常起動では tryboot が解除されるため、試験中に再起動しても未コミットの更新へ固定されません。

試験起動でもPIN入力によるLUKS2の解錠が必要です。S02の入力待ちには期限を設けず、watchdogの給餌を続けるため、PIN待ちだけでは自動復帰しません。

tryboot 中に rootfs が SquashFS、`/run/msd-ready` marker が存在し、`msd-data-boot health` が成功するかを確認するのが `S99msd-health` の役割です。health は正しい `msd-data` mapperのBtrfs mountを検査し、別deviceのBtrfsやext4を拒否します。条件成立後は `msd-update commit` が p1 を読み書き可能でマウントし、`autoboot.txt.new` を書いてから `autoboot.txt` への rename を実行します。BusyBox の `fsync` applet で新しいファイルと p1 のディレクトリを同期し、rename 後に p1 と更新状態のディレクトリを同期します。確認に失敗すると設定を変えずに通常再起動し、旧スロットに戻る設計です。S02で停止した場合には後続のhealth処理へ進みません。

## 試験起動後と失敗時

`S99msd-health` は前述の条件が成立すると自動でcommitします。LCD・キーボード・Wi-Fi等の全機能を検査する処理でも、利用者の承認を待つ処理でもありません。成功した場合は、次を確認します。

```sh
msd-update status
cat /data/msd-update/committed
test ! -e /data/msd-update/installed
```

`committed` の値はboot partitionの番号2または3です。`status` の `partition` と一致するか確認します。`commit` は起動時のDTを変更しないため、その起動中は `tryboot=1` が続きます。通常の `reboot` 後も新しいslotで起動し、`tryboot=0` か確認します。現在の自動health処理を無効にして手動commitする手順は案内しません。

未commitで通常再起動すると旧スロットへ戻す設計です。ただし、起動停止そのものをfirmwareが検出して即座に再起動する保証ではありません。watchdogが有効になる前の停止や実SDの障害は、電源操作や別媒体での復旧が必要になり得ます。旧slotへ戻っても共有の `/data` は以前の内容に戻りません。失敗した状態、console出力、更新番号、鍵fingerprintを保存し、検証やDTの読み取りを試験用の環境変数で迂回しません。

`--allow-downgrade` は復旧のための例外であり、通常の手順には入れません。現行仕様は稼働中より小さい番号と番号なしを既定で拒否し、同じ番号は許可します。耐改ざん領域で記録するanti-rollbackではなく、全SDの交換や稼働中の状態の巻き戻しを防ぐ仕組みではありません。

## 書き込み可能な領域

rootfs は Zstandard 圧縮 SquashFS で読み取り専用です。fstab が tmpfs としてマウントするのは `/dev/shm`、`/tmp`、`/run` です。`/var` 自体は tmpfs ではありません。Buildroot の skeleton では `/var/cache`、`/var/log`、`/var/spool`、`/var/tmp` が `/tmp` 配下を指し、`/var/lock`、`/var/run` が `/run` 配下を指します。`/var/lib/misc` も `/tmp` 配下を指します。

`S02msd-data`だけがLUKS2を解錠し、`/dev/mapper/msd-data`上のBtrfsを`/data`へmountします。fstabに`/data`行はありません。data・metadataともDUP、checksumはxxhash64、mount optionは`rw,nosuid,nodev,noatime,compress=zstd:3,ssd,space_cache=v2`です。DUPは同じSD内の2copyであり、別媒体へのバックアップの代わりにはなりません。ext4のfsck・mkfsや旧filesystemの再利用は行いません。

`/etc` は overlayfs で構成します。`/etc` と `/data/etc` を lower layer、`/run` 上の tmpfs を upper/work layer とするため、通常の `/etc` への変更は再起動で消えます。再起動後も残す設定ファイルは `/data/etc` に保存してください。サービスがその場所を直接参照しない場合は、個別の bind mount などを追加します。更新鍵、鍵の由来、最低更新番号は `/usr/share/msd-update/` に置きます。このディレクトリーは `/etc` を対象とする overlay の外にあるため、`/data/etc` の内容で上書きされません。

p7は初期imageで512 MiB（536,870,912 bytes）のzero領域です。初回設定のPIN入力とrecovery保管・照合後に限り、`msd-data-partition-grow`でp4とp7を拡張し、LUKS2とBtrfsを作成します。`ready`の通常起動やA/B更新ではgrowしません。`resize2fs`は呼ばず、初期化に失敗すると起動を止めます。未知の非empty領域はformatしません。状態の分類と復旧方法は[/dataの設計](design/data-unlock.md)を参照してください。実機での拡張は未確認です。

## 検証範囲

GitHub Releasesを端末から取得して更新するclientは未実装です。下表は既存A/B処理の検証範囲であり、新しい配信・metadata検証を含みません。候補比較と実装前の条件は[端末自己更新の設計](research/release-client/README.md)にあります。

| 方法 | 確認する内容 | 制約 |
|---|---|---|
| `tests/msd-update/run.sh` | DT 値の読み取り、commit の拒否条件、2↔3 の切り替え、bundle の署名と SHA-256 の検証、番号の比較と `--allow-downgrade`、非アクティブスロットへの書き込み | 一時ディレクトリ上のホストテスト。実デバイスの電源断耐性は確認しない |
| `board/cardputerzero/qemu/test-ab.sh` | QEMU で p6 を rootfs として起動し、marker と login prompt を確認 | 検出後に QEMU を停止する。GPU firmware の tryboot は実行されず、firmware の A/B 選択や自動フォールバックを確認しない |
| CardputerZero 実機 | firmware tryboot、rootfs 起動、watchdog、更新中の電源断、LCD・キーボード | 実機での検証が必要 |

## 電源スイッチに関する未対応事項

`vendor/m5stack-linux-dtoverlays/modules/CardputerZero/cardputerzero-v5-overlay.dts` の `powerfail` node は GPIO 6 の falling-edge IRQ を `cardputerzero,powerfail-suo` driver に渡します。確認した overlay には gpio-keys または userspace input event の定義がありません。driver の `powerfail_suo.c` は SysRq-U を実行し、backlight と disabled GPIO を扱います。既存 IRQ と競合する userspace handler は追加せず、入力イベントの仕様が確認できるまで TODO とします。
