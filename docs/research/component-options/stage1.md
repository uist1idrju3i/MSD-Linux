# R17/R18・P2-2 段階1の部品照合

[部品の索引](README.md) / [4段階の計画と残件](audit-gaps.md)

製品設定を変更せず、現行の選択と調査済みの採否を対応付けた。
照合元はMSD/Linux `63039115afe2b47e3bc3da46b9c1c951a6498bdc`、
Buildroot `fdd5941e9753447802dc5fdcd67da3fc31f86659`、
開発OCI入力タグ `inputs-c3bbbbae38bc9629`（amd64）。

| 対象 | 採用表 | 照合した範囲 |
|---|---|---|
| 製品と開発のBuildroot | [選択、代替と設定](stage1-buildroot.csv) | 各125件。target 56・host 58・仮想8・rootfs 3。両profileのshow-infoが一致したため表は共通。root loginなどprofile固有の設定まで同じではない |
| 開発OCIの最終amd64 stage | [APTと採用理由](stage1-apt.csv) | 245件。[12月7日の棚卸し](../dependencies/development-apt-20261207.csv)を基準に、[12月18日のセキュリティ更新](../../experiments/2026-12-18-dev-image-refresh.md)で変わった7件の版を反映。採否と設定は維持 |
| CIで参照するAction・runner・固定tool | [CIの選択](stage1-ci.csv) | workflowとローカルActionにある直接参照7件、runner 2件、固定tool 7件 |

Buildrootの旧[package表](packages.csv)に対し追加47件、版差24件、同版35件、
構造上の項目11件、表示版だけでは比較できない項目8件を確認した。
同版は同じoptionを証明しない。例えばLinuxの表示版は `custom` なので
固定tarballを製品defconfigで識別する。Bootlin SDKに内包されるGCC、binutils、
glibc等は[SDKの採否](../dependencies/buildroot-202611-sdk.md)を参照する。
選択情報から生成したCycloneDXの114件は、show-infoの非仮想host/targetと一致した。
これは最終配布物のSBOMではない。

上の件数は削減前の採取結果。段階3の候補6の製品・開発構成では、
LVMの標準導入を無効にしたことでtargetのlibaioが選ばれず、
各124件（target 55件）になった。
候補9ではtargetのe2fsprogsも選ばれず、製品・開発の構成から
それぞれ採取したshow-infoを123件（target 54件）、欠落0件で照合した。
この照合は生成したrootfsとは別に行った。
hostのe2fsprogsと、新旧のファイルシステム比較構成のextツールは残す。
[段階3の記録](../../experiments/2026-12-18-t57-stage3-reduction.md)に
生成物と動作の確認を分けて記す。

## 再照合

リポジトリ直下で、以下を開発OCI内で実行する。新しい出力先を使う。

```sh
make -C vendor/buildroot BR2_EXTERNAL="$PWD" \
  O="$PWD/output/audit-product" msd_cardputerzero_defconfig
python3 board/cardputerzero/tools/configure-dev.py output/audit-development
make -s -C output/audit-product show-info > output/audit-product/show-info.json
make -s -C output/audit-development show-info > output/audit-development/show-info.json
dpkg-query -W -f='${Package}\t${Version}\n' > output/audit-product/apt.tsv
python3 docs/research/component-options/stage1_inventory.py \
  --product output/audit-product/show-info.json \
  --development output/audit-development/show-info.json \
  --apt output/audit-product/apt.tsv \
  --check docs/research/component-options
```

検査は母集団と版、採否の欄の欠落・余分な行・重複・空欄を検出する。
`--check`の代わりに `--legacy-buildroot packages.csv` と
`--legacy-apt apt-surfaces.csv`（実際のファイルパスを各引数に渡す）を指定すると
旧台帳との比較をCSVで出す。採用表の空の版欄は元の選択情報に版がないものを示す。

## 照合で証明しないこと

`missing=0` は上の母集団の行についての結果であり、上流の全option tokenの結果ではない。
既存の[Unbound照合](unbound.md)は別に実行し、build 523件・runtime 408件で
`missing=0` だった。他の部品では固定版の全help、既定値、全runtime項目と個別採否が
そろっていない。APTの欄に記すsource分類は、各binary packageの全optionを示すものではない。
変更した固定版と古いoptionの記録は同一視しない。

[段階1の追加照合](stage1-remainder.md)はarm64 OCI、OCIの中間段と非APTの同梱物、
runner同梱ツール、Actionの子参照とbundle、rootfs overlayと生成後の項目を別の母集団で扱う。
各母集団の限界と、引き続き未確認の事項は追加照合の記録に示す。
生成に使った実効引数や実機動作は未検証。

## 段階2〜4の候補

| 段階 | 作業と条件 |
|---|---|
| 2: 実効値 | host/target別にconfigure cache・Meson/CMake・wrapper・実compile/link・kernelの .cmd を保存し、最終ELFの依存・binary/imageのhashへつなぐ。冷温cacheと失敗も分けて記録する |
| 3: 削減 | BusyBox applet/SUID、cryptsetupのtoken/OPAL/reencryption、LVM CLI、Btrfs convert、ext系救援tool、codec、libcurlのprotocol/proxy/cookie、OpenSSLの旧算法・provider・CLI、GLib/GIO・各library、不要firmwareやOCI/CIの同梱物を個別に検討。consumerと救援の入口を調べ、正常・空・拒否・故障を試してから変更する |
| 4: 強化と速度 | SSP/FORTIFY/PIE/RELROの実効不足を先に確認する。kernel・moduleとprivileged helperも対象とする。stack-clash/CFI・BTI/PACは対象compilerとCPUの対応を調べる。-O2/-O3/LTOはpackageごとに容量・RAM・時間・互換性を測り、一括変更しない |
