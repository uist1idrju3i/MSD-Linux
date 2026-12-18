# 段階1の追加照合: OCI、CI、製品rootfs

[段階1の入口](stage1.md) / [採否と理由](stage1-surface-adoption.csv)

初回の照合はBuildrootの選択一覧、amd64 OCI最終段のAPT、CIの直接参照を対象とした。
今回はそれらに表れない部品を採取し、設定を変えずに既存の採用表または追加の採否に結び付けた。
採取結果のTSVは左から、項目、種類、版またはメタデータ、採否の参照名を示す。
既存のAPT項目を参照しても、版の照合には各TSVの値を使う。

| 範囲 | 照合表 | 採取元 |
|---|---|---|
| 最終OCIのarm64 APT | [arm64](stage1-surfaces/oci-final-arm64.tsv) | arm64 OCIのdpkg status。実行せずに採取 |
| OCI中間段 | [actionlint amd64](stage1-surfaces/oci-actionlint-amd64.tsv)、[actionlint arm64](stage1-surfaces/oci-actionlint-arm64.tsv)、[QEMU amd64](stage1-surfaces/oci-qemu-amd64.tsv)、[QEMU arm64](stage1-surfaces/oci-qemu-arm64.tsv) | Dockerfileの固定FROMと構築段のdpkg status。Go段のarm64は固定FROM、QEMU段のarm64は最後のAPT処理直後を読む。後続処理はAPTを変更しない |
| 非APTの最終OCI同梱物 | [amd64](stage1-surfaces/oci-static-amd64.tsv)、[arm64](stage1-surfaces/oci-static-arm64.tsv) | `docker export` の `/usr/local/bin`、`/opt/qemu`、`/opt/zizmor` の非directory。link先も照合 |
| actionlintの静的module | [amd64](stage1-surfaces/oci-actionlint-modules-amd64.tsv)、[arm64](stage1-surfaces/oci-actionlint-modules-arm64.tsv) | 最終OCIの各binaryを `go version -m` で読む |
| runner同梱ツール | [amd64](stage1-surfaces/runner-amd64.tsv)、[arm64](stage1-surfaces/runner-arm64.tsv) | GitHub公開の同梱表にあるInstalled Software。記載のAPT、tool cache、表と箇条書きを照合 |
| 間接Actionとbundle | [参照とentrypoint](stage1-surfaces/action-graph.tsv) | ローカルおよび固定版manifestの子参照を再帰的に追い、Nodeのentrypointを取得してSHA-256を照合 |
| 製品overlayと生成後rootfs | [overlay](stage1-surfaces/rootfs-overlay.tsv)、[SquashFS](stage1-surfaces/rootfs-product.tsv) | 製品defconfigが選ぶoverlayの追跡ファイルとSquashFSの非directoryを別々に照合 |

## 採取元と再照合

- OCI: `ghcr.io/uist1idrju3i/msd-dev:inputs-c3bbbbae38bc9629` の
  amd64 manifest `sha256:068de89b89efdffbe41957e71785c5e93c43fb5cc6293a9e5d544e26f90ae4bd`、
  arm64 manifest `sha256:d25cc192c50673a3f4205fb268b896b512aac844de4b7f5db123bfd5cbfcfbdb`。
  それぞれ `docker pull --platform linux/<arch>`、`docker create` で取得し、
  `docker export` を `final-<arch>.tar` に保存する。
  `docker cp` で `/var/lib/dpkg/status` を `final-arm64.dpkg` に、
  `/usr/local/bin/actionlint` を手元に取り出して `go version -m` の結果を `final-<arch>.go` に保存する。
  amd64のactionlint内のGo版は、[12月18日の更新](../../experiments/2026-12-18-dev-image-refresh.md)で再採取した値に更新した。その他の追加照合表は上記の採取時点の値。
  中間段は `docker buildx build --target <stage> --load -f docker/msd-dev.Dockerfile .`
  で取得し、同様にstatusを `<stage>-<arch>.dpkg` に保存する。actionlint arm64の
  APT一覧はDockerfileと同じdigestのGo baseを `docker create --platform linux/arm64` して得る。
  QEMU arm64のAPT一覧は `WORKDIR /tmp/qemu` より前だけを入力Dockerfileとし、
  arm64を実行できるBuildx builderで `--platform linux/arm64 --target qemu` を指定して採る。
  今回はx86-64ホスト上の固定Debian arm64 baseを展開し、PRootとQEMU user modeで同じ二つの
  APT処理を実行した。`dpkg --print-architecture` と `dpkg-query` でarm64と主要な構築依存を確認した。
- runner: 固定commit `f4a4cde3482c9e05ed4015515fbce0767e404fa9` の
  [amd64 20261129.15.1](https://github.com/actions/runner-images/blob/f4a4cde3482c9e05ed4015515fbce0767e404fa9/images/ubuntu/Ubuntu2604-Readme.md)、
  [arm64 20261207.209.1](https://github.com/actions/runner-images/blob/f4a4cde3482c9e05ed4015515fbce0767e404fa9/images/ubuntu/Ubuntu2604-Arm64-Readme.md)
  を `runner-<arch>.md` に保存する。PR #395のproduct CVE scanログではamd64の版が一致した。
  他のjobに実際に割り当てられるimageは別の版になり得る。
- Action: `.github/workflows` の直接参照から、固定commitのraw `action.yml` を取得する。
  `owner/repo[/subpath]@SHA` の `/` を `-` に置き換え、末尾に `.yml` を付けて保存する。
  manifestの各 `uses` にも同じ処理を行う。Nodeの `main`、`pre`、`post` は
  manifestのdirectoryからの相対pathで取得し、同じ名前の末尾を `:<hook>.js` に変えて保存する。
  `setup-dev-image` のローカルmanifestはリポジトリから直接読む。
- rootfs: 製品defconfigで別の出力先にBuildrootを構築し、`images/rootfs.squashfs` を
  採取先に置く。`unsquashfs -lln` でpath、種類、link先、device番号を読む。
  採取時のMSD/Linuxは `bb0a3dce22dc3be08052c709c75e1f7b475e75dc`。
  Buildrootと開発OCIは [段階1の固定版](stage1.md) と同じ。
  この構築で生成したSquashFSのSHA-256は
  `ddc6c9d2473aafa7abe3a568eb0cbf0dc5c5c4945ac0801d2c853ce41e1f18fe`。
  overlayの46ファイルはすべて生成後の一覧にもあった。
  現在の製品rootfs表は[段階3の最終構成](../../experiments/2026-12-18-t57-stage3-reduction.md)
  のSquashFSに対応する。製品rootfsを再照合する場合は、その構成の
  SquashFSを採取先に置く。他の採取結果は初回から変更していない。

採取先を引数に渡す。Python標準ライブラリーと `unsquashfs` を使う。

```sh
python3 docs/research/component-options/stage1_surfaces.py path/to/evidence
```

`missing=0` は採取した各項目に対応する行があることを示す。余分な行、重複、
種類・版・メタデータの差、存在しない採否への参照も失敗させる。
設定や使い方が共通する項目は、一件ずつ照合したうえで同じ採否を参照する。
製品rootfsは、Buildrootのインストール記録で所有packageを一意に確認できる項目を
`buildroot:` で既存の部品表に結び付ける。overlayや生成時に加わる項目は追加の採否を参照する。
製品の `/usr/bin/passwd` は、post-buildが上書きするため、置換後の `msd-data-unlock` を参照する。

## 照合の限界

runner表は公開カタログであり、jobで採取した全OS packageや実行履歴ではない。
ActionのNode bundleは実物を照合したが、内包モジュールの完全なSBOMは取得していない。
ShellCheckの静的依存、QEMUの組み込みコードのlink単位といった、
公開された実行ファイルだけでは列挙できない内部依存も照合の外である。
中間段では非配布のbuild cache、展開したsource、object一式は照合しない。
rootfsのdirectoryは構造なので件数に含めない。内容の同一性や実行時動作は証明しない。
個別部品の全上流option・既定値の採否、段階2の実効引数の採取、段階3・4の設定変更は、この照合の対象外。
