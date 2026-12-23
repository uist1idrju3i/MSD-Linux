# CIでカーネルfragmentの不一致を見逃さない

[実験記録の入口](README.md) / [無線規制DBの検証で見つかった不一致](2026-12-23-wireless-regdb.md)

## 原因と修正

[#441のbuildログ（job 158182410412）](https://github.com/uist1idrju3i/MSD-Linux/pull/441/checks?check_run_id=158182410412)には `expected CONFIG_NODES_SHIFT=1, got n` と出ていた。fragment検査が終了値1を返した後も、内側の `bash -c` は処理を続けた。最後の `genimage --version` が成功し、ステップも成功扱いになった。

[固定カーネルのarm64 Kconfig](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/arch/arm64/Kconfig)では `NODES_SHIFT` に `depends on NUMA` がある。製品は `# CONFIG_NUMA is not set` を指定しており、生成設定に `NODES_SHIFT` がないのは仕様どおりだった。検査器の判定は変えず、製品fragmentから不要な `CONFIG_NODES_SHIFT=1` を除いた。

検査ステップの内側を `bash -euo pipefail -c` に変えた。同じ問題があった成果物梱包ステップでも、イメージの圧縮に失敗したらライセンスの梱包へ進まないようにした。ほかのworkflowとcomposite actionにある内側の `bash -c` も確認した。単独コマンド、`&&` で連結した処理、既に `-e` がある処理と、明示的な `shell: bash` で出力を採取するキャッシュ統計は変更しない。

## ローカル再現

基準の製品ツリーは `3973286ce8b1400f062ddee93e11683c0e1c310b`。Linux 6.18.64の生成済みarm64 `.config`（SHA-256: `b42f416f6c712167aababac6c6625ff6605c1cca6c69fa595e29a3fc85827b5b`）と同じ出力先のイメージ用ツールを再利用した。開発用イメージのIDは `sha256:bfbe86ec0e076201a90cba4efce548587b3f1e03d395f09f48dcfc2f7f343f65`。作業ツリーを `/work`、既存の製品出力を `/work/output` に読み取り専用でマウントした。各条件でworkflowの `docker/msd-dev` に渡す `bash` コマンドを1回実行し、終了値を[生CSV](2026-12-23-kernel-fragment-ci.csv)に記録した。

| 条件 | ステップ終了値 | 観測 |
|---|---:|---|
| 変更前のシェルとfragment | 0 | 検査の不一致1件。後続のバージョン表示を実行 |
| 修正後のシェルと変更前のfragment | 1 | 同じ不一致1件。後続のバージョン表示は実行しない |
| 修正後のシェルとfragment | 0 | 生成設定と一致。後続のバージョン表示を実行 |

ホスト試験はworkflowから内側のコマンド列を取り出し、不一致なら終了値1、一致なら3つのバージョン表示に進むことを確認する。梱包の負の対照はイメージを置かずに実行した。旧ステップは `xz` が失敗してもライセンスのアーカイブを作って終了値0、新ステップはアーカイブを作らず終了値1だった。

全体の製品ビルド、QEMU、実機試験は実施していない。
