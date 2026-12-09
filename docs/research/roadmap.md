# 未実施項目・将来計画と判断の順序

[RESEARCH](../../RESEARCH.md) / [未確認の問い](verification/open-questions.md) / [実験の現在地](verification/experiment-catalog.md)

## この台帳の範囲

2026-11-03の整理を、2026-12-07にmain `ee661c7`へ同期し、今回mainの認証・network・NTS・DNS段1/2・kernel強化を反映しました。**調査・製品実装・実機確認・release準備を分けます。** 根拠file・PR・実験は下表の残件CSVへ戻り、過去の「完了」を現在のbinaryへ引き継ぎません。

| 正本 | 内容 |
|---|---|
| [残件台帳CSV](pending-work.csv) | 各項目の状態、根拠、未確認、依存、次の操作、優先度、完了条件、証拠層、判断者、費用・危険・破壊的変更 |
| [要求との対応CSV](roadmap-coverage.csv) | 31主題、原Q/Rの79件、S1–S17、旧計画と今回の追加要求がどの残件へ対応するか |
| [主題別の問い](verification/open-questions.md) | 問いの意味と次に確かめること。原記録は改変しない |
| [S1–S17](verification/experiment-catalog.md)・[QEMUの範囲](verification/qemu-coverage.md) | 過去の試験revision・条件・実機で未確認の境界 |
| [init比較](alternatives/init-detail.md)・[実測計画](../experiments/2026-11-03-init-comparison-plan.md) | 今回追加した深掘りと未実施の試験仕様 |

CSVは案内のための対応づけであり、全機能の正しさの認定ではありません。原資料にない細目や新しい要求が見つかったら、根拠と完了条件を加えます。全チャット・全成果物の最終照合自体もR33の残件です。「全ての約束を既に検査した」とはしません。

## 状態・優先度・依存の読み方

| state | 意味 |
|---|---|
| partially-implemented | 一部を実装済み。実装済みの範囲と残る機能・受入を各行に記す |
| implemented-hw-unverified | 設定・実装はあるが実機未確認。全機能完成とはしない |
| historical-host-qemu | 過去のhost/QEMU記録あり。現在のrevision、実機、性能の再現は別 |
| static-only | 文書・source・生成物の静的照合。buildや動作確認ではない |
| design-only | 比較・設計・実験計画まで。製品実装や本計測は未実施 |
| not-implemented | 製品側の必要な処理が未実装 |
| approval-pending | 利用者の選択・承認待ち。回答なしで製品仕様を決めない |
| dependency-pending | 前提の設計・実装・機材・証拠待ち |
| deferred | 利用者の指示等により意図的に延期。検出・監視は残す |
| not-selected | 現条件で不採用・対象外。実装待ちとはしない |
| conditional | 再評価条件を満たしたら調査・実験へ戻す |

P0はreleaseや通信・特権操作に先立つ安全・信頼・復旧の条件、P1は製品機能と検証、P2は保守・最適化・将来比較、P3は条件付き候補です。P0の全項目が今すぐ実装できるわけではなく、`depends_on`が満たされる順に進めます。承認待ちで止まるのは該当範囲だけとし、安い静的照合や文書整理を一律に後回しにしません。

`evidence_paths`は確認に戻るrepo内の資料・実験・実装、`pr_urls`は変更の背景です。PRがmerged、CIがgreenでも、その中の未実施機能まで合格にはしません。`ci_scope`は確認の層を示し、特定のCIが通った証明には使いません。結果を閉じる際は実commit・CI run/job URL・binary hashを別の実験記録へ足します。

`depends_on`は残件IDの有向関係です。「全機能を実装し終えてから調べる」ではなく、当該の実装・測定・判断へ必要な前提を表します。完了後も原行は根拠へ接続し、未確認だけを別行へ分けます。単に行を消して残件数を減らしません。

## 先に進めるまとまり

2026-12監査のP0-1〜P2-3は[PR単位の計画](audit-plan.md)を正本とし、CSVの各Rの`next_step`から対応付ける。P0-1は#343で反映済み、P0-2のR02/R03→P0-4特権境界→P0-5通信前policy→P1-1接続/時刻→P1-2探索の順。P0-3のhost暗号成立確認は独立して先行し、P1-3 write/P1-4 UI/P1-5供給網、P2-1固定版/P2-2 compile/P2-3計測器・文書へ分ける。安い静的棚卸しは実機待ちにしない。

| 順 | 項目 | 先に行う理由と完了の境界 |
|---|---|---|
| 1 | R02 PR2とR03の認証・永続化境界 | [#355](https://github.com/uist1idrju3i/MSD-Linux/pull/355)で製品へ接続済み。[認証設計とQEMU根拠](../design/r02-login.md)を維持し、実機・rollback等の残件はCSVで追跡する |
| 2 | R29のCI改善、R25の監視、R24/R28/R31の追跡・判定・文書作業 | R25のBrotli修正・両arch gateとpublishは確認済み。週次監視を続け、個別判定表、CPU/IRQ/sysctl等の重複整理、公開導線を進める |
| 3 | R04/R07/R08とR05/R06 | [fetch UID・firewall](security/network.md)、[network・DNS段1/2](../design/network.md)、[NTS・HTTPS gate](../design/time-sync.md)は実装済み。完全path隔離、Wi-Fi接続・address管理と資格情報UI、実機受入は残る。RFC 5011は未実装・作業中断中 |
| 4 | R19/R20/R30 | init候補の調査から、共通計測器・構成成立・QEMU・実機の順に進む。今回のコミットは調査・計画であり、実測の完了ではない |
| 5 | R10/R11/R09/R37/R41 | RAUCのPKI・署名job・版下限・HTTPS入口は実装済み。探索・失効・鍵交代・freeze耐性と時刻を整える。Q1のhost署名失敗は保持し、追加決定でRAUC digest指定patchとML-DSA-87/CMS SHA-512へ直接移行。旧端末はSD焼き直し。TLSとdataのQ2/Q3、追加の未判断を分ける |
| 6 | R12–R18/R42 | 取得した実機でfirmware・全周辺・更新・電断・性能を測る。QEMUの制約を実機合格へ読み替えない |
| 7 | R22/R23/R26/R27/R29 | 実bundle・全license・外部toolchain・OCI stage/arm64・runnerまで監査し、cache/並列化は正しさと総費用で比較 |
| 8 | R32–R35/R44 | 公開導線、約束・成果物・CIの最終監査、OS改善提案、作業方法の振り返りを別々に納品。release判断は必要な機能と例外を明示して行う |
| 9 | R45 | Ruby/mruby等の対話toolとかな表示のruntime・font/consoleを選ぶ。英日併記と復旧入力を含む段階実装とし、かなだけの案を最終仕様にしない |

## 確定しないこと・延期・対象外

- 公開SemVerと内部版の契約・skill・checker、RAUC manifestと永続下限への接続は実装済みです。公開tagとrelease台帳の運用確認はR01に残します。
- 製品のroot lock、muromi（UID/GID 1000）、初回password、sudo 1.9.17p2で再認証後の全管理操作許可（sudo -iを含みNOPASSWDなし）、開発/物理復旧との分離は承認済みです。[R02設計](../design/r02-login.md)のPR2/R03は実装・QEMU確認済み。実機は未確認です。
- R25のBrotli修正版適用・両archのbuildとgate、mainのpublish/provenanceは確認済みです。週次監視を続け、検出・追跡Issue・公開ゲートは緩めません。QEMU/実機はこのOCI更新の範囲外です。
- initは未採用です。s6・OpenRC等を含む代替にも同じ安全条件を課し、systemdを前提として周辺実装を先に固定しません。
- Yocto移行は現条件で不採用です。還元したBuildroot改善の再確認と、将来の再評価条件は残します。旧計画に移行作業があることを理由に再開しません。
- RAUCは採用・導入済みです。Releases探索と実機受入は未完、全量/adaptiveの比較は[測定器Review](../experiments/2026-11-30-rauc-streaming-matrix/review.md)を含む過去記録と現在の受入を分けます。[Q1〜Q3](security/crypto-strength.md)の追加決定によるML-DSA-87/CMS SHA-512移行は実装済み。[PKI手順](../RAUC-PKI.md)のSecret照合・実機受入は別確認です。旧端末はSD imageを焼き直し、橋渡し経路は作りません。
- 暗号強化要望のQ1〜Q3は決定済みです。rootfs dm-verity hash、recovery bit数、password hash、GitHub attestation範囲は未判断として分け、速度/RAM/互換のtrade-offを利用者へ提示します。記録だけで現行設定を変えません。
- **libcamera/ISP、dm-verityの製品接続、別構築基盤**は条件付きです。依存と実機根拠が揃うまでは対応済みにしません。newlib等の用途限定候補は暗号移行と分けてR41で扱います。
- **SSH/VPN、GUI・公式ランチャー、Debian互換、newlibを汎用Linux libcへ置換**は現行の目的外です。周辺MCU等の別用途の比較は否定しません。

## 閉じるときの証拠

各行は、書いた次の操作、全ての完了条件、未確認範囲、要求する証拠層を照合してから閉じます。host stub、source設定、生成物、QEMU、実機を代用しません。5回未満・条件差・失敗・ログ欠落はそのまま残します。延期・対象外・保留解除の判断だけで「実装完了」にはしません。

この整理の再検査は[文書・台帳の検証記録](../experiments/2026-11-03-init-roadmap-validation.md)へ保存します。機械検査はID・参照・依存cycle・対応漏れを検出するもので、主張の技術的正しさやチャット全文の精読の代替ではありません。
