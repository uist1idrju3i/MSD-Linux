# MSD/Linux の文書案内

現行のビルド基盤は Buildroot です。文書は、操作・実装の説明、調査、実験の証拠を分けて読みます。調査中の案は製品への採用を意味しません。

## 使う人

| 目的 | 入口 | 本文の扱い |
|---|---|---|
| microSDへの導入・再導入 | [INSTALL.md](INSTALL.md) | PCから全SD imageを書く開発用手順。実機未確認とデータ消去を明記 |
| 更新・署名・A/B | [UPDATE.md](UPDATE.md) | 現在の更新処理と、実機で確認する点 |
| 脆弱性の報告と監視 | [SECURITY.md](../SECURITY.md) | 報告方法、対象範囲、現在の監視 |

## 作る人

| 目的 | 入口 | 本文の扱い |
|---|---|---|
| 構築・成果物・QEMU 起動 | [BUILD.md](BUILD.md) | 現在の実装と実行手順 |
| 実機での確認 | [VERIFY.md](VERIFY.md) | 実機試験の手順。収録済みなのはカメラで、他の試験が済んだという意味ではない |
| Releaseと署名鍵の管理 | [RELEASE-SIGNING.md](RELEASE-SIGNING.md) | RAUCのproduction署名、Secret管理、旧版からのSD焼き直し |
| RAUCのCAとrelease証明書 | [RAUC-PKI.md](RAUC-PKI.md) | offline発行、dev/releaseの分離、年次更新と漏洩時の対応 |
| CI・開発用イメージ・品質検査 | [CI.md](CI.md)・[追跡テキストの文字検査](document-validation.md) | workflow の構成と成果物、文字の判定基準と例外 |
| 永続storageへの書き込みとprogressの規則 | [書き込みの台帳](design/write-policy.md) | AGENTS.md §10の例外と、規則に合わない現行の箇所 |
| 利用者が決めた製品の方針 | [方針の記録](design/product-decisions.md) | 方針と実装状況 |
| RAUC導入の承認済み契約 | [slot・tryboot・PKI・PR分割](design/rauc-update-contract.md) | 導入時の分割と受入境界。writer移行は実装済み、実機は未確認 |
| 更新入口と通信の認可 | [RAUC更新入口](design/rauc-update-entry.md) | local／限定HTTPS、同意・中断・NTS gate |
| 通信開始前のfirewall・権限分離 | [network security](research/security/network.md)・[通信開始の検査](research/security/network-startup.md) | 受信・転送の既定拒否と、専用UID・起動gate |
| networkとDNS | [network・DNS設計](design/network.md)・[Wi-Fi接続と有線・無線の併用](design/network-connectivity.md) | loopback Unbound、DoT・DNSSEC、排他的provider切替、RFC 5011のRAM追跡と更新操作中の保存 |
| 信頼時刻とRTC | [時刻同期](design/time-sync.md) | NTS quorum、概略時刻gate、system時刻とkernel同期の区別 |
| kernelの診断入口・tmpfs | [kernel強化](design/kernel-security.md) | syscall・debugfs・SysRqとnoexec。実機未確認 |
| login・sudo・password復旧 | [認証設計](design/r02-login.md)・[認証の書込み](design/auth-write-policy.md) | 実装済みPR2/R03と、PR1時点の記録を区別 |

## 調べる人

| 目的 | 入口 | 本文の扱い |
|---|---|---|
| 設計方針・主題別の調査 | [RESEARCH.md](../RESEARCH.md) | 決定済みの方針、候補、未確認事項への案内 |
| 測定条件・生データ・失敗した試行 | [実験一覧](experiments/README.md) | 当時の commit と入力に対する証拠。新しい版の合格を保証しない |
| Yocto 移行を見送った経緯 | [検討記録](research/yocto-migration/README.md) | 中止した計画と現在の決定を分けて保存 |
| Yocto 検討の Buildroot への還元 | [還元の評価](research/yocto-migration/buildroot-lessons.md) | 取り込む検査・監査と、製品設定を変えない候補の区別 |
| ロゴの意匠・利用 | [ロゴ](logo/README.md) | 意匠、生成手順、ライセンス |
| 文書の役割・重複・分割の判断 | [文書の配置](research/document-map.md) | 更新する本文の置き場と、長い文書を保持した理由 |
| 実装済みの範囲と次の作業 | [ロードマップ](research/roadmap.md)・[残件CSV](research/pending-work.csv) | 各行の根拠file・PR・実験と、未確認・中断中の範囲 |
| Linux以外の候補比較 | [RTOS候補](research/alternatives/rtos-candidates.md) | 当時の比較。Linux置換の採用決定ではない |
| RAUC全matrixの測定器修正 | [Review対応](experiments/2026-11-30-rauc-streaming-matrix/review.md) | 旧測定値・失敗は保持し、測定器の変更と製品受入を区別 |
| legal-infoの保存と監査 | [legal-info](../board/cardputerzero/legal-info/README.md) | 収録manifestとlicense/source確認の範囲 |
| sysctl・ramoopsの測定器 | [再実行手順](../board/cardputerzero/tools/bench/sysctl-ramoops/README.md) | 試験用構成と記録。製品の採用判断とは別 |
| Yocto比較の測定器 | [比較手順](../board/cardputerzero/tools/bench/yocto-compare/README.md) | 見送った計画の再現資料。移行指示ではない |

測定の設計と記録を探すときは[検証・測定の入口](research/verification/README.md)から、未確認事項、S1–S17、観測方法、実機測定、計画履歴へ進みます。

保存領域は[現在の配置と調査の入口](research/storage/README.md)から、FAT/ext4の割当、writerと未実装のpolicy、FS候補、電源断、A/Bの設計履歴へ進みます。過去の比較・測定と、現在実行する導入・更新の操作を分けています。

ユーザー空間は[init・libcの案内](research/userspace/README.md)から、現在の候補比較と過去のdevice依存・測定条件へ進みます。セキュリティは[具体的な権限設計](research/security/README.md)、[物理アクセスの脅威モデル](research/security/threat-model.md)、[過去の強化項目](research/security/history/README.md)を分けています。

作業規則は [AGENTS.md](../AGENTS.md)、手順は [.agents/skills/](../.agents/skills/) にあります。公開サイト用のファイルは `public_html/` に置き、文書の原本はここに置きます。
