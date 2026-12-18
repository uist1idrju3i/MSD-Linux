# NVD API同期と製品別filter

[CIの概要](../../CI.md#nvd-api-snapshotと製品別filter)からの詳細です。対象はCIで使う取得・cache・filterであり、製品上で動く機能ではありません。

`security.yml`は[NVD API 2.0](https://nvd.nist.gov/developers/vulnerabilities)を取得元に使います。fkie mirror、年別JSON feed、OSV、cvelistへの自動切替はありません。取得器は標準ライブラリだけで動く`.github/scripts/fetch-nvd.py`です。`NVD_API_KEY` secretがあればAPI keyとして使い、なければ匿名利用です。key自体はログ・manifest・artifactへ書きません。API keyはNVDの[API key案内](https://nvd.nist.gov/developers/request-an-api-key)で発行し、GitHub repository secretへ登録します。PRではcheckoutしたコードが動くためkeyを渡しません。匿名では初回bootstrapに時間がかかるため、keyの登録を推奨しますが、keyがない実行も監視不能ではなく匿名rate limitで動きます。

- cacheがなければAPIを全件paginateします。page sizeはAPIの既定値へ依存せず`resultsPerPage=2000`を明示します。進行中の変更を取りこぼさないよう、完了後に同期開始時点の少し前から重複を許して差分を取り直します。
- 通常は前回の同期範囲終端から重複付きで`lastModStartDate`/`lastModEndDate`を指定し、120日を超える窓は分割します。API応答のenvelope、pagination、CVE ID、同一page内の重複、日時形式を検査します。429・5xx・通信失敗は bounded retry し、失敗を0件成功に変換しません。CLIの既定では前回API取得開始から2時間未満の互換cacheを再利用し、PRが集中したときのAPI負荷を抑えます。強制的に差分同期するときは`--reuse-fresh-seconds 0`を使います。
- 保存するentryは、SBOMが持つCPE productと、入力SBOMに既にあるBuildroot ignored CVEに対応する範囲です。初回のAPI応答は全件読みますが、無関係なCVE JSONはcacheへ残しません。PRでbaseだけにあるproductが必要なときはbase/headの和集合でcoverageを確かめ、不足していればbootstrapし直します。
- 同期は別directoryで完了させ、最後に`current` symlinkをatomicに置き換えます。前回treeからの複写にはhardlinkを使います。途中取得・応答不正・index不一致で公開先は変わりません。停電後の永続化を保証する方式ではありません。

格納先は`dl/buildroot-nvd/current/git/CVE-YYYY/CVE-YYYY-NNxx/CVE-….json`です。`current/manifest.json`にsource URL、snapshot ID、同期時刻、同期範囲、件数、request/retry数、coverageを記録します。`entry-index.json`はentryごとのSHA-256、lastModified、product indexを持ちます。snapshot IDはCVE ID、内容hash、index内のlastModified・product metadataから求め、manifestや時刻は含めません。

scan直前に、SBOMのCPE productと入力vulnerability IDに対応するentryだけを`output/images/nvd-filtered`へhardlinkします。このとき選択した全entryの存在、path、SHA-256をindexと照合します。Buildroot `cve-check`自体もCVEの`affected_products`とSBOM productの交集だけを見るため、filter済みtreeと全件treeで同じ入力に対する判定は変わりません。無関係なentryが壊れていても製品scanの入力ではない一方、関係するentryの破損は監視不能にします。

Actions cacheは`nvd-api-v2-<coverage hash>-<UTC日付>`で1日1回まで保存します。restoreは同じcoverageのprefixを先に探し、互換性のある広いcoverageを含む従来cacheも候補にします。saveはdefault branchのPR以外の実行だけで、CVE判定の前に行います。PRではsaveせず、base SBOMを生成してからcache keyとAPI同期のcoverageをbase/headの和集合にし、base側は同じ`current`をfilterするだけです。これによりAPI同期の間に新しいCVEが入ってもbase/headのsnapshotが分かれません。state schema 3にsnapshot IDを記録し、異なるsnapshotでの比較を拒否します。

24時間の閾値は、最後の完全な検証済み同期とAPI同期範囲終端の両方に適用します。時刻不正・鮮度不足・取得失敗は「監視不能」で非ゼロ終了し、0件成功に変換しません。APIはfeed生成物ではないため、年別feedの`modified` metaに相当する第三者生成時刻はありません。NVD APIそのものが新規CVEを取り込むまでの遅れは、この閾値では検出できません。`tracking-issue.py`による前回成功本文の保持と失敗コメントは変えません。

stateはNVD `vulnStatus`、CPE/versionを持つ構成要素の割合、[CISA KEV](https://www.cisa.gov/known-exploited-vulnerabilities-catalog)、[FIRST EPSS](https://www.first.org/epss/)も表示します。KEV/EPSSは優先確認のための補助情報で、PR gateの成否には使いません。EPSS APIの既定は100件までしか返さないため`limit=2000`を明示し、応答`total`と返却行数の一致を検査します。KEV/EPSSの取得失敗は`intel_status`へ記録し、NVD同期やCVE照合の失敗とは区別します。報告にはNVD API利用条件の文言`This product uses data from the NVD API but is not endorsed or certified by the NVD.`を残します。

`product-cve-state` artifactには通常のstate/SBOM/VEX/show-infoに加えてmanifest、filter manifest、KEV/EPSSの取得状態を30日保存します。cacheは削除・追い出しを受けます。同じsnapshotでの完全な再実行には、そのdirectory全体の保存が必要です。manifestだけから過去のAPI応答を復元することはできません。

mainのcacheがまだない場合や、PRで必要な範囲がcacheにない場合、PRはAPI keyなしで全件を取得します。90分のjob枠に収まらなければ失敗します。API keyの受け渡しとNVD cacheの保存は、mainでのpush・定期・手動実行に限ります。APIの転送先へkeyを送らないよう、redirectは追いません。

再現用の例です。初回はAPI全件応答を転送するため時間がかかります。coverage対象外のfileは保存しないため、保存量は製品構成で変わります。保存済みsnapshotで分析だけを再現するときは、取得器を再実行せず`--no-nvd-update`を付けてください。

```sh
python3 .github/scripts/fetch-nvd.py --nvd-path output/nvd/current \
  --sbom output/images/sbom.cdx.json --filter-output output/images/nvd-filtered
docker/msd-dev python3 .github/scripts/cve-monitor.py cve-check \
  --nvd-path /work/output/images/nvd-filtered --no-nvd-update --include-resolved \
  --in-file /work/output/images/sbom.cdx.json --out-file /work/output/images/vex.cdx.json
python3 .github/scripts/vulnerability-intel.py \
  --vex output/images/vex.cdx.json --output output/images/vulnerability-intel.json
python3 .github/scripts/cve-monitor.py state \
  --sbom output/images/sbom.cdx.json --vex output/images/vex.cdx.json \
  --exceptions .github/cve-exceptions.tsv --feed-manifest output/nvd/current/manifest.json \
  --intel output/images/vulnerability-intel.json --nvd-path output/images/nvd-filtered \
  --now "$(date -u +%s)" --output output/images/state.json
```

## 関連

- [NVD取得元と公式feed方式の採否](nvd-source-options.md)
- [公式feedのlocal bootstrapとconsumer確認](../../experiments/2026-11-17-nvd-official-feed.md)
- [NVD API同期と製品別filterの検証](../../experiments/2026-12-18-nvd-api-filter.md)

[CIの文書へ戻る](../../CI.md)
