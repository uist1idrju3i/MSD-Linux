# 調査の前提・ハードウェア・候補

## 調査の目的と前提

M5Stack CardputerZero（Raspberry Pi CM0、BCM2837、RAM 512 MB、microSD）向けの MSD/Linux を検討するため、ハードウェア、Linux ディストリビューション、起動、ファイルシステム、更新方式を調べます。この記録でいう「ファームウェア」は Linux システムまたは OS イメージであり、MCU 向けファームウェアではありません。調査時点では実機を入手しておらず、ビルドと実測は未実施です。

## プロジェクトの設計条件

以下はプロジェクトの設計条件であり、外部資料で確認した事実とは区別します。

- 起動を数秒程度まで短縮することを目指し、電源断への耐性を重視する。読み取り専用 rootfs と A/B 更新を候補とし、常に 2 つ以上のシステムイメージを保持して失敗時に自動復旧できる方式を検討する。
- 起動後は CLI のみとし、GUI、回復モード、ブートメニューは必須にしない。CardputerZero の LCD、キーボード、音声、IMU、RTC、電池、Wi-Fi、Ethernet、IR、カメラなどの機能を維持する。
- M5 公式ドライバを前提にする。カーネルは LTS に限定せず新しいバージョンも比較し、PREEMPT_RT は対象外とする。カーネルを小さくし、デバイスの遅延読込みも検討する。
- カーネル圧縮、initramfs、btrfs の透過圧縮、SquashFS の配置順、読み取り専用構成での zram/zswap を調べる。カーネルログは SD に保存する案があり、開発中は ext4、電源断試験時は専用領域または pstore に切り替える方法を検討する。
- init、glibc/musl、Newlib、jemalloc 等のアロケータ、ユーザー領域の不要機能除去と遅延起動を比較する。将来の SSH/VPN も対象にする。
- Zephyr、Linux 系、Android、BSD 系、Debian、Arch、Buildroot、BusyBox、Yocto、Ubuntu Core、Minimal Ubuntu などを比較し、自作構成も検討する。一次資料の URL と、調査済み・未確認の区別を記録する。
- 実機到着後に開発へ移れるよう、起動測定、電源断試験、OTA、ハードウェア機能の確認方法を整理する。イメージ名の由来は [RESEARCH.md](../../../RESEARCH.md) を参照する。

## 未決の設計論点

| 論点 | 選択肢・条件 | 状態 |
|---|---|---|
| 起動完了の定義 | A: LCD にプロンプトが表示され、キー入力できるまで。B: init（PID 1）が終点マーカーを書き、LCD・キーボードはその後に遅延読込みする。C: 両方を測定する。 | 未決。遅延読込みと LCD・キー入力までを起動時間に含める定義は両立しない。 |
| 読み取り専用 rootfs | SquashFS は `-sort` で優先度の高いファイルを先頭に配置できる。EROFS は `-z` を指定した場合に圧縮され、`--sort` は tar 入力に適用される。実機で 2 構成を比較する案。詳細は[電源断対策の調査](../storage/README.md)を参照。 | 速度は未測定。 |
| init と libc | systemd 最小化＋glibc（M5 の udev ルール・unit を利用可能）、BusyBox init＋eudev＋musl 静的、自作 init（最終手段）。 | 全機能を維持する場合は glibc＋systemd が候補だが、起動時間は未測定。 |
| A/B 方式 | MBR＋tryboot/autoboot.txt＋RAUC custom、U-Boot 系（Mender・RAUC）、Rugix。GPT の採否も検討する。詳細は[更新方式の調査](../storage/README.md)を参照。 | Raspberry Pi の文書は tryboot を全モデルに適用すると説明するが、CM0 での動作、watchdog、復旧は未検証。FAT の boot 領域は単一障害点となる。 |
| カーネル版 | 6.18.y（VOLUNTARY を選択可能）と 7.2.y・7.3.y（PREEMPT は LAZY/FULL のみ）を比較する。7.1 以降の DRM API 変更と 7.3 の alias unmap 再適用も考慮する。詳細は[カーネル調査](../boot/kernel-comparison.md)を参照。 | CM0 の実機起動と M5 モジュールのビルドは未確認。 |
| 開発中ログ | 開発中は ext4 に書き、電源断試験時は専用領域または pstore に切り替える案。 | 完全 read-only 構成との両立と実装方式は未決。 |
| SSH/VPN | Dropbear または OpenSSH、WireGuard または OpenVPN を比較し、起動完了後に socket activation で開始する案。 | 未決。 |

## 未確認事項

- BCM2837（CM0）で tryboot、autoboot.txt、`kernel_watchdog_*` が動作するか。Raspberry Pi 文書は tryboot を全モデルに適用すると説明するが、CM0 の動作は未確認。確認先: https://www.raspberrypi.com/documentation/computers/configuration.html#tryboot
- 起動時間の基準値と最適化効果、SquashFS と EROFS、無圧縮と gzip カーネルの比較。実機で未測定で、公表値は条件が異なるため合算できない。
- A53 の Crypto Extension はオプション（Arm DDI 0501F）だが、BCM2837 に実装されているかの一次仕様と、SSH/VPN・耐量子鍵交換の CM0 実測は未確認。確認先: https://developer.arm.com/documentation/ddi0501/latest/
- 7.2/7.3 を CM0 で起動できるか、alias unmap の再適用が与える影響。コミットメッセージだけでは、RPi 3/4 の起動問題が解消したか判断できない。詳細は[カーネル調査](../boot/kernel-comparison.md)を参照。
- M5 の名称・ロゴを第三者が利用する場合の公式ルールは未確認。確認先: https://docs.m5stack.com/
- Kickstarter の期間・金額・更新内容は本体が HTTP 403 で、一部 SNS も本文を確認できていない。詳細は[最新動向](scope-and-hardware.md#9-最新動向2026-10-18-時点)を参照。
- OpenVPN 2.7.6 と OpenSSL 3.6.4 の実接続で ML-KEM（X25519MLKEM768）が使われるか。ソース確認のみで、実機・実接続は未実施。詳細は[SSH・VPN・鍵保管の調査](../security/ssh-vpn-and-keys.md)を参照。
- Raspberry Pi 3B+ の WP-1 ログにおける kernel の `Loaded` から `Device tree loaded` までの 2.63 s の内訳と、GPU 段のサイズ依存。実機未測定で、サイズ依存は推測。詳細は[起動・測定の調査](../boot/sequence.md)を参照。
- Newlib に Linux 用の sys ディレクトリがないか。sourceware のページを取得できず未確認。確認先: https://sourceware.org/newlib/

## 確認度と出典の扱い

| 表記 | 意味 |
|---|---|
| 一次 | 引用した公開の一次資料（公式文書、公開ソース、公開 API 等）で裏付けた事項。 |
| 二次 | 公開された二次資料・第三者記事・SNS に基づく事項。元の事実は独立に未検証の場合がある。 |
| 未確認 | 公開情報で裏付けていない事項、取得できなかった事項、または実機検証が必要な事項。確認先の公開 URL やファイルパスを併記する。 |
| 推測 | 事実から導いた推論または設計案。実装・測定済みの事実とは区別する。 |
| 取得できず | URL への GET で 403/404/タイトルのみ/接続不可となり、本文を確認できなかった状態。 |

数値には対象 SoC と測定条件（始点・終点）を併記し、条件の異なる数値を合算しません。コンポーネントのバージョンと日付を記録します。日付のない一次資料の確認は 2026-10-18 時点です。コミット固定 URL はそのハッシュ時点のファイルを指します。HTTP 200 でも本文未読の場合、本文の内容は裏付け済みとは扱いません。取得日は 2026-10-18（JST）です。

## 用語

| 用語 | 意味 |
|---|---|
| CM0 | Raspberry Pi の Compute Module 0。CardputerZero の SoC は BCM2837（Cortex-A53）、DT 名は `bcm2710-rpi-cm0`。 |
| tryboot / autoboot.txt | Raspberry Pi ファームウェアの「次回 1 回だけ別パーティションから起動」する機能と設定ファイル。 |
| A/B OTA | 2 面のシステム領域を交互に更新し、失敗時に前の面へ戻す方式。 |
| MBR / GPT | パーティション表の方式。 |
| SquashFS / EROFS | 読み取り専用の圧縮ファイルシステム（`mksquashfs` / `mkfs.erofs` で作成）。 |
| overlayfs | 読み取り専用の下層に書込み可能な上層を重ねる仕組み。 |
| M5IOE1 / TCA8418 | M5 基板の IO エキスパンダ（LCD の RST/BL、LED 等の親）/ キーボードコントローラ。 |
| SW_DET / powerfail_suo | 電源スイッチ検知（G6）/ それを使う M5 のカーネルモジュール。 |
| SysRq | カーネルの緊急操作（s=sync、u=読み取り専用で再マウント、o=電源断）。 |
| mini-UART / PL011 | BCM283x の 2 種類の UART（前者はコアクロック依存、後者は Bluetooth に割当）。 |
| KEX / ML-KEM / sntrup761 | SSH の鍵交換 / NIST 標準の耐量子 KEM（ML-KEM-768）/ OpenSSH 系で先行した耐量子 KEM。いずれも X25519 とのハイブリッド。 |
| alias unmap | arm64 でカーネル data/bss の線形マップ上の別名を unmap する変更。 |
| pstore / ramoops | 再起動後にクラッシュログを読む仕組み（RAM または専用領域）。 |
| pi-gen / rpi-image-gen | Raspberry Pi OS イメージ作成ツール / Raspberry Pi 公式のイメージ生成ツール（A/B の image-rota を含む）。 |
| RAUC / SWUpdate / Mender / Rugix | OTA 更新フレームワーク。 |
| Buildroot / Yocto | 組込み Linux のビルドシステム。 |
| glibc / musl | C ライブラリ。 |

---

## ハードウェア機能の対応表

詳しくは [hardware-spec.md](hardware-spec.md) を参照してください。

## 調査範囲

- Zephyr 26.04 LTS と Linux ベースの方式を比較し、Ubuntu Core 26、Minimal Ubuntu、Buildroot、BusyBox、Yocto、Debian、Arch、Android、BSD 系、OpenBIOS、自作構成などを調べます。候補チップとして ESP32 での Linux 実行可否、nRF9151 単体と Zephyr も対象にします。
- 起動短縮（Boot Naked Linux、buildroot-quickpi、カーネル圧縮、ブート ROM から kernel8.img までの段階）、電源断対策（btrfs、UBIFS、ext3/ext4、overlayfs、read-only-rootfs、SquashFS、tmpfs）、公式 CardputerZero リポジトリ、MBR/GPT を対象にします。
- 追加の確認事項は、read-only 構成での zram/zswap、LCD のみを使う場合の起動時間、実際には HDMI の表示ドライバの遅延読込みです。
- 調査時点ではコンパイル、実機測定、電源断試験を行っていません。数値は測定条件と対象 SoC を添え、異なる条件の結果を合算しません。

## 誤解されやすい前提と訂正

| 誤解されやすい記述 | 正しい内容 | 出典 |
|---|---|---|
| 映像出力は DisplayPort | 回路図と製品資料に示されているのは HDMI で、DisplayPort は確認できません。 | https://m5stack-doc.oss-cn-shenzhen.aliyuncs.com/1243/C154-CardputerZERO_SCH_V0.6.1_20260702.pdf （P10 J5。ページの再照合は未実施） |
| UBIFS を microSD で使える | UBIFS は NAND/MTD と UBI を対象とします。microSD/eMMC での利用可否はカーネル文書で確認してください。 | 未確認。確認先: https://github.com/torvalds/linux/blob/master/Documentation/filesystems/ubifs.rst |
| 公式イメージは約 2.1 秒で起動する | 【二次】2.1 秒は M5 の自己申告で、227 KB の独自小型カーネルを読む構成の「ARM 起動まで」です。公式イメージ全体の起動時間ではありません。 | https://github.com/CardputerZero/circle-boot-splash/blob/b80d7c6a537c09c1ca233aeffa9c2e8601b113df/app/cardputerzero-splash/BENCHMARK.md#L14-L21 |
| `powerfail_suo` は S→U→O を実行する | SysRq-U（読み取り専用で再マウント）に加え、バックライトと GPIO を操作します。`'s'`、`'i'`、`kernel_power_off()` はコメントアウトされています。 | https://github.com/m5stack/m5stack-linux-dtoverlays/blob/75518549a2640486f5d13ea72ca4935b198d7c20/modules/CardputerZero/powerfail_suo.c |

---

## 2. ハードウェア仕様

詳しくは [hardware-spec.md](hardware-spec.md) を参照してください。

## 3. 候補 OS 別の対応状況と起動時間

[この節の本文](scope-os-candidates.md#3-候補-os-別の対応状況と起動時間)へ移しました。

## 4. 除外・保留した項目と理由

[この節の本文](scope-os-candidates.md#4-除外保留した項目と理由)へ移しました。

## 8. 公式 OS・公式リポジトリの状況

[この節の本文](scope-official-history.md#8-公式-os公式リポジトリの状況)へ移しました。

- <a name="81-cardputerzeropi-genbranch-cardputerzero_v10head-791a9852026-10-08"></a>[8.1 CardputerZero/pi-gen（branch `cardputerzero_v1.0`、HEAD `791a985`、2026-10-08）](scope-official-history.md#81-cardputerzeropi-genbranch-cardputerzero_v10head-791a9852026-10-08)
- <a name="82-cardputer-zero-os--cardputer-zero-shell"></a>[8.2 cardputer-zero-os / cardputer-zero-shell](scope-official-history.md#82-cardputer-zero-os--cardputer-zero-shell)
- <a name="83-更新機構周辺ツール"></a>[8.3 更新機構・周辺ツール](scope-official-history.md#83-更新機構周辺ツール)

## 9. 最新動向（2026-10-18 時点）

[この節の本文](scope-official-history.md#9-最新動向2026-10-18-時点)へ移しました。

- <a name="91-公式"></a>[9.1 公式](scope-official-history.md#91-公式)
- <a name="92-コミュニティsns未確認"></a>[9.2 コミュニティ・SNS（未確認）](scope-official-history.md#92-コミュニティsns未確認)
