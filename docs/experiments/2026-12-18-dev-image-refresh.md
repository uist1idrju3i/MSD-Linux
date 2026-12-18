# 開発用イメージのTrivy検査とセキュリティ更新

- 基準: `d118b1105f9a91c311682386f89e5bbd327e000c`、公開済みのamd64イメージ `inputs-c3bbbbae38bc9629`
- 採否条件: 同じTrivy検査で公開ゲート対象0件、開発用コンテナーのホスト回帰試験に失敗なし
- 検査範囲: Linux amd64、構築とゲートの判定は各入力1回。性能や再現ビルドの検査ではない

## 固定入力と採否

| 入力 | 更新前 → 更新後 | 判断 |
|---|---|---|
| Debian APT | `20261207T121001Z` → `20261218T024810Z` | [固定snapshot](https://snapshot.debian.org/archive/debian-security/20261218T024810Z/)から修正版を取得。最終段で追加パッケージを入れる前に、ベースに入っているパッケージも更新する |
| Debian trixie-slim | `sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0` のまま | 配布元のタグは同じdigest。ベースの更新待ちで修正を遅らせない |
| Go builder | `1.27.4-trixie` → `1.27.5-trixie` | 静的リンクした標準ライブラリーの修正を取り込む。actionlintの版は据え置き |
| QEMU | `11.1.3` のまま | 署名鍵、tarballのhash、4 patch、構築オプションを維持。[11.1.4の保留理由](2026-12-07-dev-image-update.md)は変えない |

Goは[1.27.5のリリース記録](https://go.dev/doc/devel/release#go1.27.5)と[全27コミットの差分](https://github.com/golang/go/compare/go1.27.4...go1.27.5)を確認した。
JSON、MIME、HTTPのセキュリティ修正を採用する。Goのモジュール検証で追加されたML-DSA署名の確認は既定のまま使い、署名検査を無効にしない。
TLSの既定鍵共有の変更も維持する。新しい `GODEBUG` 設定は、actionlintの構築・利用に必要がないため追加しない。
`CGO_ENABLED=0` と `GOTOOLCHAIN=local` は維持し、Goの `LICENSE` は新旧のSHA-256が一致した。
固定版監視は既存のDockerfile読み取りからsnapshot、Go版、GoとDebianのdigestを検査する。監視対象や保留規則は変えない。

## Debianの変更履歴

新旧の最終イメージからdpkg一覧とcopyrightのSHA-256を採取した。
245件のうち版が変わったのは以下の7件で、追加・削除は0件。変更7件のcopyrightはすべて旧版と同じhashだった。
既存の[取得スクリプト](2026-12-07-dev-image-update.py)で、署名済みのInReleaseからPackages一覧と取得したdebのhashをたどり、3ソース・計4件のDebian変更履歴を照合した。

| ソース・パッケージ | 版の差 | セキュリティ修正と採否 |
|---|---|---|
| [glibc](https://tracker.debian.org/pkg/glibc): libc-bin、libc-dev-bin、libc6、libc6-dev | `2.41-12+deb13u5` → `2.41-12+deb13u6` | CVE-2026-136270（権限昇格）と文字変換、正規表現などの修正を採用。ARM SVEの計算、POWERのローダーも修正された。呼び出し方法や設定は変更しない |
| [linux](https://tracker.debian.org/pkg/linux): linux-libc-dev | `6.12.121-1` → `6.12.122-1` | Debianが採用した[6.12.122の安定版修正](https://cdn.kernel.org/pub/linux/kernel/v6.x/ChangeLog-6.12.122)を含むヘッダー。旧版ではCVE-2026-145924などが検出された。コンテナーのホストカーネルや製品カーネルは更新しない |
| [shadow](https://tracker.debian.org/pkg/shadow): login.defs、passwd | `1:4.17.4-2` → `1:4.17.5-0+deb13u1` | CVE-2026-150246の[オプション解析修正](https://github.com/shadow-maint/shadow/releases/tag/4.17.5)を採用。中間版ではnewuidmap/newgidmapの `pid:<fd>`、新版ではgroupmemsの `--root` が廃止された。いずれもイメージの構築やホスト試験では使わない |

`/usr/include/linux` と `/usr/include/asm-generic` の比較では、版番号を持つ `version.h` と、既存グループに参加する条件の説明が加わった `net_dropmon.h` だけが変わった。この二つのディレクトリーでは、設定やAPIへの対応は不要と判断した。
製品の選択や設定、各パッケージの代替案は変えない。

## 再現手順

`msd-dev:local` は書き換えず、候補を別タグへ構築する。
TrivyはCIと同じ0.77.0の固定digestを使い、スキャン対象とゲートの設定もCIとそろえる。元のスキャンJSONは公開しない。
ホスト試験は、コンテナーからGitの履歴を読める通常のcloneで実行する。

```sh
mkdir -p output
docker build --platform linux/amd64 -f docker/msd-dev.Dockerfile \
  -t msd-dev:refresh-20261218 .
docker save -o output/refresh.tar msd-dev:refresh-20261218
docker run --rm -v "$PWD/output:/work" \
  ghcr.io/aquasecurity/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36 \
  image --input /work/refresh.tar --scanners vuln,secret,misconfig \
  --format json --output /work/refresh.json
python3 .github/scripts/trivy-gate.py gate output/refresh.json
MSD_DEV_IMAGE=msd-dev:refresh-20261218 docker/msd-dev \
  python3 .github/scripts/run-host-tests.py --jobs 2 --output-dir output/refresh-host
```

## 検査結果

[前後の生値](2026-12-18-dev-image-refresh.csv)。旧版は公開済みイメージ、新版はamd64で再構築した候補を使用した。
同じ版・設定のTrivyで公開ゲート対象は51件から0件となり、終了値は1から0になった。
ゲートと除外設定には手を加えていない。
新版のactionlintはGo 1.27.5で構築され、amd64の外部モジュールの版は変わっていない。
QEMUは11.1.3と表示され、ビルド中にtarballの署名・hashとパッチの適用を確認した。

段階1の照合はamd64のAPT 245件とactionlint内のGo関連13件で、欠落・余分・重複・不一致がすべて0件だった。
ホスト回帰は最初の実行で19組中16組が成功した。残る3組は、Gitのリンク先をコンテナーにマウントしなかったため `not a git repository` で失敗した。
同じイメージで作業ツリーを元のパスに、Gitの共通ディレクトリーをその元のパスに読み取り専用で渡すと、`rauc-update`、`release-signing`、`rauc-pki` はすべて成功した。

候補イメージ内で、既存の段階3削減前の製品イメージを使い、`board/cardputerzero/qemu/test-boot.sh` と `test-ab.sh` を実行した。両方とも終了値0で、初回起動と再起動でログインを確認した。readyまでの時間はAで456秒と77秒、Bで423秒と75秒だった。製品はこの確認のために再構築していない。

[修正版が報告されなかった高・重大の174件](2026-12-18-dev-image-refresh-unfixed.csv)は残る。
内訳は重大4件、高170件で、2026-12-18のTrivyの報告に基づく。配布元に修正版が存在しないことや、イメージ内での到達性を全件確認した結果ではない。
amd64の検査結果をarm64に外挿しない。arm64のビルドとゲートはCIで確認する。
