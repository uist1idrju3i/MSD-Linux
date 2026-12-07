# 開発imageの12月の保守更新

- 状態: Debian更新を採用。QEMUは利用者の承認により11.1.3を維持
- 日付: 2026-12-07
- 基準commit: `41ef973d4cacb3c45c40ab85d38e8755e6d7ace1`

## 目的と採否条件

開発用imageのDebian snapshot・base digestとQEMUだけを更新する。製品はbuildしない。
配布元のdigest一致、固定鍵の署名とSHA-256一致、4 patchの適用、image buildとhost回帰の失敗0を条件とする。
既存製品imageが使えれば旧新QEMUでboot smokeを各1回行い、起動可否だけを判定する。性能改善は結論にしない。
icount比較は同じ既存imageで11.0.2と新版を公式`compare-icount.sh`の既定の各1回で測り、ready実時間が1.5倍以内なら採用する。
当初は5回の中央値としたが、通常bootだけでfreshに約9分かかったため、icountの実行前に公式gateの既定回数へ減らした。性能改善の結論には使わない。
出力先は新設し、失敗した試行も上書きしない。

## 条件と確認範囲

hostはx86_64のLinux。旧imageは`msd-dev:before-20261207`へ保存した。
新imageは`docker/msd-dev build`で作る。既存layerを使うwarm buildで、cold buildやbit単位の再現性は測らない。
APT inventoryは前後の実imageから採取し、変更した各sourceの全中間Debian changelogとcopyrightを照合する。
QEMUは11.1.3から11.1.4の全153 commitを対象とし、新しいoptionや既定値は採否を記録する。
arm64の実行、製品build・legal-info・SBOM/VEX再生成、実機は対象外。CIは待たない。

## 入力・再現手順

変更履歴と採否は[依存監査](../research/dependencies/dev-image-20261207.md)に分けた。
新QEMU tarballのSHA-256は`2ec793f6eb71425797906837e05f7539df2ba580810d5bcfcbb06f2dc9b07458`。
固定鍵`CEACC9E15534EBABB82D3FA03353C9CEF108B584`のVALIDSIGと一致した。
4 patchを適用し、build時にversion・raspi3ap/raspi3b・plugin・qemu-imgを検査した。

```sh
docker/msd-dev build
docker/msd-dev python3 .github/scripts/run-host-tests.py \
  --output-dir output-dependency-update/host-after --jobs 2 --timeout 300
docker/msd-dev env OUTPUT_DIR=/work/output-rauc-streaming-qemu-1796010422/build \
  QEMU_LOG_DIR=/work/output-dependency-update/boot-after \
  board/cardputerzero/qemu/test-boot.sh
```

bootの入力は既存の`output-rauc-streaming-qemu-1796010422/build/images/`のImage・DTB・SDである。製品をbuildし直していない。test-bootはSDを複製し、初回設定とready再起動を検査する。通常bootは既定のmodule検査を含む。icount gateでは公式scriptがmodule検査を外すため、この二つの秒数を同じ条件として混ぜない。

APTの再生成は次のように行う。`BEFORE`・`AFTER`は保存した旧新imageを指定する。出力先は存在しないdirectoryを使う。

```sh
python3 board/cardputerzero/tools/bench/dev-image-inventory.py collect "$BEFORE" output-before
python3 board/cardputerzero/tools/bench/dev-image-inventory.py collect "$AFTER" output-after
python3 docs/experiments/2026-12-07-dev-image-update.py \
  output-before output-after output-metadata \
  --snapshot 20261207T121001Z --keyring-image "$AFTER"
python3 board/cardputerzero/tools/bench/dev-image-inventory.py compare \
  output-before output-after output-compare --changelog-dir output-metadata
```

最終stageの新棚卸しを[CSV](../research/dependencies/development-apt-20261207.csv)・[JSON](../research/dependencies/development-apt-20261207.json)へ機械的に複写した。全245 row・fieldが一致し、package名の重複がない。metadata採取scriptはInRelease・Packages.xz・debを順に署名とhashで認証する。最新性やarm64全件の監査はこのscriptの機能ではない。

## build・host回帰

最初の候補imageのbuildは終了コード0。QEMU 11.1.4のbuild、署名とSHA-256、4 patch、runtime smokeを含む。
この候補imageは245 package、1,344,144,946 bytes。QEMU builderとGo baseは別に棚卸しした。
[最終stageの版・copyright差分](2026-12-07-dev-image-update-packages.csv)は6 package・3 source。全てcopyright hashが一致した。

旧host suiteは231 packageの保存済みimageで17成功・2失敗だった。`msd-dev`は更新途中のDockerfileと旧版を期待する試験の不一致、`msd-data-unlock`は必須header不足である。後者については別に保存されたheader入り旧imageの245 packageをAPT比較の基準にした。host suiteの基準とAPTの基準を同じimageとして扱わない。

新host suiteの初回は19 suite中17成功・2失敗。early-ioの正常系1件がreadyにならず、fs-compare-v2のsignal 2 subcaseがphase JSONの欠損で失敗した。この時点ではQEMU 11.0.2の比較用buildも並行していた。
失敗した同じcaseをbuildの終了後に新imageで実行すると、early-ioの1件とsignalの3 subcaseは全て成功した。元の失敗は消さず保存した。

early-ioのfixtureは2秒の期限、signal fixtureは起動から0.3秒で割込みを送る。負荷でこの条件に触れた可能性はあるが、元の失敗時に各phaseの時刻を採っていないため、原因を確定しない。依存更新に合わせて期限を緩める変更や、既存試験の削除はしていない。

新imageのreal libcryptsetup試験は成功した。msd-devの棚卸し試験・launcher試験も成功した。check-pinsのconsistencyとそのhost試験、shellcheck、actionlint、Dockerfile check、offline zizmor、release検査と検査器のhost試験は終了コード0。

## 通常QEMU boot

各image 1回。初回とready再起動の両方がloginとboot markerに到達し、QMP quit・returncode 0・reaped trueを確認した。

| QEMU | fresh ready実時間 | ready再起動実時間 |
|---|---:|---:|
| 11.1.3 | 493秒 | 54秒 |
| 11.1.4 | 533秒 | 39秒 |

新旧ともwarmな既存製品imageを入力とするが、host負荷はそろえていない。各1回なので速度差の結論にはしない。LCD・キーボード・I2C・firmware tryboot・実機電断を検証した意味ではない。

## icount gateの失敗と採否

通常bootの成功後、比較用QEMU 11.0.2を同じ新Debian base・4 patch・build引数で構築した。tarball SHA-256は`3745f6ea88e2e87fe0dc838b2b1d4e0a770bf48e01a1d5a186842a1fff76ccf5`。固定鍵の署名も検証した。

```sh
docker/msd-dev env OUTPUT_DIR=/work/output-rauc-streaming-qemu-1796010422/build \
  QEMU_LOG_DIR=/work/output-dependency-update/icount COMPARE_ICOUNT_RUNS=1 \
  board/cardputerzero/tools/compare-icount.sh \
  /work/output-dependency-update/qemu-1102/bin/qemu-system-aarch64 \
  /opt/qemu/bin/qemu-system-aarch64
```

```text
A ready: 47s (/work/output-dependency-update/qemu-1102/bin/qemu-system-aarch64)
```

この後、11.1.4はfresh起動の既定600秒でtimeoutし、比較commandは終了コード124になった。process記録は`error: TimeoutError`で、SIGTERM後に回収した。11.1.4のready再起動には進んでおらず、B/A比は得られていない。

比較に使った11.1.4のSHA-256は`fd7b3db466ba4c156cb8d2c7cc9f34bc08d12beb51a57b19d03a4900013d81cf`。ログで`raspi3ap`・512 MiB・`icount=shift=0,sleep=off`を確認した。同じ新image・同じ製品入力でicountを指定しない通常起動は成功し、11.0.2ではicountのfreshとready再起動が成功した。失敗は採用gateで実際に発生したが、過去のWFE回帰と同じ原因かは調べていない。

QEMU更新の採否条件を満たさないため、一度はPR-2のcommit・pushとPR-3を保留した。その後、利用者はQEMUを11.1.3に据え置き、残りのimage更新を先行することを承認した。timeout延長やgateの緩和は行わない。次のQEMU releaseで再確認し、原因のbisectは後日行う。pins-checkは11.1.4の更新通知と既知の保留理由の両方を示す。

公式scriptは同じlog directoryをA・Bで使う。Aのready再起動ログとBのfresh失敗ログは残ったが、AのfreshログはBに置き換わった。Aのfresh秒数は採っておらず、推定で補わない。

## 失敗した準備と制限

- 旧Dockerfileの再buildはAPT依存解決で失敗した。baseにあるlibssl3t64 3.5.10に対し、旧snapshotのlibssl-devが3.5.9を要求した。新snapshotでは3.5.10でそろい、buildできた。保存済み旧imageの試験と、旧Dockerfileの再build失敗を区別する。
- 旧image内にgpgがなく、hostのgpgと隔離した公開鍵ringでtarball署名を検証した。新build内でも同じ固定鍵で検証した。
- 最終slim imageのchangelog削除により、初回の直接抽出は失敗した。認証したdebから抽出する経路を追加した。
- debをdpkg-debの標準入力へ渡す準備試行はtruncatedエラーで失敗した。同じhashの保存fileを引数にして解消した。失敗した出力先は再利用していない。
- APT・QEMUのlicense照合は実施したが、更新後のTrivy脆弱性比較、arm64 build、製品のfull build・legal-info・SBOM/VEX、実機受入れは未実施。

## 承認後の最終構成と再検証

新snapshot・Debian/Go digestを維持し、QEMUのversionとtarball SHA-256を11.1.3へ戻した。4 patch・build引数・署名鍵は変えていない。build cacheは利用可能なものを使い、QEMU stageは新base上で再compileされた。`docker/msd-dev build`は終了コード0。

最終imageは`sha256:b6518c02d3f8f84f45ecbca805b649632ba5687a50a86a6d6b8fb2b6e1c54483`、245 package、1,344,141,236 bytes。棚卸しを再採取し、11.1.4候補とAPTの全rowが同じであることを照合した。QEMUはAPT外で構築するため、package版が同じでもimageの同一性を意味しない。

既存の同じ製品imageで通常bootを1回再実行した。freshは417秒、ready再起動は49秒。両方でlogin・boot marker、QMP quit・returncode 0・reaped trueを確認した。新しい性能改善の結論には使わない。

続いて、並行buildやbootなしでearly-ioとfs-compare-v2のsuite全体を各1回実行した。early-ioは24件・19.464秒、fs-compare-v2は206件・55.592秒で全て成功した。ただし初回失敗の原因を直したわけではなく、flakyは未解消である。個別caseの成功で初回suiteの失敗を上書きしていない。

```text
Ran 24 tests in 19.464s
OK
Ran 206 tests in 55.592s
OK
```

msd-devのcollector・launcher試験、shellcheck、Dockerfile checkも最終構成で成功した。pins-checkの試験では11.1.4の通常の「更新あり」と既知の保留を両方検査し、次releaseと取得不能を保留扱いにしないことを確認した。追加試験の準備では空listingまで終了0と期待したため2回失敗したが、既存の終了2の契約に合わせて修正し、最後は成功した。監視の失敗を成功扱いに緩めていない。

[Debian中間履歴の全15 entryの索引](2026-12-07-dev-image-update-debian.csv)、[取得原文・署名結果・header差分](2026-12-07-dev-image-update-evidence.tar.gz)、[全試行の生値](2026-12-07-dev-image-update.csv)、[入力・出力hash](2026-12-07-dev-image-update-metadata.json)を残す。原文archiveはGo・QEMU builder・最終stageを分け、license照合の母集団を混ぜない。大きなbuild logは掲載したcommandで再生成し、保存logのSHA-256をmetadataに記録する。
