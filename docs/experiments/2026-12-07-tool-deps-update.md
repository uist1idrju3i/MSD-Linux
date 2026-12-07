# 監査toolとfonttoolsの依存更新

## 事前計画

- 状態: 完了、host限定
- 基準: `a063ec6bcf149944497b55dbdb6dd71f65985d31`
- 目的: zizmor 1.32.0から1.33.1、Trivy 0.76.2から0.77.0、fonttools 4.68.0から4.69.1へ進める。
- 変える条件: toolの版と公開hashだけ。workflowのscanner・gate条件、logoの生成code・Lato Bold 2.007・入力geometryは維持する。
- 採否条件: hash付きinstall、offline監査、Trivy回帰試験、logoの旧新byte照合が全て成功すること。差があれば原因と残件を明記する。
- 回数: 各版1回。処理時間の性能比較ではなく、生成物の同一性を比較する。比較器の負対照は写しの1 byteを変更して不一致を検出する。
- 環境: hostにはrsvg-convert・ImageMagick・libwebp・Latoがなく、sudoもno-new-privilegesで使えない。開発imageを基にした使い捨てcontainerへ描画依存を追加する。repoのDockerfileは変更しない。
- 手順: 同じcontainer・font・生成codeで旧新のSVGを生成し、render.shで派生物を作る。canonical fileとの比較と旧新比較を分ける。QEMU・製品buildは行わない。

## 実行と結果

zizmorはrequire-hashesで旧新をinstallし、両方で`.github/workflows/`と`.github/actions/`の10入力をoffline監査した。結果は旧新とも`[]`で終了0。新auditのdangerous-checkoutを除外していない。Trivyは固定GHCR digestをpullし、実binaryの`Version: 0.77.0`を確認した。gate、SBOM、scopeのhost回帰試験と、actionlint・shellcheck・check-pinsは終了0だった。scanner条件とgateは変更していない。

logoの比較にはDebian bookworm-slim `sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e`を使い、同じcontainerに描画toolとfontを追加した。Lato Boldの内部versionは`Version 2.007; 2014-02-27`。Python 3.11、ImageMagick 6を用いた。原文のfontとtool、入力と全出力hashは[metadata](2026-12-07-tool-deps-update-metadata.json)と[CSV](2026-12-07-tool-deps-update.csv)に残す。

最初に開発imageで環境を調べるとLato 2.015・ImageMagick 7だったため、logo比較には使わなかった。このcontainerはzizmor監査にだけ使った。hostのsudo制限を解除せず、repoのimage設定も変更していない。

[再現script](2026-12-07-tool-deps-update.py)でbeforeとafterの独立treeを作り、各版でSVG生成とrender.shを各1回実行した。fonttools 4.68.0と4.69.1の17成果物は全byteが一致し、追跡済みの17成果物とも一致した。新しい画像のcommitは不要で、public_htmlは変更していない。比較器は1 byte変更を不一致として検出した。

```text
{"compared": 17, "before_after_differences": 0, "canonical_differences": 0, "mutated_byte_rejected": true}
```

旧新のTTF読取りで次の同じwarningが出た。固定Lato fontのcreated fieldが低い値のためUnix時刻として扱う警告であり、環境の未読込みではない。fontは変更せず、両版で全成果物の一致を確認した。warningを消すためのfont書換えはしていない。

```text
'created' timestamp seems very low; regarding as unix timestamp
```

## 再現手順

1. 基準commitのrequirementsをbefore用に保存し、同じfontを入れたbookworm containerに旧fonttoolsをrequire-hashesでinstallする。
2. 次のbeforeを実行する。新requirementsをrequire-hashesでinstallし、after、compareを実行する。出力先`output-tool-deps-update/`が既にあれば、消さずに別の名前へ移して前回の結果を残し、照合してから実行する。compareは結果を`output-tool-deps-update/comparison.csv`に新しく書き、追跡している本記録のCSVは上書きしない。本記録と比べるときは、2つのCSVを照合する。

```sh
python docs/experiments/2026-12-07-tool-deps-update.py before
pip install --require-hashes -r docs/logo/tools/requirements.txt
python docs/experiments/2026-12-07-tool-deps-update.py after
python docs/experiments/2026-12-07-tool-deps-update.py compare
zizmor --offline --format=json .github/workflows/ .github/actions/
docker/msd-dev tests/trivy-gate/run.sh
docker/msd-dev tests/check-sbom/run.sh
```

変更履歴・license原文・監査結果は[証拠archive](2026-12-07-tool-deps-update-evidence.tar.gz)に保存する。[全中間版の採否](../research/dependencies/tool-deps-20261207.md)も参照。これはhostでの生成・監査の確認であり、実A53、arm64の新wheel実行、製品build、最新DBによるimage全体のCVE比較、CIは未実施。描画の目視検査ではなくbyte照合である。
