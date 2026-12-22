# R33の予備監査（2026-12-22）

[検証の入口](README.md) / [残件一覧](../pending-work.csv) / [監査の実施順](../audit-plan.md)

**予備監査。R33は未完了。** 基準は `82a688eae96b12f9f65174dbcdfe7d238f7227fb` の `origin/main`。今回は12月の文書3タスク、初期リリースのBluetooth除外、ホスト試験、段階4のDNS記録を対象に、公開リポジトリの差分・原記録・取得できたCIを照合した。[既存のセッション監査](session-audit-2026-11-15.md)と今回の照合を合わせても、全会話・全計画を見終えたわけではない。R31（全文書）とR32（公開導線）の受入れは未確認。

## 要求と証拠の照合

| 要求 | 基準mainで確認したもの | 実行の証拠・残る条件 |
|---|---|---|
| Task 62: DeepWiki設定を検査 | [#433](https://github.com/uist1idrju3i/MSD-Linux/pull/433)（`891062a8`）で[検査器](../../../.github/scripts/check-deepwiki.py)、[テスト](../../../tests/check-deepwiki/run.py)、[`agent-docs.yml`](../../../.github/workflows/agent-docs.yml)の実行入口を確認。 | #435・#436のcheckで設定検査とテストの各stepが成功。公開DeepWikiの再生成・表示は未実施。 |
| Task 61: 長文9件を目的別に分割 | [#434](https://github.com/uist1idrju3i/MSD-Linux/pull/434)（`17d69302`）と[分割記録](../document-map.md)に現行文書から選び直した9件を確認。 | 当時の保存照合と、今回読んだ後続CIのリンク・サイズ検査は別。元の候補CSVは取得不能で、元の9件との一致は判定しない。 |
| Task 60-A: 出荷構成とネットワークを現行化 | [#435](https://github.com/uist1idrju3i/MSD-Linux/pull/435)（`8bf22699`）の[ビルド文書](../../BUILD.md)と[ネットワーク設計](../../design/network.md)を確認。 | [check](https://github.com/uist1idrju3i/MSD-Linux/actions/runs/51039124967/job/157582481067)はPR head `c22fa45c`。文書リンク・サイズ・実験索引・DeepWikiの検査とテストが成功。製品buildはスキップ。 |
| Task 60-B: 権限・書き込み・CIを現行化 | [#436](https://github.com/uist1idrju3i/MSD-Linux/pull/436)（`82a688ea`）の[権限](../security/privileges.md)、[書き込み](../../design/write-policy.md)、[Wiki設定](../../../.devin/wiki.json)を確認。Task 60の両マージで実験原記録への差分はない。 | [check](https://github.com/uist1idrju3i/MSD-Linux/actions/runs/51039138688/job/157582527265)はPR head `a3bfa126`。Aと同じ文書検査・テストが成功。製品buildはスキップ。 |
| Task 79: 初期リリースでBluetoothを除外し、Wi-Fiを維持 | [#432](https://github.com/uist1idrju3i/MSD-Linux/pull/432)（`61c56bd7`）の[製品実験](../../experiments/2026-12-22-t79-no-bluetooth.md)と[測定CSV](../../experiments/2026-12-22-t79-no-bluetooth.csv)に生成物のハッシュとQEMUの条件を確認。 | [製品build](https://github.com/uist1idrju3i/MSD-Linux/actions/runs/51005402384/job/157468535548)はPR head `f05a2605`。A/B起動・再起動、GPIO6のスモーク、強化回帰検査が成功し、強化結果のアップロードをログで確認。生成物本体は未取得。実機でのWi-FiとBluetooth部の電源は未確認。 |
| Task 57: 段階4のDNS失敗と実効値を保存 | [#413](https://github.com/uist1idrju3i/MSD-Linux/pull/413)（`ebb0e23c`）の[本文](../../experiments/2026-12-20-t57-stage4-dns-sysctl.md)と[CSV](../../experiments/2026-12-20-t57-stage4-dns-sysctl.csv)は旧証拠ブランチの変更2ファイルと同一。 | 記録の保存を確認。sysctl候補は保留。試験器のrevisionと製品イメージの条件は実験記録に従い、基準mainで再測定した値として扱わない。 |
| Task 42: ホスト試験の断続的な失敗を切り分ける | [試験記録](../../experiments/2026-12-22-t42-host-test-flakes.md)に基準 `7ecf15b4`、開発用イメージID、失敗時と再試験時の実行条件を確認。 | ホスト試験の記録であり、QEMUや製品構築の証拠ではない。参照された旧CIログの再読は未実施。 |

Task 79の生成物のSHA-256は測定CSVに記載されている。QEMU 11.1.3で測った製品イメージの記録と、上記CIの強化結果は別の証拠である。CIの成果物 `kernel-hardening-report`（ID `17532360694`）はAPIで有効期限内と確認でき、記録された圧縮ファイルのSHA-256は `3891883a34a8362cb2550197e6d6d6b9329ec65aaad22e96ce2f53c2273c34d6` だった。未認証のダウンロードはHTTP 401のため取得不能。内容とSHA-256の実照合は未実施。

## 未確認の内訳

- **取得不能:** 元セッションのタスク一覧・添付を照合できる原資料は今回の入力から取得できなかった。Task 61の元候補CSVも未回収。未取得のCI成果物は期限切れと断定せず、取得可否の確認を残す。
- **未実施:** 全要求を対象にした逆引き、残りのCIログと生成物本体の照合、公開DeepWiki・サイトの受入れ、基準mainでの製品再試験。今回読んだのは上記3ジョブのログであり、他ジョブの成功表示をログの確認に代えない。
- **保留:** R31/R32受入れ後のR33の完了判定。段階4候補の採用判断とStandard/Liteの実機受入れは別に扱う。QEMUで実機のLCD、キーボード、I2C、無線、SD内部、物理電源断、firmware trybootを確認したことにはしない。

次回は[計画履歴](planning-history.md)と[実験一覧](../../experiments/2026-12-index.md)を手掛かりに、対象の会話と承認済み計画の版を確定する。要求ごとにmainの差分、試験のrevision・入力、CIログと成果物、その有無を対応づけ、取得不能・未実施・保留と照合した件数・範囲を記録する。
