# 製品kernel設定と全optionの静的調査

- 状態: 完了（静的棚卸し。製品設定の変更なし）
- 日付: 2026-12-08
- 担当: Devin
- 関連: [調査](../research/security/kernel-hardening-2026-12.md)

## mainの認証実装取込み後の注意

2026-12-08、PR #355を含むmain `b2d0bc7`を取り込んだ。
以下の採取値・CSV・checker結果は引き続き基準`edd1c431`の記録であり、
認証実装後のmainの全option表ではない。今回は再build・再採取・再生成を行わない。

新mainのdefconfigは`BR2_TARGET_ENABLE_ROOT_LOGIN=n`、
`BR2_ROOTFS_USERS_TABLES`への製品user表指定、`BR2_PACKAGE_SUDO=y`を追加した。
外部Kconfigの`BR2_PACKAGE_MSD_DATA_UNLOCK`にはglibc依存とlibxcryptのselectが加わった。
BR2の値・依存評価・明示指定の分類に影響するため、現在の製品設定が必要なら別runで照合する。
元CSVのcandidate-change等も当時の判断として保持し、新しい値へ書き換えない。

kernel固定source・linux.fragment・Buildrootのgitlinkに差分はない。
ただし、新mainで生成する最終kernel configと実効状態は再照合しておらず、
古いchecker結果を新imageの受入れ証拠には使わない。

## 目的と採否の基準

製品の設定を変えず、候補の依存と利用箇所を調べる。性能の比較実験ではない。
Kconfigの全symbolとCSVの差集合が0、重複が0、採取した.configの全行との値の不一致が0なら、棚卸しを完了とする。
依存不成立で.configに出ないsymbolも含める。型のない参照名、定数、無名choiceはoption数に含めない。
checkerのFAILは自動採用の理由にせず、debug・回復・性能・利用者の操作を変える候補には利用者判断を求める。
同じ入力の静的処理なので本採取は1回。意図した設定差を写しに加える負の対照を行う。速度・RAM・実機安全性の結論には転用しない。

## 条件と手順

基準はmain `edd1c4316fc6f3cebb5d3a55c9bf718f2bd959e8`、Buildrootは2026.11 `fdd5941e9753447802dc5fdcd67da3fc31f86659`。
既存の`output-buildroot-202611/candidate`は実build済みで、その原本は再構成・再buildしない。
最新mainから`output-kernel-hardening-main/config`へdefconfigを新規展開し、既存buildとの差が`BR2_EXTERNAL_MSD_VERSION`だけであることを確認した。
R02作業中のsudo有効buildはmainの製品設定と異なるので使わない。
その後、原本を別directoryへコピーし、最新mainでdefconfigとmakeを実行した。最終採取にはこのwarm buildを使う。
元のtoolchain/kernel/package cacheを使い、全sourceからのcold buildではない。実imageの動作・mount・sysctlは今回測らない。

checkerはworkflow固定のv0.6.17.1、commit `afc376f2a935994793343cfeb05953583cc30191`を使う。
kernelとBuildroot自身のKconfig parserを使い、追加のparser依存を導入しない。生成処理と入力hashは後掲の記録に保存する。

## 実行

```sh
cp -a --reflink=auto output-buildroot-202611/candidate output-kernel-hardening-main/build-main
docker/msd-dev make -s -C vendor/buildroot BR2_EXTERNAL=/work \
  O=/work/output-kernel-hardening-main/build-main msd_cardputerzero_defconfig
docker/msd-dev bash -c 'MSD_RAUC_PUBLIC_CA_FILE=/work/board/cardputerzero/keys/rauc-ca.pem make -C output-kernel-hardening-main/build-main -j2'
docker/msd-dev bash docs/research/security/collect-kconfig.sh \
  output-kernel-hardening-main/build-main output-kernel-hardening-main/native-main-01
```

collectorは新規directory以外を拒否する。CSV生成は[再生成手順](2026-12-08-kernel-hardening-options/README.md#再生成)を参照。
checkerはclone先のHEADが固定commitと一致することを確認してから次を実行した。

```sh
docker/msd-dev output-kernel-hardening-main/checker/bin/kernel-hardening-checker \
  -c output-buildroot-202611/candidate/build/linux-custom/.config \
  -l board/cardputerzero/cmdline_rootfs_a.txt -m json
```

text出力は同じ入力でmode指定を外したもの。
予備採取のkernel .configと最終mainのものはSHA-256がともに`6d13cd84f24845283d5b3e34c66002fcf172e846c676a13459e6479354c3cd66`。
同一入力のcheckerを再実行せず、その全出力を採用した。

## 結果

| 対象 | 全symbol | .config保存 | 未保存 | 保存行の欠落・機能値不一致 |
|---|---:|---:|---:|---:|
| kernel | 18,430 | 6,847 | 11,583 | 0 |
| BR2 | 9,323 | 3,440 | 5,883 | 0 |

最終採取ではbuild識別子のcontext差も0。candidate予備採取時だけ、.configとgenerated external Kconfigの識別子が異なり、個別に記録した。
checkerは271件、181 OK・90 FAILで、実行自体の終了値は0。FAILを隠したり、脆弱性の確定件数へ換算したりしない。
負の対照は写しのHARDENED_USERCOPYだけをyから未設定へ変え、同じcheckerの該当行がOKからFAILへ変わることを確認した。製品設定は変えていない。
別にcollectorのcoverage検査は、NM/OBJCOPY未指定によるRELR関連2値の再計算不一致を検出し、CSV出力を拒否した。

## 失敗・警告と修正

- compile-01: kernelのscripts/include指定不足。compile-02: 古いBuildroot headerが要求するstdlib/string宣言不足。upstreamは編集せずcollector側で修正した。
- native-01: BuildrootのBASE_DIR等が未設定でexternal treeを読めず停止。MakefileのCOMMON_CONFIG_ENVを確認して環境を補った。
- inventory-01: 上記RELRの2値を検出。kernelのtools-support-relr.shが使うcross NM/OBJCOPYも指定し、全保存行との一致を得た。
- GitHub releases/latest APIはBuildrootとcheckerで404。bodyは未保存。別にgitのstable tagを記録した。
- warm buildは終了0。BusyBoxの未使用値等のcompiler warning、削除済みmoduleのsortlist entryに関するwarningがある。原logを保持し、製品設定を変更して消してはいない。

## 証拠と未確認

[集計CSV](2026-12-08-kernel-hardening.csv)、[metadata](2026-12-08-kernel-hardening.metadata.json)、
[checker JSON](2026-12-08-kernel-hardening-checker.json)、[checker text](2026-12-08-kernel-hardening-checker.txt)、
[生入力・parser出力・失敗log archive](2026-12-08-kernel-hardening-evidence.tar.gz)を保存する。
metadataは入力・Image・生成CSV・archive各memberのSHA-256を持ち、archiveを再読してmemberの一致を確認する。
環境はDebian 13、host GCC 14.2.0、cross GCC 15.3.0（Bootlin 2026.08-1）。container IDと実行時の版出力はmetadata/archiveにある。

QEMUと実機は今回起動していない。速度・RAM・image容量の新旧比較、実効mount/sysctl、profile/ruleset強制、IRQ・物理回復は未確認。
warm buildは原本の使い捨てPKIも継承した。実行argvのMSD_RAUC_PUBLIC_CA_FILEは現recipeの入力ではなく、本番CAへの切替えにはならない。
image・bundleを本番署名の証拠や配布物として扱わない。採取の目的は設定値とkernel inputの固定である。
候補の機能・性能・物理回復に関わる採否は[調査の表](../research/security/kernel-hardening-2026-12.md)のとおり判断待ち。
