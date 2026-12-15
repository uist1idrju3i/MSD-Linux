# 省電力調査の母集団と再照合

[省電力調査](power-management.md)へ戻る。

## 表の読み方

1852行という行数だけを網羅の根拠にはしない。
固定sourceから抽出した`(surface, option)`集合とCSVの集合を比較し、
missing/extra/重複、sourceと生成設定のhashの変化を検出する。
意味、既定、採否の全てを機械が判断する検査ではない。

| 面 | 固定sourceの抽出対象 | 表 |
|---|---|---|
| wpa build | defconfigとMakefileに出る全`CONFIG_*`。末尾underscoreの展開用prefixはoptionでないため除外 | [network](power-network-options.csv) |
| wpa runtime | config.cの`ssid_fields[]`と`global_fields[]`。ifdef前の集合で、未buildの機能も含む。deprecated aliasも残す | 同上 |
| dhcpcd runtime | if-options.cの全`cf_options[]`とdhcpcd.conf.5.inの設定項目の和集合。man未掲載の項目も設定fileから共通parserへ渡る | 同上 |
| Buildroot | wpa_supplicant、dhcpcd、powertop、linux-tools、iw、wireless-regdb、bluez5_utilsのConfig.inの全symbol | 同上 |
| kernel Kconfig | net/wireless、net/mac80211、brcm80211、cpufreq、cpuidle、drivers/base/power、kernel/power、thermal、net/bluetooth、drivers/bluetooth、vc4、media/i2c、usb/core、opp以下の全Kconfig。time/Kconfig、Kconfig.hz、Kconfig.preempt、drivers/base/Kconfigも対象 | [kernel](power-kernel-options.csv) |
| CONFIG_PM系 | 選択directory外も、kernelの全Kconfigを走査して`PM*`と`ENERGY_MODEL`を追加。PMBUS等の電力管理以外も除外しない | 同上 |
| module parameter | net/wireless、net/mac80211、brcmfmac以下の全Cのmodule_param、named/string/array/cb系列 | 同上 |
| NVRAM | 固定firmwareのbrcmfmac43430/43436sの全txt key。board別fileの同名keyは別のsurface | [NVRAM](power-nvram-options.csv) |

既存[network-build-options.csv](network-build-options.csv)と
`tests/msd-network/options.py`も使い、dhcpcdの全configure引数、Buildroot公開値、
wpa最終.configの採否を照合する。今回の抽出器は既存表を書き換えない。
PM QoS、nl80211 command、sysctl、config.txt、timer、追加packageの扱いは
[重点表](power-management.md)と[network重点表](power-dual-network.md)に記録した。

### 既定値と実効値の限界

- wpa buildのdefconfigは上流が配布する設定例。Makefile内の派生値と、
  最終.configで明示した値を分ける。「未設定」は機能の完全除去の証明ではない。
- wpa runtimeの既定は初期化関数のC式を記録する。`DEFAULT_*`はconfig.hと
  config_ssid.hを参照する。0/NULLで初期化される複合fieldやaliasの意味はparserが正本。
  例示したsampleの値を一律に既定として転記しない。
- networkの現在値はwifi.cの固定SET_NETWORK一覧とRO global設定から採る。
  SSID/password/PSKは採取しない。controlの可変値や実機の読戻しは未実施。
- Kconfigのdefaultは条件式のまま記録する。depends/select/choiceをsourceから再評価する
  独自solverは作らず、現在値には生成.configを使う。
- dhcpcdの個別の既定説明は、CSVのevidence列にmanの原文を保持した。
  型やdriver依存で単一の既定値にできないものを、全て0/nで埋めない。
- source抜粋は空白を正規化した参照用の引用。source全体の代わりにはならない。
  effectの「未確認」は省電力の効果がないという意味ではない。
- kernel module、firmware、clock、sysctlの「明示なし」と、実機での「無効」は異なる。
  稼働値の未採取は、全option集合のmissing=0でも残る。

今回の範囲は列挙した部品と指定された重点項目であり、
kernelの全subsystem・全sysctl・全firmwareの非公開iovarを網羅したという主張ではない。
全Kconfig表にはcameraやcpufreqの非対象board向けdriverも含む。
それらは現行値を維持し、この製品向けに新たに有効化しない。

### Reviewで判明した列挙の欠落

初版ではKconfigのconfig宣言を行頭に限定したため、choice内で字下げされた
HZ_100/HZ_250/HZ_300/HZ_1000が欠落した。parserと表が同じ欠落を持ち、
当時のmissing=0では検出できなかった。字下げされた宣言も読み、
help内の説明・設定例とバックスラッシュで継続した条件は宣言や境界と区別するよう修正した。
全kernel表は676項目から680項目になった。選択中のHZ_250も表に含む。

初版の設定読取りは`# CONFIG_X is not set`を捨てていた。
修正版はkernelとBuildrootの明示的な無効値を`n`とし、
そのsymbol自体が生成.configに存在しない場合を「生成.configに項目なし」と区別する。
同じ規則をwpaのbuild設定にも適用し、普通のコメント行は設定として採らない。

初版ではwpaの設定名と`ssid->eap`以下のmemberを対応付けていなかった。
`INTe`、`STRe`、`STR_KEYe`、`STR_LENe`、`BOOLe`の第2引数から、
入れ子のmemberへの対応を読み取るよう修正した。
`fragment_size`の既定は`DEFAULT_FRAGMENT_SIZE`（1398）、
`sim_num`は`DEFAULT_USER_SELECTED_SIM`（1）であり、0/NULLという初版の記録を訂正した。
数値の定義は固定版config_ssid.h。これらを製品で明示設定したという意味ではない。

dhcpcdのman未掲載の項目をCLI/control専用とした初版の分類も誤りだった。
固定版if-options.cのread_configからparse_config_line、
cf_optionsの名前解決、parse_optionへ進む経路を確認した。
例として`noconfigure`は`O_NOCONFIGURE`へ対応し、`DHCPCD_CONFIGURE`を消す。
行自体は初版から表にあったが、修正版では説明と参照先を訂正し、
man未掲載であることを設定fileから除外する理由にしない。
各項目の効果と制約はparse_optionの各caseで確認する。

## 再現

入力は生成済みの`output-kernel-hardening-product`。
kernelの版、WPA/dhcpcdのdirectory名と固定Buildrootはscriptで明示する。
`power-option-sources.json`にsource、生成.config、CM0/3B DTBのSHA-256を保存した。
fileが欠ける、parserが見つからない、hashが違うと検査は失敗する。

```sh
docker/msd-dev /usr/bin/python3 docs/research/component-options/collect-power-options.py \
  --build output-kernel-hardening-product \
  --latest-dir output/power-research-sources
docker/msd-dev /usr/bin/python3 tests/msd-network/options.py \
  --build output-kernel-hardening-product
docker/msd-dev /usr/bin/python3 -m unittest discover \
  -s docs/research/component-options -p 'test_power_options.py' -v
```

CSVの初回生成だけに`--record`を使う。既存fileがある場合は上書きしない。
新しい生成設定へ更新する場合は差分を調査し、旧証拠を保全する。
抽出器のテストは空集合、通常field、alias、欠けたparser、
条件付きKconfig、comment化した設定、missing/extra/重複/空列/値の変化を扱う。

### 採取時の失敗・訂正

最初の実行はdhcpcdの配列終端が同じ行にあることを扱えず、
`ValueError: missing parser table: cf_options`で停止した。
終端の行頭制約を外した。生成済みCSVはこの時点ではなかった。
次にKconfigのblock終端をmenu/choice/source等でも区切るよう修正した。
初回の生成物は`output/power-research-sources/*.first-attempt`へ保全し、最終表を再生成した。
最終表へnetworkの明示SET_NETWORK値を追加した版も、旧生成物を別名で保全した。

## 固定版と最新版

2026-12-15に上流release一覧を参照した。当初は比較だけを行い、その後のwpa_supplicant更新で生成表と入力hashを2.12.2へそろえた。他の部品は更新しない。

| 対象 | 固定 | 参照した最新版 | 今回の差分 |
|---|---|---|---|
| wpa_supplicant | 2.12.2 | 2.12.2 | 2.12からの更新でdefconfig/MakefileのCONFIG集合、global/network field集合に追加・削除なし。CLI等の採否は下表。securityは[更新判断](../dependencies/wpa-supplicant-2.12.2.md)に分ける |
| dhcpcd | 10.5.2 | 10.5.3 | cf_options集合の追加・削除なし。option decoderの型・境界処理等に差があり、token不変は動作不変ではない |
| Raspberry Pi kernel | 6.18.64-v8相当の固定commit | kernel.orgではstable 7.3.9、同LTSは6.18.68 | upstream stableとRaspberry Pi固有patchは別。全Kconfig/driverの版間差分は今回未確認 |
| firmware/Buildroot | 上記固定commit | fixed recipeを正本とした | firmwareの非公開内部設定と、上流最新版の全option差分は未確認。今回の採用・更新はない |

上の「追加・削除なし」は[比較記録](power-version-diff.json)で再照合する。
現在値の表には製品buildの2.12.2を使うが、版間比較の入力は別である。
引数`--latest-dir`には更新前の2.12と更新後の2.12.2を両方展開して置く。
各directoryの`src/common/version.h`が期待する版と一致することを検査し、
`config.c`、`defconfig`、`Makefile`、版headerのSHA-256を版別に記録する。
2.12の入力が欠ける・読めない・版が違う場合は、現在の製品sourceへ代替せず失敗する。
archive hashも記録と比較する。

- [wpa_supplicant 2.12](https://w1.fi/releases/wpa_supplicant-2.12.tar.gz)：`wpa_supplicant-2.12/`へ展開する。archiveのSHA-256は固定Buildrootの`package/wpa_supplicant/wpa_supplicant.hash`と照合した。
- [wpa_supplicant 2.12.2](https://w1.fi/releases/wpa_supplicant-2.12.2.tar.gz)
- [dhcpcd 10.5.3](https://github.com/NetworkConfiguration/dhcpcd/releases/tag/v10.5.3)
- [kernel.org release一覧](https://www.kernel.org/releases.json)

### 版間比較のReview訂正

`27d6919`では、`--latest-dir`の比較元も製品buildの2.12.2へ変えてしまっていた。
2.12を置かずに再照合しても`POWER_VERSION_TOKEN_DIFF=PASS`が出ることを再現した。
この版のPASSは2.12からの版間差分を裏付けない。初回の2.12調査と区別して訂正する。

比較元を上記の独立した2.12へ戻し、両版のheaderと4入力のhashを比較記録に追加した。
実sourceの再照合でもglobal/network field集合とbuild option集合の追加・削除は0で、上表の結論は変わらない。
これはtoken集合の比較であり、既定値・実装・security修正が同じという意味ではない。
回帰試験では版ごとに異なるtokenを検出し、空集合も比較する。
基準fileの欠落・不正な版headerを拒否し、基準が欠けたCLI実行でPASSを出さないことも検査する。

### 2.12.2までの新しい引数・AP設定

| option | 既定 | 製品の値 | 効果と副作用 | 確認と採否 |
|---|---|---|---|---|
| wpa_supplicant `-x` | prefix制限なし | 未指定 | 設定fileの先頭pathを制限する。制限外の追加設定は読書きできなくなる。省電力への効果は未確認 | sourceは2.12.2の`main.c`と`config_file.c`。固定RAM設定と権限制限controlのみを使うため追加指定しない。任意設定を公開する時にhost/QEMUで再評価 |
| hostapd `gas_max_peers` | 10 | hostapd/APをbuildしない | GAS serverのpeer数上限とglobal peer追跡を追加する。上限超過で要求を処理しない。省電力への効果は未確認 | sourceは同tagの`hostapd/config_file.c`、`src/ap/ap_config.c`、`src/ap/gas_serv.c`。STA専用製品へAPを追加しない |

全ての部品の既定値の版間差、実機の電力・RF・省電力復帰は未確認である。
wpa_supplicantの静的な修正別判定と容量・起動の測定は[更新記録](../../experiments/2026-12-15-wpa-supplicant-2.12.2.md)に分ける。
missing=0を不正frameの動的検証や電力効果の証拠とはしない。
