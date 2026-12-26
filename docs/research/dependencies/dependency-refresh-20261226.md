# 2026-12-26の依存関係更新監査

[依存関係の一覧](README.md) / [更新実験](../../experiments/2026-12-26-dependency-refresh.md)

## 対象と結論

基準はMSD-Linuxの `276e22e`。採用済み系列の最新固定点を確認し、次の4件を更新する。OpenSSL 4系、QEMU 11.2.0、Raspberry Pi Linux 7系は今回採用しない。GitHub Actions、CIツール、pip requirements、Go・Debianのbase image、runnerは確認時に最新だった。

| 依存 | 旧固定値 | 新固定値 | 判断 |
|---|---|---|---|
| Buildroot | `1874f50a55379705736b4c26b1d0d3983a156c4d` | `d315b345a1b68487e7ebac9fb7be0949d57ec327` | 2026.11.x安定枝の最新。host-mtoolsのCVE修正とlibffiのbuild修正を取り込む |
| Raspberry Pi Linux | `ffa063910ce57d4d61d31097eb8e5bf2439d336c` | `ba32401d1a428be5a16e4900d03ec8334f8e5a42` | `rpi-6.18.y` の最新。1コミットだけの差分 |
| M5Stack overlays | `41162e3063b1dbaa22f6b3f46de4418696a364f0` | `2803b5d01d2a4af4de9e78cd5baf2fb062f35609` | 最新。差分はCardputerQ専用で、製品が使うCardputerZero moduleは変わらない |
| yomiyasu | v3.6.0 `d0cb703cbca12320bbd800bd7a3ec3fd35a03288` | v3.6.1 `c39bffbcac7461f8d93c4f7c0c379d691ad947bc` | Markdownの入れ子と否定依頼の判定修正を取り込む |

更新後の確認結果は実験記録に残し、この監査だけで動作確認済みとはしない。

## 最新情報の取得範囲

| 依存 | 確認結果 | 判断 |
|---|---|---|
| OpenSSL | 配布表の最大版は4.1.1。Buildroot 2026.11.xとmasterのrecipeは3.5.10。採用3.5系列の最新も3.5.10 | 4系へ独自overrideで先行しない。critical cryptoであり、[既存の4系移行条件](openssl-maintenance.md)にあるRAUC・Python・ABI対応がBuildrootへ統合されていない |
| cryptsetup 2.8.9、Unbound 1.26.3、wpa_supplicant 2.12.2、wireless-regdb 2026.09.03 | 配布indexで最新 | 更新なし |
| Raspberry Pi firmware `1.20260915`、Broadcom SDIO firmware `d8520a3` | 安定tag・既定枝で最新 | 更新なし |
| RAUC 1.15.2、sudo 1.9.17p2、libxcrypt 4.5.2 | upstream tagで最新 | 更新なし |
| actionlint 1.7.12、ShellCheck 0.12.0、hadolint 2.17.0、kernel-hardening-checker v0.6.17.1、Trivy 0.77.0 | upstream tagで最新 | 更新なし |
| actions/checkout v7.0.1、actions/upload-artifact v7.0.2、actions/cache v6.1.0、actions/attest-sbom v4.1.0、actions/attest-build-provenance v4.2.2 | upstream tagとworkflow内のfull SHAが一致 | 更新なし |
| zizmor 1.33.1、fonttools 4.69.1 | PyPIで最新 | 更新なし |
| Go 1.27.5、Debian trixie-slim、golang 1.27.5-trixie | 固定tagのdigestが最新 | 更新なし |
| GitHub-hosted runner | `ubuntu-26.04` が掲載済みの最新label | 更新なし |
| Debian snapshot | `20261223T023020Z`、確認日から3日以内 | 30日基準では最新。数日ごとのsnapshotへ追従しても製品依存の意味が薄いため今回は変えない |
| QEMU | 最新は11.2.0、11.1系は11.1.4 | 既存gateで不採用。11.1.4はicountのfresh起動が600秒でtimeout、11.2.0はBCM2835 watchdog patchと競合する。[11.2.0の採用前確認](../../experiments/2026-12-23-qemu-112-review.md)を維持する |
| Raspberry Pi Linux series | `rpi-7.4.y` まで存在 | 参考情報。BuildrootとM5 driverの対応を確認するまでは6.18系を維持する |

## Buildroot 2026.11.xの版間変更

[固定点間のcompare](https://github.com/buildroot/buildroot/compare/1874f50a55379705736b4c26b1d0d3983a156c4d...d315b345a1b68487e7ebac9fb7be0949d57ec327)は29コミット。`CHANGES` ではなく、安定枝へcherry-pickされた各commitの本文と差分を読んだ。baseline `276e22e` の `show-info` にある103件のpackage directoryと照合し、製品defconfigとhost imageで使うpackageのrecipeに差分があるのはhost-mtoolsとlibffiだった。Buildroot内蔵kernelのhashとdefconfig版表示にも差分があるが、製品はcustom tarballを使う。Bootlin external toolchainのrecipeに差分はない。

### 破壊的な変更と必要な対応

| 変更 | 製品での扱い |
|---|---|
| BlueZ 5.88が非推奨の `gatttool` を削除 | 製品はBluetoothを無効化済みで影響しない。復活させる場合は `bluetoothctl` への移行を確認する |
| Wireshark 5.0がQt5を外し、C17/C++17とQt6を要求 | 製品・host imageとも未使用。採用しない |
| udisks 2.12がlibblockdev 3.6以上を要求し、dbus-glib依存を外す | 未使用。採用しない |
| glibc 2.44のcharsetと`AT_SECURE`の修正 | 製品はBuildroot内蔵glibcではなくBootlin external toolchainを使う。Buildroot内蔵glibcを選ぶ構成へ変える場合だけ再確認する |
| libffiの`pthread_atfork` link修正 | 製品とhost buildはlibffiを使う。glibc 2.34より前ではlibpthreadが必要だった upstream regressionを、`AC_SEARCH_LIBS` で直す。Bootlin toolchainのglibcは2.44系でlibc側に`pthread_atfork`があるため、link flagsと生成物を変えない修正として採用する |
| linux/linux-headersの6.18.71等への更新 | 製品はcustom tarballを使うため反映されない。Raspberry Pi Linuxは別に更新する |

### セキュリティ修正

| 対象 | 修正と製品への到達性 |
|---|---|
| mtools 4.0.50 | 上流release公告の4.0.49からの変更はCVE-2026-118384修正だけと確認した。`vfat.c` のout-of-bounds writeを直す。製品イメージ生成のhost-mtoolsに到達するため採用する |
| cannelloni 2.1.3 | CVE-2026-37539として、TCP decoderのCAN frame lengthへ上限を加えるout-of-bounds write修正。現行defconfigでは未使用 |
| libtomcrypt | dropbearが外部libtomcryptへlinkする構成に関係するCVE-2026-146431修正を1.18.2へbackport。現行defconfigでは未使用 |
| udisks 2.12.1 | CVE-2026-19567を直す。現行defconfigでは未使用 |
| git 2.54.1 | CVE-2026-111760、CVE-2026-113408、CVE-2026-114467、CVE-2026-114469、CVE-2026-105437、CVE-2026-114466。recursive cloneのRemote Code Execution、path traversal、複数GPG署名を持つtagのout-of-bounds write、大きなbinary patchのout-of-bounds readなどを直す。現行構成では未選択で、開発環境のgitとも別。製品attack surfaceの減少とは扱わない |
| glibc 2.44-101 | CVE-2026-124024、CVE-2026-121757、CVE-2026-146838、CVE-2026-136270。IBM1390/IBM1399とCP949の入力外読み、CP1255の`wcrtomb`・`wcsrtombs` buffer overflow、`AT_SECURE` programでの`OUTPUT_CHARSET` privilege escalationを直す。external toolchain構成では製品libcに直接適用されない |
| samba4 4.25.4 | CVE-2026-151236、CVE-2026-135115、CVE-2026-125632、CVE-2026-125636、CVE-2026-135112、CVE-2026-142144、CVE-2026-142146、CVE-2026-142145、CVE-2026-142149、CVE-2026-120375、CVE-2026-135113、CVE-2026-142147、CVE-2026-154253、CVE-2026-154254、CVE-2026-154252。talloc、local privilege escalation、svcctl、AD DC、Heimdal KDCの修正。未使用 |
| php 8.5.14 | CVE-2026-151113、CVE-2026-150630、CVE-2026-150739、CVE-2026-151070、CVE-2026-151083、CVE-2026-150690、CVE-2026-150691、CVE-2026-151055、CVE-2026-151056、CVE-2026-150728、CVE-2026-128988、CVE-2026-150185、CVE-2024-8928。未使用 |
| vim 9.2.1536から9.2.1563 | CVE-2026-154491、CVE-2026-155334、CVE-2026-155335、CVE-2026-155336、CVE-2026-155337、CVE-2026-155333。未使用 |
| wireshark 5.0.1 | CVE-2026-152830からCVE-2026-152845までのdissector修正群とCVE-2026-153957を含む。XMPP dissector memory leak、TCPCL dissector crash、複数dissectorのcrash・hang・memory leak、TTL parser memory exhaustionなどを直す。未使用 |
| bluez 5.88 | btmonのCVE-2026-105460 out-of-bounds readを直す。製品はBluetoothを無効化済みで、targetへ入れない |
| luksmeta 11 | CVE-2026-107565とCVE-2026-111555。LUKS1 metadata allocatorのgap境界・重なり確認不足によるdata corruptionと、slot-range確認不足によるout-of-gap device I/Oを直す。製品はcryptsetupを使うがluksmetaは未使用 |

### 新機能・option・既定値の採否

| 変更 | 採否と理由 |
|---|---|
| BoostのMPI/parallel graph依存整理、Timer/Test依存整理、uhd・gqrx・resiprocateのBoost.System依存整理 | いずれも未使用。Boost.MPIとparallel graphを有効にする構成ではOpen MPIとSerializationの依存が増えるが、現行構成では採否なし |
| wireshark 5.0の`ENABLE_AMRWB`、`ENABLE_CPUINFO`、`ENABLE_SOFTWARE_UPDATE` | 未使用。`ENABLE_SOFTWARE_UPDATE`はBuildrootが無効化しており、この判断を採用する |
| BlueZ 5.88のChannel Sounding対応、LE connection parameter表示、bearer interface安定化 | 製品はBluetoothを無効化しておりbluezを入れない。`bluetoothctl` の新機能も採用しない |
| llama.cppの統合`llama` binaryとtools依存修正 | 未使用。採用しない |
| udisksのD-Bus依存整理 | 未使用。採用しない |
| wilc-driverのLinux 7.1以降対応 | 製品無線機器ではない。採用しない |
| tcl downloadのHTTPS化、hareのper-package directory修正、amarula defconfigのhost-openssl修正 | いずれも現行構成に直接届かないbuild infrastructureの修正。個別設定は追加しない |
| linux-headersのpoint release更新 | custom kernelのため製品版を意味しない。external toolchainのheaderも変わらない |
| `DEVELOPERS` のemail更新 | 保守者metadataだけで、packageと生成物に到達しない |

### ライセンス

Buildroot repository内で差分のある `COPYING`・license fileはなかった。host-mtoolsはGPL-3.0+、license file `COPYING` のhashは `8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903` で変わらない。libffiは版とlicense宣言が変わらず、追加patchはupstream commitへの参照を持つbuild修正である。未使用packageのupstream license本文は製品の配布物に入らないため、製品のlicense宣言変更とは扱わない。

## Raspberry Pi Linuxの版間変更

[固定点間のcompare](https://github.com/raspberrypi/linux/compare/ffa063910ce57d4d61d31097eb8e5bf2439d336c...ba32401d1a428be5a16e4900d03ec8334f8e5a42)は1コミットで、`arch/arm64/configs/bcm2711_defconfig` を含むdefconfigへ `CONFIG_BATTERY_SBS=m` を追加する。`drivers/power/supply/Kconfig` の `BATTERY_SBS` はI2Cに依存するSBS準拠ガスゲージ driverで、ほかのsymbolをselectしない。

製品はM5のbq27220 moduleを使い、in-treeのSmart Battery SystemデバイスをDeviceTreeへ設定していない。上流defconfigへ従ってモジュールを増やすと、使わないdriverと署名済みmoduleの容量だけが増える。`linux.fragment` に `# CONFIG_BATTERY_SBS is not set` を追加し、現行構成を維持する。将来、SBS準拠の電池を搭載した機種へ拡大するときに再確認する。

カーネルtarballのSHA-256は `7f6b932535ab5ca02bddd72f3f35a77d93914fac830bf04850153330a5f50c11`。`COPYING`、`LICENSES/preferred/GPL-2.0`、`LICENSES/exceptions/Linux-syscall-note` のSHA-256は旧固定値と同じで、license条件の変更はない。

## M5 overlayの版間変更

[固定点間のcompare](https://github.com/m5stack/m5stack-linux-dtoverlays/compare/41162e3063b1dbaa22f6b3f46de4418696a364f0...2803b5d01d2a4af4de9e78cd5baf2fb062f35609)は2コミット。

| commit | 分類と採否 |
|---|---|
| `43ca211` CardputerQのpm4125で、DAPM route変更時の重複した `hw_free` を防ぐ | 製品が使う `modules/CardputerZero` ではなくCardputerQ専用。製品の音声moduleには到達しない |
| `2803b5d` CardputerQのone-shot installer、boot/system設定、README追加 | 製品はupstream installerを使わず、BuildrootでmoduleとDTBOを組み込む。`/etc/kernel/cmdline` やsystemd-boot entryを製品へ追加しない |

`COPYING` のSHA-256は `ee5808b032a67f587d3541099d46de34f5bec8cd5976114ba07f1299ee6001ff` で旧固定値と同じ。CardputerZero用の3つの配布data fileのlicenseは従来どおり未確認であり、この更新で解消したとは扱わない。

## yomiyasu v3.6.1

[固定点間のcompare](https://github.com/nanaism/yomiyasu/compare/d0cb703cbca12320bbd800bd7a3ec3fd35a03288...c39bffbcac7461f8d93c4f7c0c379d691ad947bc)は1コミット。入れ子のlist・quote・code blockをCommonMarkに近づけ、問いの形の依頼を否定した言い換えを同一の依頼と誤認しない修正である。日本語文書の推敲精度を上げるため採用する。

| 変更 | 採否と理由 |
|---|---|
| 入れ子Markdownの字下げ、引用、HTML、表、空の項目の解釈 | 採用する。誤ってcode blockと読んだ行へ指摘が出るようになり、逆に引用内の不要な指摘が減る。lintとdiffの両方で終了コードが変わり得ることは、検出精度の変更として受け入れる |
| 打ち消した依頼の意味変化検出 | 採用する。否定の語を頼む動作と区別し、意味が同じでも誤検出を残す形を明示している。日本語文書の確認を弱める変更ではない |
| CLI引数、JSONのkey、`FORMAT_VERSION`、記録形式 | 変更なし。移行作業は不要 |
| 既存の検査記録の `verify` | 今回の文書では `run` を新しい版で実行するため採用する。過去記録を新しい版で再判定したとは扱わない |

`SKILL.md` の運用やlintの呼び出し方は変えない。license fileに差分はない。上流test suiteの結果は実験記録へ書く。

## 採用しない更新

| 対象 | 理由と再確認条件 |
|---|---|
| OpenSSL 4.1.1 | Buildroot masterも3.5.10であり、RAUC・Python・ABI対応が統合されていない。Buildroot安定枝が対応し、全利用者のbuildと拒否試験を確認してから判断する |
| QEMU 11.2.0 / 11.1.4 | icount gateとwatchdog semanticsの既存条件を満たさない。upstream watchdogが入った11.2.0でも、WDOG読み出しが残り時間を返すかは従来patchと異なる。同じ試験条件を満たす候補を用意できたら比較する |
| Raspberry Pi Linux `rpi-7.4.y` | 新系列への移行はM5 external module、DTB、kernel fragment、Buildroot対応の確認が必要。今回は6.18系の保守更新に限定する |

[依存関係の一覧へ戻る](README.md)
