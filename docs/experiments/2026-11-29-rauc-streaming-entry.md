# RAUC⑥aの構築と容量

## 目的と事前の判定

基準はmainの`d0a794babd5fa2ac1d1cd0beffc759499e80abef`。
RAUC 1.15.2、Buildrootの固定版、OpenSSL 3.5.9を変えず、
HTTPS入口と二段階同意、manifest固定、read-back、中断境界をhost試験で確認する。
製品imageは一度だけbuildし、QEMU installとfs-compareは実行しない。

容量比較は性能測定ではなく、各条件1回の静的な構築比較とする。
新しいtarget treeを共通に使い、CA storeとRAUC patchだけを変えた反実仮想の
SquashFSも同じtool・圧縮・sort・時刻・ownerで生成する。
baselineのRAUCはpatch前に同じ出力先とcompilerで再buildして保存する。
全体の入口変更を含む旧imageとの差を、CAとpatchだけの差として扱わない。
同条件A/Aの再packがbyte一致することを計測器の対照とする。

## upstreamの事前調査

read-only取得時のmasterは`c396e8fb4eb13121ff3d1eb5ad518ef2d46ea4e6`。
`src/nbd.c`はHTTP/HTTPSのredirectを許し、retryは固定1秒であった。
[PR 2038](https://github.com/rauc/rauc/pull/2038)はstallと切断回復であり、
Retry-After遵守やHTTPS限定redirectと同等の変更ではない。
[issue 2035](https://github.com/rauc/rauc/issues/2035)はredirect先への認証header伝播を扱う。
今回は公開assetに限り、認証・netrc・proxyの暗黙利用を無効にする。
upstreamへの投稿はしていない。

## 条件と再実行

warmな`O=output-rauc-backend`を使った。RAUCだけはpatchの前後で
同じ出力先へ再展開・再設定・再buildし、他の依存とcompilerを変えていない。
Buildrootは`bbbdab36565d4941b6b0449a0eedb5aac8a10c2e`、
RAUCは1.15.2、OpenSSLは3.5.9、CA packageは20260816+nmu1である。
開発containerは`msd-dev:work-rauc`。実際のtoolの版・hash・ELF sectionは
[tool原票](2026-11-29-rauc-streaming-entry/tool-versions.txt)に保存した。

製品buildは次の1回である。`BR2_DL_DIR`にはhost側のrepo内pathを渡す。

```sh
MSD_DEV_IMAGE=msd-dev:work-rauc BR2_DL_DIR="$PWD/dl" docker/msd-dev make -C output-rauc-backend msd_cardputerzero_defconfig
MSD_DEV_IMAGE=msd-dev:work-rauc BR2_DL_DIR="$PWD/dl" docker/msd-dev make -C output-rauc-backend
```

build時は基準commitに未commitの変更を加えた状態であった。
[source hash](2026-11-29-rauc-streaming-entry/source.sha256)が製品変更・試験・測定scriptを特定し、
[入力原票](2026-11-29-rauc-streaming-entry/inputs.json)がSD image・bundleとhost/targetのsourceを特定する。
これは配布用Releaseのbuildではない。内部版は基準commitの日時であり、版下限の迂回はしていない。
build後に抽出した入口のhashはsourceと一致した。

## build・patch・host試験

[製品build抜粋](2026-11-29-rauc-streaming-entry/product-build.excerpt.txt)は終了0だったbuildの必要行である。
[RAUCの再構築抜粋](2026-11-29-rauc-streaming-entry/patched-rauc-build.excerpt.txt)では、
target-raucとhost-raucの両方に`0001-nbd-https-and-bounded-retry-after.patch`を適用した。
両方の`src/nbd.c`のSHA-256は同じ
`cff9a110401fd4550deceb8f42ec3a0a932aa7e3b1662d825c04d3349f933f83`である。
target binaryにも新しいRetry-Afterの診断文字列がある。

| 検査 | 結果 | 原票 |
|---|---|---|
| 入口 | 28 tests、全件成功。URL・二段階同意・版・hash差替え・保留中断・確定区間を含む | [stdout/stderr](2026-11-29-rauc-streaming-entry/entry-tests.txt) |
| backend・readback | 75 tests、全件成功。保存済みmetadata入力とURL再取得なしを追加 | [stdout/stderr](2026-11-29-rauc-streaming-entry/backend-tests.txt) |
| Buildroot設定 | 31 tests、全件成功。TLSとCMSの分離・CA packageを追加 | [stdout/stderr](2026-11-29-rauc-streaming-entry/config-tests.txt) |
| 通信と旧道具guard | 7 tests、全件成功 | [stdout/stderr](2026-11-29-rauc-streaming-entry/transport-tests.txt)・[要求原票](2026-11-29-rauc-streaming-entry/transport-events.jsonl) |
| ShellCheck | 変更した8 scriptを`-x`付きで検査、終了0 | [出力](2026-11-29-rauc-streaming-entry/shellcheck.txt) |

原票の空白とpatchのcontextを保存するため、whitespace検査は原票directoryとpatchを除いて行った。
当初はbuild全文の上流pathとANSI色指定を例外表へ登録したが、Review後は必要行の抜粋へ置き換えた。
不要になったlink例外6件と文字検査の生成物例外1件は削除した。全文のhashと再取得手順は[Review追補](2026-11-29-rauc-streaming-entry/review.md)に記録した。
検査programとCIは変更していない。契約は40,000 bytesを超えたため、
更新commandの入力・通信・中断という単位を[更新入口の契約](../design/rauc-update-entry.md)へ分けた。

入口試験中の`RAUC writer acceptance: failed`は、故障を注入した負の対照の出力である。
通信試験のserver側ConnectionResetErrorは、TLS拒否の負の対照によるもので、suiteは成功した。
403・Rangeの200は最初の要求で失敗し、全量へのfallbackはない。
429は秒数・HTTP-date・欠損・不正headerを確認した。継続429は初回と5 retryで失敗し、
31秒の指定は早くretryせず失敗した。HTTPS redirectは成功し、HTTPへのredirect先には到達しない。
TLSの誤CAとinfo後のmanifest hash不一致は失敗し、slotとboot状態のbytes・mtimeは変わらない。

Buildrootの通常host-raucはnetwork無効である。通信の実動試験には、
同じpatch済みsourceからnetwork・streaming・JSON有効、service無効の別host binaryを作った。
host用の`PKG_CONFIG_SYSROOT_DIR=/`とhostのpkg-config directoryを指定してMesonを設定する。
`MSD_RAUC_NETWORK_HOST`と`MSD_RAUC_HOST_DIR`を指定して
`/usr/bin/python3 tests/rauc-update/transport.py`を実行する。未指定時は通信6件をskipする。
containerのrootでsandboxを使う試験にはSETUID・SETGIDだけを追加した。
TLS用CAとCMS用CAは別の使い捨てfixtureで、TLS検証は無効にしていない。
fixture・秘密鍵は試験後に削除し、原票に含めていない。generatorの乱数seedは20261123である。

## 容量

完成したrootfsを抽出し、新しい入口を共通にしてCAとpatchだけを切り替えた。
これらは比較用SquashFSであり、追加の製品SD image buildではない。
Zstd level 22、128 KiB block、2 workers、全ownerをroot、file時刻とmkfs時刻を0にそろえた。
共通のsort wrapperと表も固定した。baselineのRAUCには製品と同じstripを適用した。
再実行は`board/cardputerzero/tools/bench/rauc-streaming-size.py --help`を参照する。

| 条件 | 通常fileの合計bytes | SquashFS bytes |
|---|---:|---:|
| CAなし・patchなし | 53,327,524 | 26,669,056 |
| CAなし・patchあり | 53,327,524 | 26,669,056 |
| CAあり・patchなし | 53,689,012 | 26,886,144 |
| CAあり・patchあり | 53,689,012 | 26,886,144 |
| CAあり・patchあり、A/A再pack | 53,689,012 | 26,886,144 |

**CAは通常fileで+361,488 bytes、SquashFSで+217,088 bytes。patchはこのbuildのfile長では差0 bytes。**
RAUC binaryは両方357,384 bytesだがhashは異なる。差0を、codeの変更が無いことや他条件での容量保証とは扱わない。
A/Aはbytesだけでなくhashも一致した。製品のrootfs.squashfsも26,886,144 bytesである。
SDのslotは既存の固定長のまま変更しない。

[CSV](2026-11-29-rauc-streaming-entry/sizes.csv)、
[条件とfile一覧](2026-11-29-rauc-streaming-entry/conditions.json)、
[圧縮の全文](2026-11-29-rauc-streaming-entry/size-commands.txt)に生値を保存した。
sort表にはrootfsに無いmodule名があり、製品buildと比較用再packの両方で
`Cannot stat sortlist entry`が出た。同じ表を使う各条件で非fatalとなり、A/Aも一致した。
この作業では共通sort設定を変更していない。

## QEMU起動

`OUTPUT_DIR`を`output-rauc-backend`、`QEMU_BOOT_TIMEOUT=900`として
`board/cardputerzero/qemu/test-boot.sh`を実行した。同時実行は1本である。
[出力](2026-11-29-rauc-streaming-entry/test-boot.txt)は次のとおり。

```text
QEMU fresh reached ready after 419 seconds.
QEMU boot marker and login prompt found for root /dev/mmcblk0p5.
QEMU ready restart reached ready after 50 seconds.
QEMU boot marker and login prompt found for root /dev/mmcblk0p5.
```

両方ともQMP quit成功、returncode=0、reaped=true、fallbackなし。
[serialのhashと取得先](2026-11-29-rauc-streaming-entry/serial.json)と、
root・ready・loginのtext抜粋を保存した。全文はこの記録には収録していない。
QEMU install、fs-compare、実GitHub asset、実機の電断・firmware tryboot・LCDは未確認である。

## 失敗した試行

- baselineの最初のcommandはhost pathとして`/work/dl`を渡してしまい、`mkdir: Read-only file system`で開始前に停止した。[原票](2026-11-29-rauc-streaming-entry/baseline-failure-01.txt)。
- `rauc-rebuild`ではBuildrootのfile一覧のbefore fileが無く`comm`の警告が出た。`rauc-reconfigure`で採取し直したbaselineを使った。[警告原票](2026-11-29-rauc-streaming-entry/baseline-warnings-02.txt)・[採用したbaselineの抜粋](2026-11-29-rauc-streaming-entry/baseline-build-03.excerpt.txt)。
- 入口の初期試験で、確定区間のsignal無視がprogress子processへ継承され、TERMによる停止待ちが終わらなかった。さらにdashのkill引数の不備を修正した。最終28件は成功している。
- 別host binaryの初期構築では、MesonのPython path、target名の曖昧さ、target用pkg-config sysrootが混ざった。host環境へそろえて構築した。製品buildの再実行はしていない。
- 通信試験の初回はSETGID不足でNBD helperが起動しなかった。SETUID・SETGIDと公開fixture directoryの読取りを整えた後、原票fileへの書込み権限で失敗した。最終試行はJSONをstdoutへ記録して成功した。[起動失敗](2026-11-29-rauc-streaming-entry/transport-failure-02.txt)・[記録先失敗](2026-11-29-rauc-streaming-entry/transport-failure-03.txt)。
- 最初のShellCheckはsource追跡の`-x`が不足した。履歴guardで到達しない旧関数にはSC2317・SC2329の抑止を付け、最終検査は成功した。

## ⑥bの計画

利用者の確認後、別PRで行う。以下は未実施の見積りである。初回は4時間を上限とし、
超過時は回数や条件を黙って減らさず、未測定を報告する。

| 条件 | 回数 | 1本の見積り |
|---|---:|---|
| full転送と同条件A/A | 5+5 | 各5〜7分 |
| adaptiveのindex cold・warm・corrupt | 各5、計15 | 各5〜7分 |
| 403・継続429・Rangeの200・切断・install中cancel・readback中cancel | 各1、計6 | 各1〜3分 |

正常比較25本は125〜175分、故障6本は6〜18分、準備と集計は30分で、
**合計161〜223分、約2時間40分〜3時間45分**を見込む。故障は機能確認1回であり、性能比較に使わない。
実測は今回の起動419秒・ready再起動50秒だけで、install時間は未測定である。

同じ初期SD snapshot・同じimage bytes・同じ版・同じCAを使い、毎回slotとfloorを戻した写しで開始する。
full用とadaptive用はimage checksumを同一とし、manifestのadaptive設定だけを変えて署名する。
同じ版を再適用する迂回optionは足さない。network・TLS用CA・DNSは試験専用の写しにだけ設定する。
hostの閉じたHTTPS serverでRange・redirect・故障を注入し、実GitHub互換の合格とは分ける。
取得payload bytes・guest受信bytes・時間・RAM peak・partition別writeを区別し、生値・中央値・最小最大を保存する。
QEMUのDT代用を実firmwareのone-shot trybootの証拠にせず、実SD電断とLCDは実機待ちとする。

## 追補：非0終了での再実行案内

利用者の指示に従い、metadata拒否を含む非0終了の案内を共通終了処理へ移した。
容量と起動を確認したbuildと、その後のscript修正を次のとおり区別する。

| 対象 | commit | 確認した範囲 |
|---|---|---|
| 容量・test-boot.shの対象buildの製品sourceを保存した版 | `a4a75a7500a49a4431d2b190d559791c535c05ce` | 上記の容量測定・QEMU通常起動。実際のbuild時のHEADと未commit状態は「条件と再実行」および既存の入力原票のとおり |
| overlayの更新scriptの修正版 | `f66d1e5197fe852c5b2123920dbc14295fdbdc96` | hostの入口試験31件とShellCheck。製品fileの変更は`board/cardputerzero/rootfs-overlay/usr/sbin/msd-rauc-update`だけで、同じcommitにhost試験の変更を含む |

修正版では共通終了処理が非0を返すとき、次の英日案内を標準errorへ1回だけ表示する。
RAUCの段階別errorにあった再実行案内は共通処理へ集め、HTTPSのnetwork・TLS CA・時計の確認文は残した。

```text
Check the error above and retry explicitly / 上記のエラーを確認し、明示的に再実行してください
```

host試験では既存の入力拒否・空や不正なmetadata・段階別失敗・中断に案内があることと、
成功時には案内がないことを確認した。引数なし・不正な引数、未処理のcommand失敗、
後片付けの失敗も追加した。未処理のcommand失敗では終了値23を保つことも確認した。
[試験出力](2026-11-29-rauc-streaming-entry/retry-entry-tests.txt)は次のとおりである。

```text
Ran 31 tests in 17.788s

OK
```

既存のhost toolをPATHへ通し、開発containerの`/usr/bin/python3 tests/rauc-update/run.py`で実行した。
修正したscriptへの`ShellCheck -x`は終了0で出力なし。
[修正sourceのhash](2026-11-29-rauc-streaming-entry/retry-source.sha256)も保存した。
**追加build・容量測定・QEMU再実行はしていない。build済みrootfs・SD image・bundleにこの文言修正は含まれない。**
上記の容量値とtest-boot.shの結果を、修正版の測定・起動結果としては扱わない。

Review後の圧縮再現手順・build抜粋の取得手順・通信の期限と表示の修正は、
[Review追補](2026-11-29-rauc-streaming-entry/review.md)に分けた。測定済みbuildの数値と混同しないためである。
