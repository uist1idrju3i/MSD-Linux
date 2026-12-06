# fs-compare: smokeの並列実行と再利用

更新日: 2026-12-06。対象はbenchmarkのhost側だけです。製品initと更新経路は変えません。
読者はfs-compareの計画を承認する人と、保存した証拠を照合する人です。
[実行の案内](../../board/cardputerzero/tools/bench/fs-compare-v2/README.md)から参照できます。
時間と再判定は[PR4Aの仕様](fs-compare-timing-judgement.md)、
原本の照合と公開は[証拠の仕様](fs-compare-evidence.md)に従います。

## 実行する前の承認

並列化するのはsmokeだけです。通常のmatrix、48件の本比較、build、seed生成は、
この道具を追加しただけでは実行しません。従来の直列gateも残します。
新しいgateは`--smoke-only`を必須とし、matrixへ自動で進みません。

smoke計画は、構成ID、`paths.tsv`のpath ID、反復番号の3列をTABで区切ります。
同じ3列の重複と空の計画は拒否します。`T1-sample-selected`は
`T1-sample`とは別のpathです。pathからtest、phase、pointを解決します。

`preflight.py smoke-plan`は資源と入力を調べ、実行せずに
`fs-compare-smoke-plan/1`を新しいfileへ保存します。
承認者はその内容と表示されたSHA-256を確認します。
`gate --jobs N --approved-plan`は承認hash、計画、資源、入力を再照合します。
不足や不一致を検出したら、新たなworkerは起動せず、起動済みのworkerを回収して停止します。
承認hashは署名の代わりではありません。
承認fileとhashの受渡しは信頼できる経路で行います。

```sh
V=board/cardputerzero/tools/bench/fs-compare-v2
python3 "$V/preflight.py" smoke-plan --plan smoke.tsv \
  --resources resources.json --jobs 4 --out approved.json

# 承認後だけ実行する。HASHはsmoke-planが表示した値。
python3 "$V/preflight.py" gate smoke.tsv smoke-result \
  --smoke-only --jobs 4 --approved-plan approved.json --confirm-plan-sha256 HASH
```

これらは将来の実行手順です。実QEMU、build、seed生成、実試行、本比較の実測結果を
この仕様書は示していません。

## 資源fileとworker

`resources.json`のschemaは`fs-compare-worker-resources/1`です。
資源のpathは、symlinkや`..`を含まない永続的な絶対pathを指定します。

| field | 条件 |
|---|---|
| `image` | `sha256:`または`名前@sha256:`で固定した開発image |
| `host_cpus` | 親のためにworkerへ割り当てず残すCPU番号の配列 |
| `host_memory_bytes` | hostのために残すRAMのbyte数 |
| `workers` | `--jobs`と同数のworker定義 |
| `workers[].cpus` | 空でなく、host分・他worker分と重複しないCPU番号 |
| `workers[].memory_bytes` | 2 GiB以上のRAM上限。host予約との合計が利用可能RAM以下 |
| `workers[].disk_bytes` | worker出力とarchiveのそれぞれに予約するbyte数 |
| `workers[].directory` | まだ存在しない、worker専用の永続directory |
| `archive` | 共有の非image証拠の保存先 |
| `ledger` | 同じhost上の全実行が共有する容量台帳file |
| `rootfs_cache` | 作成済みの派生rootfs cache |
| `expected` | 任意。`構成/path/反復`をkeyとする期待結果。省略時は`pass` |

期待結果は`pass`、`unsupported`、`skipped`です。
`skipped`には同じ構成の先行する、既知の非対応を示す証拠が必要です。
両側が同じ予期しない失敗になっても、照合を合格にしません。

Dockerとcgroup v2を使います。imageは自動取得せず、`--pull never`で停止させます。
承認する環境は同じimage内で調べます。rootless Dockerを推奨します。
rootfulではhostのUID/GIDを渡し、rootlessではnamespace内のrootを使います。
daemonの識別子、cgroup版、rootlessの有無も承認対象に含めます。
seedを使う計画では全profileのdirectoryをread-onlyで渡し、
環境検査もworkerと同じUIDで行います。seedとtoolの照合は固定image内で行います。

workerは独立したcontainer/processです。`--cpuset-cpus`、`--memory`、
同値の`--memory-swap`、PID数上限を指定し、worker自身も実際のaffinityと
`memory.max`を確認します。networkは無効、rootfsはread-only、capabilityはすべて落とし、
`no-new-privileges`を付けます。Docker socketは渡しません。
実行環境を辞書で作り、process起動時に渡します。親の`os.environ`は書き換えません。

build、harness、seed、cacheはread-only mountです。
workerごとにscratch、出力、QMP/serial socket、DTB、clone、credentialの置き場を分けます。
短いsocket pathを使うため、`TMPDIR`はcontainer専用tmpfsの`/tmp`です。
tmpfsの上限はworker RAMの4分の1とし、RAMの制限内で使います。
seedの原本は共有しても、書込み先は共有しません。共有archiveは内容hashで公開します。
親のcoverage保存先はworkerへ書込み可能な形では渡しません。
時間の記録の`worker_id`にも、割り当てたCPUに対応するIDを渡します。

disk quotaの設定はこの版にはありません。`quota_bytes=null`、
`disk_isolation=not-strict-no-quota`を記録します。**diskは厳密な分離ではありません。**
空き容量の予約と監視はquotaの代わりにはならず、他processの書込みも防げません。

## 原子的な予約と回収

`fs-compare-reservations/1`の台帳を`flock`で排他し、atomic置換で更新します。
deviceが同じscratchとarchiveは合算します。CPUの重複、RAMの総予約、
diskの既存予約と新しい予約を検査し、同時実行間の二重割当ても拒否します。
別台帳を使う実行や、この台帳を使わないprocessの資源までは管理しません。

親は構成単位でworkerへ仕事を渡します。既知の非対応の後は、その構成の残りを
`skipped`として残します。完了順は固定しません。workerは個別の結果だけを保存し、
親だけが証拠を再検証して`smoke-coverage.json`を書きます。
全件が揃うまでは`complete=false`です。予期しない失敗には成功coverageを出しません。
この並列結果は`fs-compare-parallel-result/1`で、従来の直列coverageとは別です。

予約はcontainerの停止とPID 0を確認してから返します。
INT、TERM、HUPや子の失敗では残りも停止し、回収できなければ予約を残して失敗します。
二重予約、二重返却、回収前の返却は拒否します。
親のSIGKILLやhost電源断には自動回収を約束しません。台帳のownerに対応する
containerを運用者が確認し、停止の証拠を得てから返却します。時刻だけで予約を失効させません。

## buildと派生rootfsの再利用

`fs-compare-build.sh --reuse-only`は既存の`build-provenance.json`を照合します。
別の由来fileは`--provenance FILE`で指定できます。由来やartifact hashが違えば停止し、
make、download、再build、現HEADを由来とする登録のやり直しをしません。

派生rootfsのcache keyは、元rootfs、構成行、harness、host tool、
生成済みbinary、固定imageの情報を含むJSONから計算したSHA-256です。
artifactとmetadataをlock下で公開し、利用時に入力とartifact hashを照合します。
片方だけがある、内容が違う、破損したentryは拒否します。
workerはcache missでも自動生成しません。

cacheの作成は承認済みの準備作業として別途行います。次のcommandは
unsquashfs/mksquashfsによる派生rootfsの作成で、QEMUや製品buildは起動しません。
通常構成とphase 2の構成行を同じ規則で解決します。

```sh
python3 "$V/rootfs_cache.py" prepare --cache ROOTFS_CACHE --config E1 \
  --rootfs OUTPUT/images/rootfs.squashfs --output-dir OUTPUT --image IMAGE_DIGEST
```

このcommandも、buildや準備作業が禁止された依頼では実行しません。

## 容量の実測と報告

workerは`fs-compare-capacity-measurement/1`を保存します。
単調時計の時刻、sample間隔、logical byte、allocated byte、filesystem全体の空き容量、
samplingのerror、quotaの有無、worker資源、共有storeの前後を残します。
inodeが同じhardlinkは重複して数えません。共有storeの増減はworker別の使用量と見なしません。
空き容量はfilesystem全体の観測で、他processの書込みも含みます。

```sh
python3 "$V/storage.py" capacity-report --measurements MEASUREMENT_FILES \
  --identity IDENTITY_JSON --jobs 4 --floor-bytes CONSERVATIVE_BYTES --out capacity.json
```

identity不一致、空のsample、未完了の測定、sampling errorは拒否します。
観測したpeakは上限ではありません。報告には生の測定を含め、
指定した下限と、8 GiBのdiskなどを含む保守的な下限を割りません。
承認時も、rootfs展開量から計算した下限より小さいdisk予約は拒否します。
allocated byte、圧縮率、sparse、reflinkの節約だけを根拠に予約を減らしません。

## 1並列と4並列の照合

`compare.py --left ONE --right FOUR --expect-cases 48 --output NEW_DIRECTORY`は
保存済みの2つの結果を読取り専用で照合します。QEMUも外部commandも実行しません。
左は1並列、右は4並列として記録した結果に限ります。
出力先は両原本の外にある新しいdirectoryに限ります。
入力identity、期待case、重複・欠損、判定、path、phaseの安全条件を調べます。
archive/object hash、profile、環境markerを検証し、成功扱いのphaseを再判定します。
回収、QMP終了、意図したcut、fallback、終了値が不正なら拒否します。

counter、採番、所要時間、sequence、回復前後の個数は正規化しません。
結果は`fs-compare-parallel-comparison/1`で、両側の生の値と差分を含みます。
summary CSVとphase JSONの原文も比較し、logの原文はhashで示す原本に残します。
入力検証に失敗したときも読めた原本の値と理由を残し、終了値を非0にします。
比較の合格は全caseの安全と期待結果の一致を意味し、性能や生の値の一致を意味しません。

## host試験の範囲

`tests/fs-compare-v2/parallel_tests.py`は、設計の試験6-8、10-12に対応します。
4つの偽worker process、private file/socket、親だけのcoverage保存、
完了順の違い、台帳の競合、共有device、二重予約と返却、回収拒否を検査します。
共有objectの競合・破損・ENOSPC、cacheの再利用と破損、build由来の不一致、
偽48件の照合で欠損・重複・同一の予期しない失敗・identity不一致も扱います。
既存のsignal・credential・archive試験と合わせて実行します。

これらはhost fixtureによる検査です。実Dockerのresource制限下でのQEMU、
実seedからのclone、48件の1並列/4並列比較、速度と容量の予測精度は未確認です。
この版はその実行と記録の道具を提供します。
