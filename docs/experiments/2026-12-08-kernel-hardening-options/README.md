# 製品の全Kconfig option表

[候補と推奨](../../research/security/kernel-hardening-2026-12.md) / [実験と入力hash](../2026-12-08-kernel-hardening.md) / [件数・CSV hash](inventory.json)

**この表は採取基準`edd1c431`の記録であり、PR #355取込み後のmainのBR2設定ではない。**
[入力変更の注意](../2026-12-08-kernel-hardening.md)を参照する。CSVとchecker結果は再生成していない。

## 読み方

固定したmainの製品Buildroot設定と、そのARM64 kernelのKconfig graphをnative parserで読む。
kernel 18,430、Buildroot BR2 9,323 symbol。依存不成立や非選択で.configに保存されないものも含む。
未定義参照、定数、無名choiceと、ARM64でsourceされない他architecture専用のkernel定義は対象外。
重複・保存行の欠落・機能値の不一致はいずれも0。入力は[archiveとmetadata](../2026-12-08-kernel-hardening.metadata.json)で固定する。

| 列 | 意味 |
|---|---|
| symbol、value | prefixを含む名前とnative計算値。保存行はbuilt .configとの一致を照合。stringはJSON引用、非適用scalarの空値も`""`で表す |
| origin | explicitはrepoのdefconfig又はlinux.fragmentに宣言あり。default:upstream-defconfigはkernelのbcm2711_defconfigに宣言あり。それ以外はKconfig default/select/環境由来 |
| category | 定義sourceのsubsystem。large familyの共通維持理由をまとめる単位 |
| security_relevant | checker掲載・個別候補・security/crypto/net・暗号FS・module/実行memory等のkernel制御、又は認証/暗号/防御flag等のBR2 symbolをyとする。nは無害・CVE非該当の証明ではない |
| decision | keepは値を保つ。candidate-changeは既に承認済みR02への接続候補。needs-user-decisionは機能・debug・回復・性能との判断が先。どれもこの変更で設定を適用した意味ではない |
| reason | security項目は候補の個別理由、又は各symbolの用途prompt・現値・直接依存・checker結果を記す。その他はsubsystem群の維持理由 |
| type、source、line | native Kconfigでの型と定義の参照先。sourceはkernel tree又はBuildroot treeからの相対path。externalはrepoからのpath、generatedは生成された外部tree定義 |
| recorded_in_config | built .configに保存されたか。nを「無効」と同一視しない。hiddenで自動選択されるものもある |
| direct_dependency | nativeの直接依存式の評価。0=n、1=m、2=y。promptの可視性や全reverse-selectの説明ではない |

explicitは宣言の所在であり、その値がselect・依存条件より優先する保証ではない。
Buildroot recipeの`*_CONF_OPTS`、BusyBoxの個別設定、package内部の全compile option、実行時sysctl・mount flagは別の調査対象。
mainに未包含のR02実装branchの値を混ぜず、現在値と承認済みの方針を区別する。
予備採取ではgenerated Kconfigのbuild識別子だけが古い.configと異なったため、その差を記録した。
最終main採取ではその差も0であり、feature optionの不一致を例外扱いしてはいない。

## CSV

各domainをsymbol順に並べ、1,000行ずつ分冊した。これは表の配送単位で、category・採否の区分ではない。
全fileのSHA-256と件数はinventory.jsonにある。各CSVは1 MB未満、結合時のheader重複に注意する。

| domain | file |
|---|---|
| kernel 1-5 | [01](kernel-01.csv)、[02](kernel-02.csv)、[03](kernel-03.csv)、[04](kernel-04.csv)、[05](kernel-05.csv) |
| kernel 6-10 | [06](kernel-06.csv)、[07](kernel-07.csv)、[08](kernel-08.csv)、[09](kernel-09.csv)、[10](kernel-10.csv) |
| kernel 11-15 | [11](kernel-11.csv)、[12](kernel-12.csv)、[13](kernel-13.csv)、[14](kernel-14.csv)、[15](kernel-15.csv) |
| kernel 16-19 | [16](kernel-16.csv)、[17](kernel-17.csv)、[18](kernel-18.csv)、[19](kernel-19.csv) |
| Buildroot 1-5 | [01](buildroot-01.csv)、[02](buildroot-02.csv)、[03](buildroot-03.csv)、[04](buildroot-04.csv)、[05](buildroot-05.csv) |
| Buildroot 6-10 | [06](buildroot-06.csv)、[07](buildroot-07.csv)、[08](buildroot-08.csv)、[09](buildroot-09.csv)、[10](buildroot-10.csv) |

kernelではkeep 18,350、needs-user-decision 80。BR2ではkeep 9,320、candidate-change 3。
個別security印はkernel 1,432、BR2 438。checkerの提案を全て採用済みと数えず、FAILのある行は個別判断へ送る。

## 再生成

repo rootで固定したbuild出力を指定する。出力先が既存なら停止し、証拠を上書きしない。

```sh
docker/msd-dev bash docs/research/security/collect-kconfig.sh \
  output-kernel-hardening-main/build-main output-new-native
python3 docs/research/security/kernel_inventory.py \
  --native output-new-native \
  --checker docs/experiments/2026-12-08-kernel-hardening-checker.json \
  --kernel-defconfig output-kernel-hardening-main/build-main/build/linux-custom/arch/arm64/configs/bcm2711_defconfig \
  --output output-new-inventory
python3 -m unittest discover -s docs/research/security -p 'test_*.py'
```

native collectorは既存buildのparser objectとcross compilerを使う。別版のKconfig objectを混ぜない。
collectorがparseするgenerated external treeとConfig.inも同じ状態で用意する。
checkerに異なるkernel/cmdlineを使う場合、古いchecker出力を流用せず別run IDで採取する。
