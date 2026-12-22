# CardputerZeroの公式ソフトウェアと当時の動向

[元の文書](scope-and-hardware.md)へ戻る。

公式リポジトリの確認結果と、未確認の動向を分けた調査記録です。

## 8. 公式 OS・公式リポジトリの状況

### 8.1 CardputerZero/pi-gen（branch `cardputerzero_v1.0`、HEAD `791a985`、2026-10-08）

【一次】公開ソースは Debian trixie arm64、labwc/Wayland、systemd を構成します。カーネル `6.18.39-1+rpt1` は APT pin され、`kernel-packages.sha256` で検証され、`apt-mark hold` の対象です。M5 dtoverlays は `main` から `--depth=1` で取得し、取得コミットを `/etc/cardputerzero-dtoverlays.commit` に記録しますが、branch tip は固定されません。`CONFIG_CARDPUTERO_V0_5=y` で、回路図は V0.6.1 です。

参照した公開ファイルだけでは、read-only、overlayfs、tryboot、RAUC、Mender、A/B の実装有無は未確認です。追跡ソースの確認先は [pi-gen の固定コミット](https://github.com/CardputerZero/pi-gen/commit/791a985d4efca7327ae1fdb6c48230ac0d1ee1bc) です。M5 BENCHMARK.md は「Linux 可用 ~7〜9 s」と記載しますが、これは自己申告で、終点定義がなく実測と概算が合算されています。GUI を含む公式 OS の起動時間がそれより長いという見方は推測です。

- 既定アカウント `pi/raspberry` と `ENABLE_SSH=1` は公開 CI workflow の値です。配布イメージ全体の出荷時既定かは未確認です。first-boot ウィザード（piwiz/LaunchWizard）があり、OOBE は export 時に無効化されるとの情報も未確認です。確認先は [固定コミットの公開ソース](https://github.com/CardputerZero/pi-gen/commit/791a985d4efca7327ae1fdb6c48230ac0d1ee1bc) です。Pi OS 本家が 2022-04 に `pi` ユーザーを廃止し、2026-04-13 から passwordless sudo も既定で無効にしたとの情報は未確認です。確認先: https://www.raspberrypi.com/documentation/computers/configuration.html#sudo
- CI の値がイメージに入る場合、SSH 有効と既定パスワードはセキュリティ上好ましくないという判断は推測です。実際の出荷イメージは未確認です。

出典:
- https://github.com/CardputerZero/pi-gen/commit/791a985d4efca7327ae1fdb6c48230ac0d1ee1bc
- https://github.com/CardputerZero/pi-gen/blob/791a985d4efca7327ae1fdb6c48230ac0d1ee1bc/stage0/02-firmware/files/kernel.pref#L3
- https://github.com/CardputerZero/pi-gen/blob/791a985d4efca7327ae1fdb6c48230ac0d1ee1bc/stage0/02-firmware/files/kernel-packages.sha256
- https://github.com/CardputerZero/pi-gen/blob/791a985d4efca7327ae1fdb6c48230ac0d1ee1bc/stage0/02-firmware/01-run.sh#L32
- https://github.com/CardputerZero/pi-gen/blob/791a985d4efca7327ae1fdb6c48230ac0d1ee1bc/stage2/05-cardputerzero/01-run.sh#L20
- https://github.com/CardputerZero/pi-gen/blob/791a985d4efca7327ae1fdb6c48230ac0d1ee1bc/.github/workflows/build.yml#L52-L54
- https://github.com/CardputerZero/circle-boot-splash/blob/b80d7c6a537c09c1ca233aeffa9c2e8601b113df/app/cardputerzero-splash/BENCHMARK.md#L14-L21

### 8.2 cardputer-zero-os / cardputer-zero-shell

- 【一次】2026-10-18 時点で `https://github.com/CardputerZero/cardputer-zero-os` と `https://github.com/CardputerZero/cardputer-zero-shell` は 404 でした。404 の原因（削除、非公開化、改名など）は未確認です。org API の一覧も公開確認先です。
- 【一次・Wayback】2026-06-23 の cardputer-zero-os snapshot（取得時刻 2026-06-24 04:56 JST）には Star 12、Fork 2、14 commits、About「system profile for running Raspberry Pi OS / Debian as a Cardputer Zero appliance」、Topics `community`/`third-party`、MIT とあります。README は内蔵画面を panel-mipi-dbi-spi → DRM/KMS → labwc → Wayland greeter と説明し、画像ではなく Raspberry Pi OS/Debian 向けの system profile としています。greeter→PAM→labwc→ZeroShell の記述もあります。内部 LCD は `panel-mipi-dbi-spi` と `cardputerzero,st7789v.bin`、HDMI は seat0/LightDM の別系統と記載されています。
- 【一次・Wayback】cardputer-zero-shell の Wayland 側にも 2026-05-27 の snapshot がありますが、内容は未確認です。
- 【推測】作者 liu weikai（vicliu624）の個人リポジトリは 2026-07-23T10:25:33Z（JST 19:25）に作成され、fork ではなく HEAD `7d9b078`（2026-06-08）です。org 配下の community/third-party リポジトリが org から外れ、作者個人に移った可能性がありますが、GitHub の削除・移管ログが公開 API で得られないため原因は未確認です。
- org の `.github` README（2026-08-11）に両リポジトリの記載がないとの情報は未確認です。確認先: https://github.com/CardputerZero/.github
- fork（vicliu624、stanley-fork）が残っていますが、中身と公式最新版との一致は未確認です。確認先: https://github.com/search?q=cardputer-zero-os&type=repositories

出典:
- https://github.com/CardputerZero/cardputer-zero-os
- https://api.github.com/orgs/CardputerZero/repos
- https://web.archive.org/web/20260623195631/https://github.com/CardputerZero/cardputer-zero-os
- https://web.archive.org/web/20260527131053/https://github.com/CardputerZero/cardputer-zero-shell
- https://github.com/vicliu624/cardputer-zero-os

### 8.3 更新機構・周辺ツール

【一次】公開情報には .deb の APT リポジトリ（CardputerZero/packages、m5stack/CardputerZeroRepository）、launcher の updater、M5 Imager があります。参照した公開ファイルだけでは OS イメージやカーネルの A/B OTA の有無を確認できません。AppBuilder と Template（LVGL/SDL3）も公開されています。dev.cardputer.cc と cardputer.cc（Hub）の情報は未確認です。

出典:
- https://github.com/CardputerZero/packages
- https://github.com/m5stack/CardputerZeroRepository
- https://github.com/CardputerZero/Template
- https://github.com/m5stack/CardputerZero-AppBuilder
- https://dev.cardputer.cc/
- https://cardputer.cc/

---

## 9. 最新動向（2026-10-18 時点）

### 9.1 公式

- 【未確認】Kickstarter の期間は 2026-05-26〜07-03、支援者 13,644 人、調達額 HK$14,960,226（目標 HK$78,500）、更新 13 件、最終更新 2026-10-16 との情報があります。数値は WebSearch・BackerKit・BackerLens 等に由来し、Kickstarter 本体は HTTP 403（Cloudflare）で本文を読めていません。
  - 通常版は Super Early Bird $89 / Early Bird $104 / KS Special $119 / MSRP $149。Lite 版は $59 / $69 / $79 / MSRP $99。2 台セットは $238。
  - 出荷目標は 2026 年 11 月頃です。
- 【二次】Update 13「CardputerZero Update: The First 3,000 CM0s Are Here — Production Software Is Ready!」は、X のリンクカード本文の引用に基づく公式更新です。引用は「the first 3,000 CM0 units have finally arrived! The second batch of 12,000 units is currently expected to arrive by the end of October… We plan to begin shipping the first batch in November. The second batch will also begin shipping in November once the CM0 modules arrive and production is completed.」です。Kickstarter 本文全体は読めていません。「Production Software Is Ready!」の内容も未確認です。
- 【一次】@M5Stack は 2026-10-16 に「The first batch of CM0 arrived.」と投稿しました。CM0 入荷であり、製品出荷開始を意味しません。
- 【一次】英語マニュアル PDF は公開されています。公開日は 2026-09-28 との情報がありますが、その日付は未確認です。
- 【一次】GitHub の CardputerZero org API は公開リポジトリ 33 件を示します（取得値）。別の公開一覧は 34 件という記録があり、差異は未確認です。主な更新日は packages（10/17）、cardputerzero.github.io（10/17）、Template（10/12）、pi-gen（10/08）、launcher（09-28、60★）、AppBuilder（52★）です。circle-boot-splash は archived、org に u-boot（2026-06-11）があるという情報は未確認です。https://api.github.com/orgs/CardputerZero/repos?per_page=100<br>https://github.com/orgs/CardputerZero/repositories

出典:
- https://www.kickstarter.com/projects/m5stack/cardputerzero
- https://www.kickstarter.com/projects/m5stack/cardputerzero/posts/4829886
- https://x.com/saitotetsuya/status/2111008950107910198
- https://x.com/M5Stack/status/2110949681601871946
- https://m5stack.oss-cn-shenzhen.aliyuncs.com/resource/docs/static/pdf/static/en/CardputerZero.pdf
- https://api.github.com/orgs/CardputerZero
- https://api.github.com/repos/CardputerZero/circle-boot-splash
- https://github.com/CardputerZero/u-boot

### 9.2 コミュニティ・SNS（未確認）

- 日本にも発送されたとの投稿（@Tokagetchi、10/16）、11 月に届く可能性があるとの投稿（@k2kkrm、10/17）は未確認です。投稿 URL は特定できていません。
- 【二次】Klipper 動作（@Rw7DVtscPX、10/17、KlipperDeckZero）は公開投稿で確認できます。
- PocketJS 移植（@pocket_js、2026-09-11）、ZeroRadio の CardputerZero Store 掲載（2026-10-17）、Dirtywave M8 風トラッカー（開発中）、OpenELAB のカメラデモ（2026-09-28）は未確認です。ZeroRadio に関する投稿以外は URL を特定できていません。
- openboardsguide の試用記事（Debian 13.6、パッケージ取得中のフリーズ、Wi-Fi 切断、試作機）は未確認で、出典 URL を特定できていません。
- TELEC の遅延（gearinhere、2026-09-16）は未確認です。FCC/CE/TELEC の取得状況も未確認です。
- 第三者による CardputerZero の起動時間実測、電源断や OTA の公開情報は未確認です。確認先として CNX、Hackaday と M5 の BENCHMARK.md を参照してください。

出典:
- https://x.com/Tokagetchi
- https://x.com/k2kkrm
- https://x.com/Rw7DVtscPX/status/2111293684952289420
- https://x.com/HarrisonXu1998/status/2111387043775512697
- https://x.com/pocket_js
- https://x.com/gearinhere
- https://www.cnx-software.com/
- https://hackaday.com/
- https://github.com/CardputerZero/circle-boot-splash/blob/b80d7c6a537c09c1ca233aeffa9c2e8601b113df/app/cardputerzero-splash/BENCHMARK.md#L14-L21

---
