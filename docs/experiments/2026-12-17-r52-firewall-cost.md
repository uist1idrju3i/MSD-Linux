# R52: firewall検査の処理時間

これはfixture試作時の記録で、製品化の結果は
[C版の受入れ記録](2026-12-17-r52-product-firewall.md)へ分ける。
以下のoverlay pathとhashは当時のsourceを示す。生データは変更しない。
現在のAWKとshell参照は`tests/msd-firewall/`に保存する。

## 計画

基準はtask 75のdfcc31f。同じbranchで製品を変えず、fixtureの写しだけを測る。
monitorの稼働中期限2秒、失敗時の停止、毎回のruleset取得を維持する。
逐次1 guestと6並行1組で、各guestのwarm状態で原本・段階診断版・候補を各5回測る。
最初に各1回のwarm-upを行い、標本とは分ける。順序は各roundで反転する。
同じguest内の原本と段階診断版をA/Aの対照とし、診断による遅延も確認する。

候補の全標本が2秒未満、最大値が1.5秒以下なら、今回の6並行に限って
0.5秒以上の余裕ありと判定する。最大2秒以上なら不採用、
1.5～2秒は余裕不足とする。標本最大を実機や将来の上限とは扱わない。
flush、input policy変更、monitor killでnetworkが停止することを別に確認する。
現行AWKとの正常・空・不正入力の差分検査も行う。

## 先に確認した検知範囲

`board/cardputerzero/rootfs-overlay/usr/libexec/msd/msd-firewall:9-15`は
shell subshell、mktemp、timeout、nft、awk、cleanupのrmを使う。
取得はJSONでなく`nft -s list ruleset`のtextである。
同じdirectoryの`firewall-policy.awk`が判定するのは
tableが1個、指定のchainが3個、hook・priority・policyが所定の組合せという条件である。
rule本文の完全比較やhash比較ではない。

したがってrule本文だけの追加・削除を現行も拒否する、とは主張できない。
今回の「同等」は現在の構造検査と同じ検知範囲を指す。
rule本文を含む完全性の強化は、この軽量化と別の設計判断になる。

## 条件と再現方法

R51のwarmな`output/r51-build-03`を再configureせず使い、
seedは`output/wpa-2.12.2-hwsim/disk.img`の新しい写しとする。
同じrootfsを各diskのslotへ配置する。製品全体の再buildではない。
比較対象は次の3つである。

- original: 製品のshell原本。新しい内部診断はない。
- staged: 原本へshell builtinのread・printfだけで時刻を追加した写し。
  mktemp、timeout 10、nft、AWK、rmを全て残し、戻り値も保つ。
- candidate: 既存のlibnftables 1.1.7を使うCの写し。
  checkごとに新しいcontextで`list ruleset`を実行し、出力を同じ条件で検査する。
  contextや取得結果の再利用、世代番号だけの許可、判定の省略はない。

候補は`NFT_CTX_OUTPUT_STATELESS`を指定する。
nftables 1.1.7の`src/main.c`でも`-s`はこのflagを設定する。
出力とerrorをmemory bufferへ取り、取得失敗・allocation失敗・不適合を全て拒否する。
既存のready/blockedのgateも維持する。loadは原本へ委譲する。
hookはfixtureのRAMへcopyし、候補だけをbind mountする。
製品のsource・設定・期限・進捗表示は変えない。

| 項目 | 実際に使った値 |
|---|---|
| host | Linux 7.0.0-48-generic、x86_64 |
| QEMU | 11.1.3 |
| 開発image | `sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743` |
| compiler | Bootlin 2026.08-1、aarch64 GCC 15.3.0、`-O2` |
| QEMU binary SHA-256 | `d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36` |
| kernel SHA-256 | `be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19` |
| rootfs SHA-256 | `74f657b0e6d297460bb905c92bd7a6cd7265849cf92a8c8ae4e6e251450aad31` |
| libnftables SHA-256 | `c5d44b6bd246b22112677af413e64376a2cce958c0a94e3eca2fb51e2f5c7732` |

hostからstagingを見るとcontainer内のsymlinkが解決しないため、
library・header・cross compilerは`docker/msd-dev`内で照合した。
新しい依存をinstallしたり、既存libraryをbuildし直したりはしていない。
QEMU・nft CLI・BusyBoxのhashは証拠の`r52-tools.log`と`r52-libraries.log`にも保存した。

```sh
python3 tests/msd-network/dual_nts_qemu.py \
  --build output/r51-build-03 --fixture output/wpa-2.12.2-hwsim \
  --seed output/wpa-2.12.2-hwsim/disk.img \
  --ntpd output/nts-work/host-tools/sbin/ntpd --auth wpa2 \
  --subnet 172.30.179.0/24 --out output/r52-sequential-01 \
  --holdover-config baseline --holdover-startup-only \
  --holdover-monitor-diagnostics --holdover-firewall-benchmark
```

6並行は同じcommandで、subnetを180～185、出力先を
`output/r52-parallel-01`～`06`へ分け、6 processを同時に起動する。
network、socket、diskは分離し、以前の出力先があれば停止する。
NTSのprivate fixtureも以前と同じ条件で起動するが、今回は同期試験ではない。
hostのQEMU数とCPU tickは5秒間隔で保存した。
6 QEMUが揃う130標本は646.3秒にわたり、各processのCPU tick増加もある。
serial.logは終了時に保存されるため、host採取のlast_check欄は空である。
host時刻と各commandの厳密な対応付けにはこの欄を使わない。

## 時間の分布

各guestのround 0をwarm-upとして保存し、round 1～5だけを集計する。
各roundでoriginal→staged→candidateの順と逆順を交互に使う。
親のfork前からwait回収までをCLOCK_MONOTONICで測る。
段階時刻はCがmicrosecond、shellがproc/uptime由来の10ms刻みである。
これはguestのwall timeで、host CPU timeや実機の時間ではない。

全体の単位はms。P95は標本内のinclusive線形補間であり、母集団の上限ではない。
並行30標本は6 guest各5回で、30回の独立したbootではない。

| 条件 | 実装 | n | 最小 | 中央値 | P95 | 最大 |
|---|---|---:|---:|---:|---:|---:|
| 逐次 | original | 5 | 676.235 | 800.734 | 817.735 | 820.555 |
| 逐次 | staged | 5 | 801.597 | 871.427 | 918.889 | 928.100 |
| 逐次 | candidate | 5 | 161.027 | 241.808 | 278.593 | 287.276 |
| 6並行 | original | 30 | 3384.945 | 3817.256 | 4242.568 | 4333.196 |
| 6並行 | staged | 30 | 3451.885 | 4096.224 | 4342.570 | 4401.565 |
| 6並行 | candidate | 30 | 844.162 | 1083.458 | 1260.390 | 1327.634 |

診断版の中央値は原本より逐次70.693ms、並行278.968ms大きい。
このため段階内訳を診断なしの原本そのものの時間とはしない。
主比較はoriginalとcandidateの親側の時間である。
candidate側には数値だけの診断があり、その負担も測定へ含まれる。
warm-upの候補は逐次233.482ms、並行817.100～1319.233msで、
除外したwarm-upにも2秒超過はない。

benchmark自体は子を15秒で回収する。原本がどこまで遅れるか測るため、
この直接測定へmonitorの2秒制限はかけていない。
実際の接続・改変検知は後述する変更なしのmonitorを通して別に確認した。

## 段階の内訳と支配的な経路

単位はms、括弧内は最大。中央値同士は加算しても全体中央値には一致しない。

| 実装 | 段階 | 逐次中央値（最大） | 6並行中央値（最大） |
|---|---|---:|---:|
| staged | gate・subshell | 40（50） | 180（290） |
| staged | mktemp・trap準備 | 140（170） | 660（820） |
| staged | timeout+nft CLI | 280（350） | 1505（1630） |
| staged | AWK起動・判定 | 190（210） | 625（840） |
| staged | trap・rm | 80（180） | 475（600） |
| staged | entry前・終了後・親待機の差分 | 151.427（168.100） | 638.797（807.238） |
| candidate | context・buffer準備 | 16.879（22.306） | 66.573（128.520） |
| candidate | libnftables取得・整形 | 83.402（123.713） | 363.265（528.450） |
| candidate | Cの判定 | 1.334（1.749） | 3.405（45.306） |
| candidate | context解放 | 3.012（21.004） | 9.042（138.956） |
| candidate | entry前・終了後・親待機の差分 | 116.782（138.246） | 611.108（794.413） |

最大の外部段階はtimeout+nft CLIである。
ただし同じ出力を得るlibrary取得は並行中央値363msであり、
mktemp・AWK・rmだけでも診断版で計1760msを占める。
full rulesetの取得そのものだけでは原本の約3.8秒を説明できない。
複数の外部programの起動・CLI初期化・AWK実行を除くことで全体が約1.1秒になった。
純粋なfork syscall、ELF loader、CLI処理、scheduler待ちの個別寄与は未分離である。
「全てforkが原因」とはしない。

| 候補 | 検知を維持する条件 | 結果・採否 |
|---|---|---|
| C + 既存libnftables + C判定 | 毎回全取得、errorを拒否、現行の構造条件と同じ判定 | 今回の測定対象。最大1327.634ms |
| C supervisor + nft + 既存AWK | 両子の終了状態を確認する。単純pipelineでnft失敗を隠さない | 未測定。判定sourceを共用しやすいが外部起動が残る |
| libnftables + 既存AWK | 毎回取得してAWKへ渡し、双方の失敗を拒否する | 未測定。C判定の重複は避けられるがAWKの負担が残る |
| netlink世代番号だけの高速許可 | 古い状態を信用するcacheになる | 今回の要件を満たさないため不採用 |

## 検知の同等性とfail-closed

sourceではAWKのtable数・chain数・policy数とseenをCへ移した。
counterは4で飽和させ、overflowで所定の数へ戻って許可しない。
hostでは正常、空、CRLF、table/chainの追加・重複・変更、
policyとpriorityの変更、固定seedの変形を含む216入力でAWKと照合し、差はなかった。
これは任意のbyte列への形式的証明ではない。
rule本文だけの変更と削除を許可する現行の限界も検査に含めた。

QEMUの7 guestではCLIの`-s list ruleset`と候補の取得結果をRAM fileへ保存し、
cmpの完全一致を確認した。その後に候補をbindして実際の接続と故障試験を行った。

| 対照 | 各guestでの確認 | 結果 |
|---|---|---|
| 正の接続 | 原本起動後に候補をbind、故障からの再起動後も接続 | 7 guestで計21回成功 |
| input policy変更 | nftでinputをacceptへ変更。原本・候補の直接検査が共に失敗 | 7/7でnetwork子が停止 |
| flush | rulesetを消す。原本・候補の直接検査が共に失敗 | 7/7でnetwork子が停止 |
| monitor kill | 実際のmonitorをSIGKILL | 7/7でnetwork子が停止 |

故障前にはsupplicant・dhcpcdが生存し、候補のcheckが成功することも確認した。
故障後は8秒待って両processが存在しないことをassertし、addressも採取した。
8秒は観測時点であり、停止時間の上限や2秒以内の完全停止を測った値ではない。
今回は到達成功を先に証明できない外部endpointへのprobeを停止の根拠に使っていない。

例えば`output/r52-parallel-01/qemu/guest.log:84-102`がA/Bとdump一致、
`:356,415`がpolicy変更前後、`:604,663`がflush前後、`:862,913`がkill前後である。
同`:2283-2287`ではpolicy変更後の検査子の終了1とnetwork子の回収を確認できる。
monitorの検査子に対する期限切れSIGKILLは全7 guestで0件だった。

S45・monitorの製品sourceと2秒期限を変えず、候補を通る実接続も成功した。
したがって今回の6並行では、事前基準の最大1.5秒以下を満たした。
測定最大から2秒までの余裕は672.366msである。
実機や異なる過負荷で必ず間に合う保証ではない。

## 保存・検査・次の判断

```text
R52_DATA runs=7 failures=0 rows=1386
R52_VERIFY=PASS runs=7 checks=126 measured_checks=105 closed_faults=21 connects=21 dump_equal=7 write_delta=0 prototype_sources=matched
Ran 4 tests in 1.085s
OK
Ran 14 tests in 0.292s
OK
Ran 4 tests in 1.014s
OK
Ran 28 tests in 0.119s
OK
```

host試験は順に`r52_test.py`、`r48_nts_test.py`、`t75_test.py`、`dual_test.py`。
全て`docker/msd-dev python3 tests/msd-network/<file>`で実行した。
QEMUは逐次287秒、並行は664・661・667・676・664・659秒で全て終了0だった。
guest起動に失敗した試行や捨てた性能標本はない。round 0はCSVに残した。

[CSV](2026-12-17-r52-firewall-cost.csv)にraw時刻・全終了状態・source行番号を、
[JSON](2026-12-17-r52-firewall-cost.json)にrunごとの入力hashとlog hashを保存した。
行番号はraw LFで数え、TTYの単独CRを行として数えない。
集計は`tests/msd-network/r52_report.py --sequential output/r52-sequential-01
--parallel output/r52-parallel-01 output/r52-parallel-02 output/r52-parallel-03
output/r52-parallel-04 output/r52-parallel-05 output/r52-parallel-06
--out <未使用の出力prefix>`で再現できる。

証拠は`output/r52-firewall-cost-evidence-01.tar.gz`の92 file、
SHA-256は`51ece3a924d7c58a96ccbf35a14a8b36283fe4d83a9737b675585ad7f6033c87`。
private keyとdiskはarchiveへ入れていない。
setup後から故障試験終了までの書込み増分は全7 guestで0 sectorsだった。
benchmark前のcounterはないため、その区間の実測0とは主張しない。
追加の時刻log・snapshot・bind mount先は全てRAMである。

次はこの候補を製品へ採用するかの判断である。2秒を延長する必要は今回の結果にはない。
prototypeのC checkには単独呼出し用の内部10秒watchdogをまだ実装していない。
今回の直接測定は親の15秒、実際のmonitor検査は既存の2秒で制限した。
製品化では直接callerの失敗・timeout契約も保ち、判定の共通化や差分検査を整える。
rule本文までの完全性検査は別の要件として判断する。
このbranchでは製品化しない。実機、SD/FTL、電断、LCDの視覚確認は未実施である。
