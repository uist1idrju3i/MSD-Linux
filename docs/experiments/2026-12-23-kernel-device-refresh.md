# Raspberry Piカーネルと実機部品の更新

基準はMSD-Linuxの `3973286ce8b1400f062ddee93e11683c0e1c310b`。
Buildrootを変えずに、カーネルと実機部品の固定点を更新する。
M5とファームウェアについては、利用者の指示に従い、実機確認を採用の前提にしない。

| 部品 | 旧版 | 候補 |
|---|---|---|
| Raspberry Pi Linux | 6.18.64 `a40f735325391b1705161b07f36ed45e1bf04521` | 6.18.70 `ffa063910ce57d4d61d31097eb8e5bf2439d336c` |
| M5Stack overlays | `a3fd3e83c0247e16e194e7e40f7fc1f5be933dd4` | `41162e3063b1dbaa22f6b3f46de4418696a364f0` |
| Raspberry Pi firmware | `063bcab6c8a90efb0d19f69d88cbbc7ec79cab68` | 1.20260915 `6f0881cba8bea8ec24956a5718714730e9936ec5` |
| Broadcom SDIO firmware | `6596d332eaadd63e2413e3937715a084f61c39e2` | `d8520a3b00ed1bf6c6bd1ab7dda1cee6cdec99a3` |

## 変更点と採否

| 対象 | 確認した変更と判断 |
|---|---|
| Linux | [下流の固定点間の差分](https://github.com/raspberrypi/linux/compare/a40f735325391b1705161b07f36ed45e1bf04521...ffa063910ce57d4d61d31097eb8e5bf2439d336c)の5,591コミットを取得した。6.18.65から6.18.70までの上流保守版では、F2FSのquota、dm-crypt、Btrfs、ext4、brcmfmac SDIOの修正を確認した。6.18系列を維持する。下流固有の変更は製品に関係するものを選んで確認した。全件の差分を個別に確認したわけではない。 |
| M5 LCD | SPI IDに `st7789v_lcd` を追加する上流修正を取り込む。製品の起動時ロードとパネル初期化は実機未確認。 |
| M5キーボード | 修飾キーを使った直後に次のキーまで修飾が残る動作を修正する。Grove入力用デバイスは `m5stack,kbd-inject` を指定したときだけ有効になるため、製品DTSには指定を加えない。上流が削除したudev規則ではなく、製品の `cardputer-keyboard` が既存の入力エイリアスを作る。キー入力と修飾動作は実機未確認。 |
| M5 GPIO・電池 | 上流のインストール処理はGPIO4を出力・プルダウンにするが、製品はその処理を呼ばない。製品のGPIO4設定は変えない。異常な電池容量値を検知した場合のリセットと再封印を取り込む。GPIOと電池ゲージは実機未確認。 |
| M5 ADC・IMU | ADCが親デバイスの状態を参照する修正と、VREFを生値だけで公開する変更を取り込む。製品のoverlayにBMI270の分割転送を指定する `bosch,init-chunk-size` はなく、従来どおり一括転送する。BMM350は製品の構築設定に加えない。ADCとIMUの実機動作は未確認。 |
| Pi firmware | [旧固定点から1.20260915までの70コミット](https://github.com/raspberrypi/firmware/compare/063bcab6c8a90efb0d19f69d88cbbc7ec79cab68...6f0881cba8bea8ec24956a5718714730e9936ec5)には、同梱カーネルの6.12から6.18への移行、Pi 4以降の電圧設定制限、クロック状態の処理、`auto_initramfs` とIMX500自動検出の修正がある。収録する `bootcode.bin`、`start_cd.elf`、`fixup_cd.dat` のSHA-256は全て変わる。付属カーネルやカメラ設定は採用せず、製品の `gpu_mem=16` も変えない。 |
| Broadcom SDIO | [Trixieとの同期差分](https://github.com/LibreELEC/brcmfmac_sdio-firmware-rpi/compare/6596d332eaadd63e2413e3937715a084f61c39e2...d8520a3b00ed1bf6c6bd1ab7dda1cee6cdec99a3)を取り込む。旧・新の配布物には製品が要求する13ファイルが全てある。43439の汎用NVRAMが変わり、CM0専用のbin・CLM・NVRAMが追加される。Bluetoothは無効のままとする。 |

[M5の固定点間の履歴](https://github.com/m5stack/m5stack-linux-dtoverlays/compare/a3fd3e83c0247e16e194e7e40f7fc1f5be933dd4...41162e3063b1dbaa22f6b3f46de4418696a364f0)は19コミットで、電池ゲージ修正を含む[#411](https://github.com/uist1idrju3i/MSD-Linux/pull/411)の候補より進んでいる。
他機種のDTSやサービスは製品に追加しない。

下流の履歴では、SDのキャッシュflush時のメモリー割当て、消去期限の丸め、brcmfmacで同じ国を指定したときのチャネル再適用とSDIO転送長の調整を確認した。製品のSD・Wi-Fiの設定は変更せず、実機での効果は未確認とする。VC4の色変換対応はBCM2711/2712向けで、M5のSPI LCD確認には使わない。履歴のSHAと件名を並べたTSVのSHA-256は `e7dccec58128c460d76d83b4dd76d138a5cdf61eb7344449758e86dcd1c6bf3a`。

## 固定と事前確認

Linuxと両ファームウェアの候補配布物をSHA-256で固定した。
Linuxの `COPYING`、GPL-2.0、syscall例外、M5の `COPYING`、Pi firmwareの
`boot/LICENCE.broadcom`、Broadcom SDIOの `LICENSE` は旧・新で同じhashだった。
M5の製品側電断パッチは候補ソースに対する `git apply --check` で競合しなかった。
M5のDTSなどに追加されたMIT表記と、製品が収録する3つのM5データファイルの許諾は別である。
後者のライセンスは引き続き未確認。

新しい出力先に製品defconfigを生成し、`make printvars` で両ファームウェアの版、配布物名、
製品側hashファイルの参照、およびM5の候補commitを確認した。配布物検査は無効化していない。
固定版の週次検査では、Pi firmwareは日付付きの安定タグ、Broadcom SDIOは上流の既定枝を照合する。今回の固定点はどちらも照合時の最新と一致した。

## 生成したカーネル設定

修正前の候補設定のSHA-256は `e0cb4d9ad4691c3bcb7b191931b88baa55eafab23241d1a382916c78e6bcdf9b`。
6.18.64の設定と比較すると、上流 `bcm2711_defconfig` の変更でvirtioの通信・ストレージ機能、
CEC、PL031 RTC、UID別のメモリー上の鍵束などが有効になった。これらの実行時の動作は未確認。

上流の `CONFIG_SND_DACBERRY_ONE=m` はKconfigの `select` で
`CONFIG_SND_SOC_PCM512x_I2C` と `CONFIG_SND_SOC_WM8804_I2C` をモジュールにする。
製品fragmentでは両方とも無効を要求し、6.18.64の生成設定では無効だった。
修正前のfragment検査は新規の2件と、従来の `CONFIG_NODES_SHIFT` 1件で失敗した。
従来のcodec無効化を保つため、製品fragmentで `CONFIG_SND_DACBERRY_ONE` も無効にした。
再生成した設定では三つとも無効になり、検査には従来の1件だけが残った。

[#441](https://github.com/uist1idrju3i/MSD-Linux/pull/441)のCIログ（job 158182410412）にも
`expected CONFIG_NODES_SHIFT=1, got n` が出ていた。内側の `bash -c` は検査の非ゼロ終了で停止せず、
最後の `genimage --version` が成功したため、CIはそのステップを成功とした。
arm64のKconfigで `NODES_SHIFT` は `NUMA` に依存し、製品はNUMAを無効にしている。
生成設定から `NODES_SHIFT` が消えるのは仕様どおりで、fragmentの要求が製品設定と矛盾する。
別の変更で不要な要求を取り除き、CIが検査の終了値を伝えるようにするのが妥当である。
今回は `CONFIG_NODES_SHIFT` とCIを変更しない。

## 製品ビルドと監査

固定開発イメージで前回の構築を `make -C output -j6` から再開し、終了値0で完了した。空き容量は再開前180,546,088,960バイト、構築後172,345,131,008バイト。完成イメージのカーネル設定で `NUMA` と三つのcodec関連項目が無効であることを確認した。fragment照合の不一致は上述の1件のみ。A/Bともカーネル強化検査は186成功・85失敗で、新規失敗0件。完成SquashFS内の `wpa_supplicant`、`msd-wifi`、`msd-network-launch`、`msd-firewall-monitor` はAArch64 PIE、RELRO、即時束縛、実行不可スタックを確認した。

`make -C output legal-info` と補完処理は成功した。既存のローカルパッケージのhash警告2件、BuildrootソースとBootlinライセンスの未回収警告は残った。補完はBuildrootの固定ソースとBootlin 26部品のライセンス48ファイルを収録した。Bootlinのソース24件・パッチ・ビルダーは未回収。

`show-info`、`generate-cyclonedx` と `set-kernel-version.py` でSBOMを生成し、Linux 6.18.70を反映した。NVDスナップショット `4cc669dc5d2f12cb2322f67e123e99bccd1cf8c02bed058c6ddc468c669e283b` に対して `fetch-nvd.py --filter-only` と `cve-monitor.py cve-check --no-nvd-update --include-resolved` を実行した。基準と候補とも、CVE・部品・状態の組は `exploitable` 158件、`in_triage` 2件、`resolved` 17,165件、`resolved_with_pedigree` 8件で、増減なし。CPEを持たないファームウェアやM5の配布物の安全性を示す結果ではない。

| 生成物 | バイト | SHA-256 |
|---|---:|---|
| `build/linux-custom/.config` | | `0587ae33a3405deb3bf688127b0e2b027cc526799d95dcb77eaf49c3100f3be2` |
| `Image` | 19,196,416 | `0b34e3dc4b2851e0c726eec0709713bc280155527a186bed8848de0cce4d42b6` |
| `rootfs.squashfs` | 26,673,152 | `213b84abc9a9282f8520b399a54e4503f06b1621a3365d135f7a286ac14a8733` |
| `sdcard.img` | 1,241,513,984 | `1c435933759d380ec30391d9f0ecf7c72ab67e9e99bf02d7851e5d780f3e1348` |
| `legal-info/manifest.csv` | | `aed9ffc87b40689fd06a046be45aa9643c42cafd0bddd5befc9578ab2f463f55` |
| SBOM | | `c593d486595de6e7780fa4e6b8fa84f197476c5133036c6e0a8a0fd1e3b3399d` |
| VEX | | `823e8a42a0cd93edefa5b55e1a27af992b5e44080251b8a8d229c09beb858062` |
| 構築ログ | | `87f10703c2d6e65ad9e69fa5e971133f536dc02955e6bcdd3276c94a5d2e459e` |

## QEMU

`no-bluetooth-qemu.py --build output --out DIR --slot A` と `--slot B` を、QEMU 11.1.3で各1回実行した。QEMU実行ファイルのSHA-256は `2eff884d459da3b0253f5dd066736f9a07adbcfba725c5c276f0eb247268c936`。初回・回復・再起動とも終了値0。所要秒数はAが474・85・131、Bが460・90・127だった。アイドル60秒の書き込み増分は両slotで `[0, 0, 0, 0]`、書き込み対照は `[856, 0, 0, 856]` セクター。[生CSV](2026-12-23-kernel-device-refresh.csv)に記録した。性能比較には使わない。試験後の空き容量は171,114,897,408バイトだった。

## 未確認の項目

QEMUは実機起動、LCD・キーボード・GPIO・I2C、電池ゲージ、実Wi-Fi、
物理SDカードのFTL・電断、firmware tryboot、Standard/Lite実機受け入れの証拠にはしない。
