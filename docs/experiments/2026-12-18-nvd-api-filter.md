# NVD API同期と製品別filterの検証

- 状態: 完了
- 日付: 2026-12-18
- 担当: Devin
- 関連: [CIの運用](../CI.md#nvd-api-snapshotと製品別filter)、[NVD取得元の記録](../research/operations/nvd-source-options.md)

## 目的と仮説

NVD API 2.0からBuildroot `cve-check`が読むmirrorを作り、SBOMのCPE productと入力vulnerability IDに対応するentryだけへ絞っても、同じSBOMに対する判定が全件treeと一致することを確かめます。無関係なentryの走査を減らすため、filter済みtreeの方が全件treeより短時間で終わると仮定します。

あわせて、実際のNVD APIで初回同期が429で中断せず完了すること、同期後の追加実行が短い差分同期になること、KEV/EPSSの補助情報がgateを変えずにstateへ入ることを確かめます。

## 採否の基準（結果を見る前に書く）

- 判定一致: fixtureのfull treeとfiltered treeで、Buildroot `cve-check`の出力JSONがbyte列として一致すること。
- 性能: 10,000件のfixtureでは、filtered treeの走査時間中央値がfull treeの20%未満であること。mirror複製では、indexとhardlinkを使う方式の中央値が、全entryを読み・hashし・byte copyする方式の50%未満であること。
- 実API: 初回同期がHTTP 429で終了せず、manifest schema 2、entry index、filter manifest、VEX、stateを生成できること。
- 差分同期: 実APIの直後の追加同期が120秒未満で完了し、base/head相当の2回目でAPIを再同期せず同じsnapshot IDを使えること。
- 補助情報: KEV/EPSSの値がstateへ入り、PR gateの成否条件には使われないこと。

いずれかを満たさない場合は、その部分を不採用または未確認として扱い、0件成功とは扱いません。

## 条件

| 項目 | 値 |
|---|---|
| 基準の commit | `da54ae563ce8ccf518baca71cdfa6e690f30eda6`に未commitのoverhaul変更を重ねた作業tree |
| Buildroot submodule | `fdd5941e9753447802dc5fdcd67da3fc31f86659` |
| ホスト | Ubuntu 22.04.5 LTS、Linux 6.8.0-1060-aws x86_64 |
| Python | host 3.12.16、開発用container 3.13.5 |
| Buildroot | `vendor/buildroot`の現行submodule。直接変更なし |
| 出力先と状態 | `output-cve-research/`と`dl/buildroot-nvd/`。どちらも生成物でcommit対象外 |
| 変える条件 | NVD treeの水準はfull/filtered。同期は初回/差分。KEV/EPSSはfixtureと実API |
| 変えない条件 | 同じSBOM、同じBuildroot `cve-check`、同じhost、同じ例外一覧 |
| 繰り返し | 走査時間は5回。中央値と最小・最大を記録する。実API同期は負荷を避けるため1回、差分は1回 |
| 入力とバイナリ | 実SBOMは作業treeの`output-cve-research/images/sbom.cdx.json`。fixtureはrunnerから再生成できる |
| 初回と失敗の扱い | 429や通信失敗は成功回数に混ぜず、捨てた試行として記録する |

結果確定時のscript SHA-256は次のとおりです。

| file | SHA-256 |
|---|---|
| `.github/scripts/fetch-nvd.py` | `696f67a7c5f2b4021d3a68e90369346cf42947fcf4be372ab5cfa6e32dca2460` |
| `.github/scripts/cve-monitor.py` | `580915005548d074d0e0487a0a5366b337c189c40a2f3ac98c49a51d7e9d8eb8` |
| `.github/scripts/vulnerability-intel.py` | `877cfc3f27d4a94ea6f99c04d8c556f8988d20372d7f6591590eead55e27c25d` |
| `tests/fetch-nvd/run.py` | `7549a89ed8fa43c99170fe2c0d6a15e938638118fdfabe82062309b41a087473` |
| `tests/cve-filter-equivalence/run.py` | `d2ac52a41cee9c4e94d22485da23ff535c59e11fa49eeb03454beb369f4e7d70` |
| `tests/cve-filter-equivalence/benchmark.py` | `63b3a6339d1e5f253881fc9c32962c4fde76fe7133508734b2222edbc5360277` |
| `tests/fetch-nvd/benchmark.py` | `ab673e9e1d2ac8c18509cc51313f30041c05a54908a986b790abccb952610dc1` |
| `tests/vulnerability-intel/run.py` | `b721fbaae0c8f30921b9f36df3521062da9fe1e58853719ace0cd342adf8e710` |

実APIの初回bootstrapは、`resultsPerPage=2000`を明示する前の同一取得器本体で開始しました。完了後の差分同期と最初のfresh cache reuseも、その時点のscriptで実行しました。その後、CVE objectの`lastModified`必須化、API page size一致、filter出力先の重なり禁止、intel schema強化を加えたため、表のSHA-256は最終patchのscriptです。最終scriptではAPIへアクセスしないfresh cache reuse、filter、scan、state生成を再実行しました。明示した`resultsPerPage=2000`は別途実API 1 pageで受理を確認しましたが、最終scriptだけでの全件bootstrapと差分API再実行は負荷を避けるため行っていません。この差を成功の根拠から分けます。

## 手順

```sh
python3 tests/fetch-nvd/run.py
python3 tests/cve-filter-equivalence/run.py
python3 tests/check-cve-monitor/run.py
python3 tests/vulnerability-intel/run.py
python3 .github/scripts/fetch-nvd.py --nvd-path dl/buildroot-nvd/current \
  --sbom output-cve-research/images/sbom.cdx.json \
  --filter-output output-cve-research/images/nvd-filtered
```

走査時間は次のrunnerでfixture生成と5回計測を行います。CSVが既にあるときは上書きせず終了します。

```sh
python3 tests/cve-filter-equivalence/benchmark.py \
  --entries 10000 --iterations 5 \
  --csv docs/experiments/2026-12-18-nvd-api-filter.csv
python3 tests/fetch-nvd/benchmark.py \
  --entries 10000 --iterations 5 \
  --csv /tmp/nvd-copy-benchmark.csv
```

copy benchmarkのCSVは同じschemaなので、重複run IDがないことを確認して`2026-12-18-nvd-api-filter.csv`へappendします。

## 計測器の検証

走査時間の本計測前に、full/filteredの両方で`cve-check`がCVEを1件以上出力することを確かめました。filteredで0件になる場合は計測を使いません。A/A確認として、benchmark runnerが同じtreeの反復出力byte列を照合します。full treeとfiltered treeの出力が一致するかは、性能計測とは別にfixture equivalenceテストで確かめます。copy benchmarkのfull側は、indexのSHA-256と全fileの内容を照合してからcopyします。

offline testは取得器27件、filter equivalence 1件、monitorの既存fixture、vulnerability-intel 6件が成功しました。API応答のenvelope不正、CVE ID不正、重複、hash不一致、coverage不足でsnapshotを公開しないことも確認しました。

## 結果

fixture equivalenceテストは、full treeとfiltered treeの出力JSONがbyte列として一致し、CVE IDが`CVE-2026-0001`だけ、stateが`exploitable`であることを確認しました。

10,000件fixtureの走査時間は次のとおりです。生の値は[CSV](2026-12-18-nvd-api-filter.csv)にあります。

| tree | 最小 | 中央値 | 最大 |
|---|---:|---:|---:|
| full（10,000 entry） | 0.319952秒 | 0.394232秒 | 0.469342秒 |
| filtered（1 entry） | 0.054594秒 | 0.070513秒 | 0.091806秒 |

filtered/fullの中央値比は17.89%で、採否基準の20%未満を満たしました。fixtureでは両側ともCVE 1件を返し、計測が空走していないことを確認しました。10件と100件の小さい予備試行ではprocess起動の固定費が支配し、filteredがfullより遅い値も出ました。これは採否対象外で、10,000件fixtureのrunnerが正しく反応することを確かめるための確認です。

mirror複製の10,000件fixtureでは、全entryを読み・hashし・byte copyする方式が中央値1.229255秒（最小1.182198秒、最大1.317028秒）、indexとhardlinkを使う方式が中央値0.423799秒（最小0.361671秒、最大0.429220秒）でした。中央値比は34.48%で、採否基準の50%未満を満たしました。ただしこの比較は複製コストだけです。新方式でもscan対象のentryはfilter時にSHA-256を照合するため、無関係なentryまで毎回検査しない設計の効果を示す値であり、integrity検査を省略する意味ではありません。

実APIの結果は次のとおりです。API keyは使っていません。

| 項目 | 値 |
|---|---:|
| 観測したNVD `totalResults` | 449,615件 |
| bootstrapの保存entry | 21,242件 |
| bootstrapのAPI page / request | 226 / 226 |
| bootstrapのretry | 2回 |
| bootstrapのscript内部時間 | 1,797.780秒 |
| bootstrap内容の最終snapshot ID | `087ee692b67f90a873b0793f0ae4300a8dbd132652015059afe0822a37a43ca3` |
| coverage product / 入力CVE | 52 / 9 |
| filter後のCVE file | 21,242件 |

初回同期は429で終了せず、manifest schema 2、entry index、filter manifestを生成しました。retry 2回は bounded retry内で回復し、失敗として扱っていません。保存entryが少ないのはAPI応答の全件走査を省略したためではなく、52 productと9 input CVEに対応しないCVE JSONをcacheへ残さないためです。mirrorのapparent sizeは169 MiB、tar+gzipした参考値は25 MiBでした。filter済みtreeはhardlinkなので、同じfilesystem上では entry の実体を二重に持ちません。

最終scriptによる差分同期は1 request・1 page・更新0件で、script内部2.026秒、filterを含むwall clock 11.47秒でした。snapshot IDは変わりませんでした。fresh cacheを使う2回目はAPI requestなしで同じsnapshot IDを使い、filterを含むwall clock 9.19秒でした。どちらも120秒未満です。明示した`resultsPerPage=2000`の1 page確認は、2,000 row、`totalResults` 449,615、1.292秒、retry 0でした。

実SBOMに対するBuildroot `cve-check`は終了値0、wall clock 2.95秒でした。VEXは2,120件で、stateの内訳は`resolved` 2,099件、`exploitable` 12件、`resolved_with_pedigree` 7件、`in_triage` 2件でした。KEV/EPSS取得は5.29秒で成功し、KEV catalog 1,853件、EPSS queried/matched 2,120/2,120、CVE単位のKEV一致は3件でした。生成stateはcomponent 114件、VEX 2,120件、finding 13件、in_triage 2件、CPE/versionありはtarget 32/56・host 33/58でした。base/headへ同じstateを置いたPR gate試行は、新規差分なしで合格しました。KEV/EPSSは表示用で、gate条件へ入っていません。

EPSSの確認では、`limit`を付けずに120件分のIDをqueryした応答は`total=109`・返却100行でした。`limit=200`と`limit=2000`では109行が返りました。このため実装は`limit=2000`を明示し、`total`と返却行数の不一致をエラーにします。

最終patchのscriptでは、NVD APIへ再アクセスせずfresh cache reuse、filter、実SBOMの`cve-check`、state生成を再実行しました。filterは21,242件、52 product、9 input CVEで終了値0、`cve-check`も終了値0、VEXは2,120件、stateのfindingは13件でした。生成VEXはCycloneDXの`affects`順序だけが変わり得るため、配列順序を正規化した比較では初回実測時の2,120件と一致しました。この再実行は最終scriptのsmoke確認であり、全文書検査と並行したためwall clockは性能値へ使いません。

## 捨てた試行と経緯

- gzip対応前の実API初回同期は、25ページ・1,291 entry、50ページ・3,874 entryまで進んだ時点で中断しました。中断は429ではなく、gzip転送へ変えるための計画内停止です。進行ログは作業用の`msd-cve-overhaul-work/live-bootstrap-pre-gzip.log`に残し、リポジトリには入れません。
- さらに前の初回同期は約180,000 entry、約1.2 GBの時点でHTTP 429になりました。匿名request間隔とretry上限の不足として扱い、成功結果には混ぜません。
- copy benchmarkの初版はfull側がhashを計算しながらindex値と照合していませんでした。計測器を修正し、表とCSVの値は修正後のrunnerで取り直しました。
- bootstrap当時のsnapshot IDはCVE IDと内容hashだけを使う`3b37d49a874b5f97fed15f476b678790ffe183420d13f98df83a0f2368ab1abf`でした。最終実装ではindex内のlastModified・product metadataもsnapshot IDへ含めるため、同一21,242 entryの内容・hash・metadataを4.743秒で再照合し、最終IDへ移行しました。内容そのものは再取得していません。

## 結論

fixtureでは、製品別filterが判定を変えないことと、10,000件水準で走査時間を中央値比17.89%へ下げることを確認しました。indexとhardlinkのmirror複製も採否基準を満たしました。

実APIでは、匿名利用の初回bootstrapが429で中断せず完了し、差分同期・fresh cache reuse・VEX/state生成・KEV/EPSS取得が動きました。product CVE scanのオーバーホール案は、このhostとSBOMの範囲では採用できます。ただしGitHub Actions上のcache save/restore、NVD API keyを使う初回時間、長期運用のcache evictionは未確認です。

## 未確認の点

GitHub Actions runner上のcache保存・復元、NVD API key設定後の実時間、長期運用でのcache evictionは未確認です。最終scriptだけでの全件bootstrapと差分API再実行は、NVDへの負荷を避けるため行っていません。実機や製品rootfsの動作は対象外です。

## ログ

大きなNVD JSONとVEXはcommitしません。再現コマンド、manifestの値、ファイル数、SHA-256を上記に記録しました。作業VMの一時pathは根拠に使いません。
