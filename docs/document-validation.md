# 文書の検査

[元の文書](CI.md)へ戻る。

文字の判定基準、例外の手順、DeepWiki設定の検査を説明します。CI全体の構成は元の文書を参照してください。

## DeepWiki設定

`agent-docs.yml`の`check`ジョブは[設定](../.devin/wiki.json)のJSON構造、ページ名、親子関係と参照先を調べます。上限は30ページ、リポジトリと各ページのノートを合わせて100件、1ノート10,000文字です。

```sh
python3 .github/scripts/check-deepwiki.py
python3 tests/check-deepwiki/run.py
```

検査が通っても、公開DeepWikiが再生成されたことや、表示された内容が最新であることは確認できません。

## 追跡テキストの文字範囲

`agent-docs.yml` は、Git で追跡しているテキストファイルが JIS X 0213:2004 の範囲内にあるかを検査します。印字可能な ASCII と TAB、改行を除き、公式の対応表にない文字はエラーです。第3・第4水準漢字は表に含まれていても警告し、簡体字の混入がないか確認を促します。`--strict` を指定すると警告も失敗になります。

Python の `euc_jis_2004` などの codec は公式対応表と異なる文字を受理または拒否するため、判定には使いません。検査器は Project X0213 の対応表を同梱し、その SHA-256 を確認してから読み込みます。

```sh
python3 .github/scripts/check-jisx0213.py
python3 .github/scripts/check-jisx0213.py docs/CI.md
```

引数を省略した場合は `git ls-files -z` が返す追跡済みファイルを検査します。シンボリックリンク、先頭 8 KiB に NUL byte を含むバイナリファイル、および対応表 `.github/scripts/data/jisx0213-2004-std.txt` は対象外です。submodule の gitlink は通常ファイルではないため対象外です。バイナリ判定を通ったファイルの UTF-8 エラーは検査エラーになります。パスを指定した場合はそのファイルだけが対象です。例外は `.github/jisx0213-allowlist.tsv` にタブ区切りの4列で記載し、理由を必ず添えます。

```text
file	<path-or-glob>	*	<reason>
quote	<exact-path>	<characters>	<reason>
```

`file` は一致するファイル内の範囲外文字をすべて許可します。`quote` は Markdown（`.md`）だけで有効で、指定文字をフェンス付きコードブロック、` {0,3}>` で始まる引用行、またはインラインコード内で許可します。Markdown 以外のファイルでは `quote` は適用されません。インラインコードは同じ行にある、開始と同じ長さの次のバッククォート列で閉じる扱いです。複数行にまたがるインラインコードは解析しません。使われていない例外は stale としてエラーになります。

同梱表は [Project X0213 の JIS X 0213:2004 対応表](http://x0213.org/codetable/jisx0213-2004-std.txt) から取得しました。取得日は 2026-10-19、SHA-256 は `388ae7822cbf0aecff09b8466dd630ea343673d01a3c7df9d61947ad1ad5b2dd` です。表のライセンス表記には “You can use, modify, distribute this table freely” とあります。
