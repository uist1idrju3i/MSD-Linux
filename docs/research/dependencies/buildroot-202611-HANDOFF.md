# Buildroot 2026.11更新候補のWIP引継ぎ

[監査本文](buildroot.md) / [実験記録](../../experiments/2026-12-07-buildroot-202611.md)

採用完了ではない。コンテキストを切り替えても継続できるよう、更新候補と確認済み範囲を保存する。
branchは`devin/1796651421-buildroot-2026.11`。
最新main `e120b6b05f0887ce6da42558d4e4f84d4f466794`はcommit前に取り込んだ。
rebase・force pushは行っていない。追跡差分の保全stashは削除していない。

## 実行中のbuildを再起動しない

| 対象 | container | log |
|---|---|---|
| baseline | `b8285cf67b7d` | `output-buildroot-202611/baseline-02.log` |
| candidate | `d0ebc9739c25` | `output-buildroot-202611/candidate-build.log` |

両者は独立出力で継続中である。終了event監視のtool shell IDは`04f3e4`。
終了時に同directoryの`baseline-02-docker-exit.json`と`candidate-docker-exit.json`へ
保存する。実際の終了値は`Actor.Attributes.exitCode`を読む。
古いbuildの成功を推定せず、この値と最終logを確認する。

baselineのsourceはa063ec6の独立worktreeである。
新mainとの製品入力差分はなく、開発imageも両者共通なので再buildしない。
candidateはdirty入力で開始し、その後mainを取り込んだ。最終のversion記録と混同しない。

## この段階で確認したこと

- Bootlin 2026.08-1の48 license file・24 source archiveの本文hash照合。
- pins consistency、pinsのhost試験、legal-info補足13試験、rauc-buildroot 33試験。
- main取込み後のpins試験は終了0。OpenSSL採用系列とQEMU known-heldを両方保持。
- 独立出力`hash-check-02`で選択構成の`source`は終了0。rawは`forced-hash-02-tool-output.log`。
- backend/update runnerは終了0。network実binary未指定の7 skip等があり、全実binary試験の完了ではない。
- host OpenSSL 3.5.10にML-DSA-87とSecP384r1MLKEM1024が存在。`openssl-features-03.log`に検査件数2を明記。
- host probe初回のrg欠落と、次のheredoc空実行は失敗・無効試行として保存した。空実行の終了0を成功としない。

SDK sourceから取り出した`toolchain-*`、`review-toolchain-*`はraw資料であり、全部の読了を意味しない。
特にSDK全内包物の中間履歴とlicense宣言の差分の最終監査は未完了。
glibcのlicense宣言が詳しくなり、readline追加、binutilsの宣言にも差がある。
これらを「license変更なし」と一括処理しない。

## 残る受入れ

full buildの終了値、legal-infoとmanifest比較、host-rauc 3.5.10の
signing-digest/PKI/release-signing、実network binary指定の試験、
QEMU test-boot/test-ab、Image/rootfs/sdcardのサイズ、正規化kernel全設定、
全target file一覧、同一の新NVDによるSBOM/VEX比較が残る。
raw CSV・evidence archive・全監査記録の確定、最終版の文書検査も必要である。
OpenSSL/cryptsetup override・hash削除はこの段階では未受入れである。

新NVDは`output-buildroot-202611/nvd/current`。
snapshotは`279868d56a4fb01f19387afe98e643b18c56dba233e1e5995994750f9aec34ab`、
439,995件。古い`dl/buildroot-nvd/current`を現行CVE件数に流用しない。
新snapshotの検証と両側の同一DB利用を確認してから件数を記録する。

legal-info補足collectorはHEADのgitlinkを読む。
新gitlinkを含むWIP commitの後、実際のlegal-info成功後に新SDKの補足を収集する。
過去の出力・core file・無関係なevidenceはstageしない。本番公開PEM・秘密鍵は変更しない。
CIは監視せず、製品判断が必要な失敗ではgateを緩めず報告する。
