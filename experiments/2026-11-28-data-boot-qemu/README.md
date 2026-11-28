# LUKS2起動試験の証拠

このbranchは製品sourceではなく、PR C段2・段3の公開できる証拠を保存する。
実験の条件・再実行・各caseの結果は製品側の
`docs/experiments/2026-11-28-data-boot-qemu.md`と
`docs/experiments/2026-11-28-data-boot-interruption.md`にある。

- `stage2-evidence.tar.gz`は段2の元archive。SHA-256は`936cf9385bdc9adf04b64027de635a375b5c8123f355015f1087faf1442dfd4d`。
- `stage3-evidence.tar.gz`は1661 member。SHA-256は`6f4e9dde083b99d4829393011eb404040e038bbe989600cdcead6ae9cc7e71d8`。
- `stage3-evidence.manifest.json`はarchiveと全memberのhashを持つ。作成後に全memberを読み戻して照合した。
- `results.csv`は全111試行。`selected=True`の修正後76件は成功、152起動はQMP quit・終了値0・reap・fallbackなし。旧試行は最終結果に混ぜない。
- raw imageは含まない。不要imageはログ等のtar読戻し照合とfull SHA-256保存後に削除した。保全capsuleと削除記録は主archive内の`raw/output/pr-c-stage3-retained-evidence-01/`にある。
- 最終文書検査は同branchへ追加保存する。取得したcommitの`SHA256SUMS`で各fileを照合する。

- `review-evidence-01.tar.gz`はPR #316の追加検査55 member。旧GPIO6のrw残留、修正後のroと書込み拒否、mountとhealthを分離した再検査を保存する。SHA-256は`f0601668f9bd6839c2046255979877610bcf5014c2075e61605c2def530d0092`。
- `review-evidence-01.manifest.json`は全memberの読戻しhash、`review-results.csv`は追加3対照の値である。元のarchiveと111試行CSVは上書きしない。取得手順は製品側の`docs/experiments/2026-11-28-data-boot-review.md`にある。

PIN・recoveryの値やそのhash、RAM snapshotは保存しない。
QEMUの停止・復旧が成功しても、実SDの電断・LCD・keyboard・firmware trybootの確認とはしない。
