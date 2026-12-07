# 選定記録の不足と次に比べる観点

[代替比較](README.md) / [監査後のPR計画](../audit-plan.md) / [compileの不足](../component-options/audit-gaps.md)

監査C2の残件。sourceや機能名の列挙を、全候補の同等build・採否完了とはしない。採用済みのRAUC、LUKS2+Btrfs、OpenSSL、wpa_supplicant+dhcpcdを未決定へ戻さず、未採用init・SSH・Yoctoを必須にしない。

| 主題・対応R | 現行・既存の記録 | 比較候補と観点 | 次PR・まだ確認しないこと |
|---|---|---|---|
| UI runtime/font R45 | 起動後のRuby系対話toolは未実装。[font調査](../presentation/fonts.md)と製品決定あり。bootのC helperは別用途 | CRuby/mruby/mruby-c。API/例外/文字列/GC/拡張library、RAM・起動・保守・license。fbcon/fbterm/kmscon、512字形とかなの範囲、英日併記、password入力/復旧と表示互換 | P1-4でruntimeとfont/consoleの選定を別々に記録。かなだけを最終仕様と断定せず、LCD速度/可読性は実機gate |
| network R05/R06/R07 | [比較](network.md)でwpa_supplicant(OpenSSL)+dhcpcdを選択、iwd不採用。製品の接続管理は未実装 | station限定、SAE/EAPと非対応legacy、privsep、D-Bus、再接続/radio復帰、RAM lease/DUID/DNS、信頼時刻、永続write。udhcpcのIP部分比較を残す | P0-5後にP1-1。iwdのELL TLSをOpenSSL回避の利点として再評価しない。実Wi-Fi接続未確認 |
| 暗号library R10/R41 | [暗号](crypto.md)、[署名](signing.md)、[build option](update-build-options.md)。frameworkの暗号はOpenSSL採用済み | LibreSSL/wolfSSL/mbed TLSはCMS/X.509/API/RAUC/PQC/保守期間、依存、license、CLI consumer、ASMと容量/性能で比較。単なる名前の置換ではない | Q1〜Q3と[強度表](../security/crypto-strength.md)を優先。kernel crypto/libargon2/libxcryptまでOpenSSL一実装へ置換する意味にしない |
| host/image/CI R22〜29 | [補助依存](build-support.md)、[開発](development.md)、[OCI](oci-components.md)、[Actions](ci-actions.md)。旧67部品の一覧は現RAUC/LUKS依存を網羅しない | host/target、OCI全stage/final、arm64、source/wheel/実ELF、dist bundle/vendor依存/実entrypoint/runnerを分離。代替の再現性・保守・license・cache安全と総費用 | P1-5で対応付け、P2-3で必要な比較。固定SHAだけで内包依存の監査完了としない。publish/live ruleset確認は管理者 |
| SSH R40 | [client比較](ssh-clients.md)。OpenSSH10.6p1優先候補、Dropbear2026.94、PuTTY0.85、いずれも製品未採用 | client-only、暗号の追加依存、保存write、鍵交換とhost/user署名の別、PQC、非対話/復旧、容量・接続CPU・保守。新鍵のRSA2048/Ed25519を候補にしない | 要求発生時だけ比較。OpenSSLのTLS hybrid/CMS ML-DSAをSSHで使えると類推しない |
| init R19/R20 | [init](init.md)、[詳細](init-detail.md)にBusyBox/s6/runit/OpenRC/systemd等の比較あり、置換未採用 | shutdown/readiness/policy失敗/watchdog/回復、可変etc、UID/deviceの境界、RAM/保守費用、必要機能を同条件にする | P2-3。構成成立runnerと本比較を分離し、systemdを先に製品必須へ固定しない |
| FSと更新 R16/R21/R36/R37 | [FS](filesystems.md)、[更新](updates.md)、[差分](update-delta.md)、[metadata](update-metadata.md)に既存比較 | fscrypt/dm-integrity/他FSとの差は破損・認証・再暗号化/write量。RAUC/SWUpdate等は現CMS/HTTPS/adaptive、失効/freeze/信頼時刻/中断で更新 | P1-2/P1-3/P2-3。旧ext4やEd25519/tar消費者を現行としない。独自writerを復活させない |

評価ごとに候補固定版、全option/既定値・採否、API/ABI、正常・空・拒否・故障時、licenseとsource配布、容量/RAM/CPU/SD write、復旧と更新を揃える。まず必要な置換単位だけを計画し、全代替のbuildや採用を残件完了の前提にしない。
