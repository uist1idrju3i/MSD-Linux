# MSD/Linux

[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/uist1idrju3i/MSD-Linux)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo/msd-linux-logo-dark.svg">
    <img src="docs/logo/msd-linux-logo.svg" alt="MSD/Linux のロゴ。濃藍の円の中で室見川の流れが青海波の博多湾へ注ぐ。" width="480">
  </picture>
</p>

MSD/Linux は Muromi Software Distribution / Linux の略で、開発場所の近くを流れる福岡県の室見川から名前をとりました。名付け方は SSD/Linux にならっています（[名前の由来](docs/logo/README.md#名称)）。M5Stack CardputerZero 向けの Linux OS を開発しています。

公式サイト: <https://muromi.moe/>

## 目的

CardputerZero を、電源を入れたらすぐに使えて、乱暴に扱っても壊れない、ポケットに入る Linux 端末にすることが目的です。標準版と Lite 版をひとつのイメージでサポートし、LCD のテキストコンソールと内蔵キーボードで操作する CLI を提供します。

### 設計の柱

次の 6 つを同時に満たすことを目指します。どれか 1 つのために、ほかを大きく損なう変更は採りません。

| 柱 | 方針 | 主な手段 |
|---|---|---|
| すぐ使える | 電源を入れてからキーボード入力を受け付けるまでの時間を短くします。終点の定義と測定方法は RESEARCH に従い、改善は実測で確かめます。 | firmware とカーネルの設定の最適化、起動に不要なドライバの遅延ロード、軽量な init |
| 電源断で壊れない | 電池切れやケーブルの抜けでいつ電源が落ちても、次の起動で同じ状態に戻れるようにします。 | 読み取り専用の SquashFS rootfs、書き込みを LUKS2上のBtrfs `/data` に限定、microSD の消去単位を考慮したパーティション配置 |
| 更新に失敗しても戻れる | 新しいイメージは試験起動し、ヘルスチェックに合格したときだけ確定します。起動できなければ、前のスロットへ自動で戻ります。 | A/B の 2 スロット、Raspberry Pi firmware の `tryboot` と `autoboot.txt`、RAUCと`msd-rauc-update` |
| ハードウェアをすべて使える | 速さや軽さのために機能を削りません。LCD、キーボード、音声、センサー、RTC、電池、IR、カメラ、無線、USB、Ethernet、HDMI、拡張端子を利用できる状態に保ちます。 | 起動に必須のものだけ組み込み、ほかはモジュールとして必要時に読み込む |
| 費用に見合うセキュリティ | OpenBSDの最小特権・特権分離と放棄・多層防御・安全な既定値・単純さを設計の基本にします。取り外せるmicroSDと、独立した起動時の信頼点を確認できていないBCM2837を前提に脅威を分け、効果・起動時間・メモリ・保守費用を測って採用します。 | 署名更新、module署名、RO rootfsとmount保護を基礎に、serviceごとのUID・device・書込み・通信の最小化と、通信開始前のpolicy強制を設計。実装・未実装の区別は[権限設計](docs/research/security/README.md) |
| 検証できる | QEMU で確認できることと、実機でしか確認できないことを分けて記録します。確認していないことを確認済みとは書きません。 | CI での Buildroot ビルドと QEMU 起動確認、実機での測定手順 |

デスクトップ環境、公式 LVGL ランチャー、公式 `.deb` アプリとの互換性は目標にしていません。SSH と VPN は調査対象にとどめ、実装しません。

## 開発状況

開発中です。Buildroot の外部ツリーと CardputerZero 用 defconfig があり、CI で Buildroot のフルビルドと、QEMU での A スロット・B スロットの起動を確かめています。QEMU の標準設定は `raspi3ap`（512 MiB、CM0 DTB）で、ASB パッチを含む開発用イメージ内の QEMU が必要です。1 GiB の `raspi3b` と Pi 3 DTB は `QEMU_MACHINE=raspi3b` で選べます。

`v0.0.0` は開発用の pre-release で、開発用の鍵で署名しており、実機での起動は未確認です。

製品 SBOM と開発用 image の脆弱性を監視しています（詳細は[セキュリティポリシー](SECURITY.md#現在の監視)）。

CI とは別に、QEMU で実験を重ねています。watchdog による再起動、QEMU の強制終了で模した電源断からの回復、旧ext4の`/data`設定、dm-verityによる破損検出、zramなどです。条件、生の値、結論は [docs/experiments/](docs/experiments/) にあります。現在の製品構成はLUKS2+Btrfsの`/data`とbuilt-in zram（RAM約50%、zstd優先、console開始後に遅延有効化）です。dm-verity/FECはkernelで有効ですが、製品rootfsへの接続は未実装です。実機での確認は未実施です。

QEMU では GPU firmware の `tryboot`、LCD、キーボード、M5 の I2C デバイス、実際の電源断を再現できません。これらは実機で確かめます。CardputerZero の出荷は 2026 年 11 月に始まる予定です（M5Stack の Kickstarter の更新 13 による。[最新動向](docs/research/hardware/scope-and-hardware.md#9-最新動向2026-10-18-時点)）。実機での起動はまだ試していません。

## 予定している構成

| 項目 | 方針 |
|---|---|
| ビルド | Buildroot 2026.11 |
| カーネル | Raspberry Pi `rpi-6.18.y` |
| rootfs/data | Zstandard圧縮の読み取り専用SquashFS。書き込み領域はLUKS2+Btrfsの`/data`（data/metadata DUP、xxhash64、zstd） |
| zram | built-in、RAM約50%、zstd優先。console開始後にbackgroundで有効化 |
| A/B 更新 | RAUCとRaspberry Pi `autoboot.txt`・`tryboot`への接続を実装。実機での確認は未実施 |

## 共通の開発環境

MSD/Linuxは、ローカル開発とCI/CDで同じ開発環境を使うため、開発用Docker imageを構築・配布しています。開発者のOSが標準で提供する版とは独立して、ビルド・テスト・静的解析に必要なツールの版とパッチを管理します。CIだけの環境ではなく、手元でも同じDockerfileと固定した入力に基づく環境で作業できます。

製品の構築、host回帰、QEMU起動確認は`docker/msd-dev`経由で実行します。target用のBootlin toolchainはBuildrootがコンテナー内で取得・使用し、ビルド補助ツールやQEMUもコンテナー内のものを使います。開発hostへ個別にcompilerやQEMUを導入する手順を標準にはしません。公開済みimageの取得、未公開時のローカルbuild、CPU architectureの制約は[開発用Docker image](docker/README.md)、構築コマンドは[ビルド手順](docs/BUILD.md)を参照してください。

## microSDへのインストール

**開発用の手順です。CardputerZero実機での起動は未確認で、本番向けの署名済みSD imageはまだ提供していません。書き込みはカード全体を消去します。**

1. PCで [構築手順](docs/BUILD.md) に従い、`output/images/sdcard.img` を作ります。CIの成果物を使う場合は、対象commitのBuildroot buildが成功した実行から `msd-cardputerzero-build` を取得し、ZIPと `sdcard.img.xz` を展開します。文書だけのPRではbuildが省略されるため、CIが緑でもimageがあるとは限りません。
2. microSDの内容を別の媒体へバックアップし、ほかの外付けディスクを外します。[Raspberry Pi Imager](https://www.raspberrypi.com/software/) の **Use Custom** で `sdcard.img` を選び、容量・製品名を確認して書き込み先のmicroSDを選びます。**Exclude system drivesを無効にしないでください。** Raspberry Pi OS用のユーザー・Wi-Fi・SSHのカスタマイズは適用しません。
3. imageと書き込み先を再確認し、書き込みと検証を最後まで行います。完了後はPCで安全に取り外し、電源を切ったCardputerZeroへ挿入して起動します。PCがカードの未認識パーティションのフォーマットを求めても拒否します。
4. 起動できた場合は端末で次を確認します。操作できなければ成功とせず、[実機確認](docs/VERIFY.md) の記録を残します。Wi-Fiの接続管理とGitHubからの自動取得は未実装です。

   ```sh
   /usr/libexec/msd/msd-boot-info
   cat /usr/lib/rauc/key-origin
   cat /usr/lib/msd/version
   df -h /data
   ```

書くのはSD全体用の `sdcard.img` です。`Image`、`kernel8.img`、`boot.vfat`、更新用`msd-update.raucb`を単独でSDへ書いてもインストールにはなりません。出所の確認、容量、初回起動、再導入時のデータ消去は [導入手順](docs/INSTALL.md) を参照してください。

## A/Bアップデート

**以下は現行実装の操作手順であり、実機のtryboot・自動復帰を確認したものではありません。SD全体の再書き込みはA/B更新ではなく、`/data` も失います。**

1. `/data`を別媒体へ退避し、安定した電源を用意します。信頼するCAで署名した`msd-update.raucb`を`/data/update.raucb`へ配置してください。旧writerの端末はSD imageを焼き直します。秘密鍵は端末へ置きません。
2. 管理用consoleで実行し、2回の確認に`y`で同意します。ローカルの通常fileの`.raucb`、または本repoの公開Release assetのtag指定HTTPS URLを受け付けます。URLの制限は[更新手順](docs/UPDATE.md)を参照してください。HTTPSは通信前にNTS同期を必要とします。stdin・旧tar・downgrade optionは受け付けません。

   ```sh
   /usr/libexec/msd/msd-boot-info
   df -h /data /run
   msd-rauc-update install /data/update.raucb
   ```

3. 入口はlock、三者照合、同意、署名・版下限の検査、inactiveへのinstall、両imageの全長readbackを順に行います。成功したときだけ試し起動を要求します。書込み中は中断・電源断をしないでください。ローカルbundleは全体をRAMへコピーする空きも必要です。HTTPSはstreamingで扱います。
4. 試し起動後、`S99msd-health`はrootfs・`/data`・readyを検査し、RAUCのmark-goodで自動確定してから版下限を引き上げます。利用者の周辺機能の確認を待ちません。確定・回復の表示は英語、起動後の更新commandは英日併記です。

   ```sh
   /usr/libexec/msd/msd-boot-info
   /usr/libexec/msd/rauc-bootloader get-primary
   cat /data/rauc/bootstate
   cat /data/rauc/min-version
   cat /usr/lib/msd/version
   ```

primaryと実行中のslotの一致、空のtrying、下限と実行中の版の一致を確かめます。
通常の`reboot`後も新slot・`tryboot=0`になることを確認してください。
同版・旧版・下限未満・署名不一致の拒否を迂回しません。欠損・破損した下限を勝手に作り直しません。
詳細、RAM容量の制限、失敗時の復旧は[A/B更新](docs/UPDATE.md#更新する前に)を参照してください。

## 文書

### 使う人

| 文書 | 内容 |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | microSD への導入手順 |
| [docs/UPDATE.md](docs/UPDATE.md) | 更新手順と検証範囲 |
| [SECURITY.md](SECURITY.md) | 脆弱性の報告方法と監視 |
| [Releases](https://github.com/uist1idrju3i/MSD-Linux/releases) | 開発版のリリース |
| [docs/VERIFY.md](docs/VERIFY.md) | 実機でのカメラ・周辺確認の手順 |

### 作る人

| 文書 | 内容 |
|---|---|
| [docs/BUILD.md](docs/BUILD.md) | ビルドと QEMU 起動確認の手順 |
| [docker/README.md](docker/README.md) | CI と同じ開発用コンテナー |
| [docs/CI.md](docs/CI.md) | CI の構成と運用 |
| [docs/RELEASE-SIGNING.md](docs/RELEASE-SIGNING.md) | Release の保護と署名鍵の管理 |
| [AGENTS.md](AGENTS.md) | 作業規約（AI エージェントと人間に共通） |

### 調べる人

| 文書 | 内容 |
|---|---|
| [docs/README.md](docs/README.md) | 利用・構築・検証・調査・実験の文書案内 |
| [RESEARCH.md](RESEARCH.md) | 調査の要約、出典、未確認事項。節ごとの詳細は [docs/research/](docs/research/) |
| [docs/research/document-map.md](docs/research/document-map.md) | 調査文書の配置と役割 |
| [docs/experiments/](docs/experiments/README.md) | 実験・測定の記録と生の値 |

## 取得方法

```sh
git clone --recurse-submodules https://github.com/uist1idrju3i/MSD-Linux.git
```

既に clone 済みの場合は次を実行してください。

```sh
git submodule update --init
```

## ライセンス

本リポジトリの対象ファイルは GPL-2.0-or-later です。

```text
SPDX-License-Identifier: GPL-2.0-or-later
```

GPL-2.0 の全文は [LICENSE](LICENSE) にあります。ソースコードやビルド済みイメージを配布するときは、適用されるライセンス条件を確認してください。

### ライセンスに関する注意

| 対象 | ライセンスと配布方針 |
|---|---|
| `vendor/` submodule | 各 submodule 固有のライセンスを維持します。`vendor/yomiyasu` には MIT License と Unicode License V3（`UNICODE-LICENSE.txt`）が含まれています。 |
| Linux kernel / M5 ドライバ | 各ソースのライセンス表記に従います。M5 の GitHub license metadata は NOASSERTION です。`COPYING` は Linux kernel の `GPL-2.0 WITH Linux-syscall-note` に関する案内で、個々のファイルには別のライセンスが適用される場合があります。 |
| `cardputerzero,st7789v_lcd.bin` | **unknown**。vendor のファイルにライセンス表記がなく、README や確認した履歴にも由来・ライセンスの記載がありません。 |
| `bmi270-init-data.fw` | **unknown**。vendor のファイルにライセンス表記がなく、linux-firmware の `WHENCE` にも BMI270 用 firmware の記載を確認できませんでした。別ファイルの BMI260 firmware に記載された BSD-3-Clause は、このファイルの根拠にはなりません。 |
| `tca8418_keypad_m5stack_keymap.map` | **unknown**。vendor のファイルに著作権・ライセンス表記がなく、README や確認した履歴にも記載がありません。 |
| Raspberry Pi GPU firmware | `boot/LICENCE.broadcom` に従います。Buildroot 2026.11 の `rpi-firmware.mk` は `BSD-3-Clause` と記載しますが、実際の同ファイルは Raspberry Pi または認定派生機器での利用を条件とするバイナリ再配布条件です。 |
| Wi-Fi / Bluetooth firmware | Buildroot 2026.11 の `brcmfmac_sdio-firmware-rpi.mk` は `PROPRIETARY`、ライセンスファイル名を `LICENSE` としています。GPL のリポジトリライセンスとは別に、同梱バイナリ固有の条件が適用されます。 |
| 配布イメージ | GPL 対象ソフトウェアに対応するソースコードを提供できるようにします。今後イメージを公開するときは、Buildroot の `make legal-info` の出力も各イメージに添付する方針です。出力と実際のソース提供要件を照合し、配布物ごとに確認します。 |

この注意書きは法的助言ではありません。各コンポーネントのライセンスと配布条件を確認してから利用・再配布してください。
