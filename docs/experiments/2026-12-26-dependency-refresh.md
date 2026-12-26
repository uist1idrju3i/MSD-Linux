# Buildroot・カーネル・M5 overlayの保守更新

- 状態: 実施中
- 日付: 2026-12-26
- 担当: Devin
- 関連: [依存監査](../research/dependencies/dependency-refresh-20261226.md)

## 目的と仮説

Buildroot 2026.11.x、Raspberry Pi Linux 6.18系、M5 overlay、yomiyasuを、採用済み系列の最新固定点へ進める。製品の機能構成は変えず、Buildrootのhost-mtools修正とlibffiのbuild修正、カーネル・overlayの保守修正だけを取り込む。上流 `bcm2711_defconfig` に追加された `CONFIG_BATTERY_SBS=m` は、製品が使うM5電池モジュール用の構成にない汎用SBSドライバーなので、fragmentで無効に保つ。

## 採否の基準（結果を見る前に書く）

- 製品defconfigの生成と `make -C output -j$(nproc)` が終了値0で完了する。
- 生成したカーネル設定で `CONFIG_BATTERY_SBS` が無効であり、従来要求している必須機能が消えない。
- `make printvars` で、M5 overlayが `2803b5d01d2a4af4de9e78cd5baf2fb062f35609`、host-mtoolsが `4.0.50`、カーネルtarballが `ba32401d1a428be5a16e4900d03ec8334f8e5a42` を指す。
- `tests/check-kernel-fragment/run.sh`、`tests/rauc-update/run.sh`、`tests/rauc-backend/run.sh` が成功する。
- `make -C output legal-info` が終了値0で、対象のLinuxとM5のlicense hashについてERRORとhash欠落のWARNINGが増えない。
- QEMU 11.1.3でslot A・Bの初回起動、回復、再起動が終了値0。アイドル60秒の書き込み増分が0セクター。
- 上記を満たさない場合は原因を記録し、満たせない部分を未確認または不採用として報告する。

構築可否と起動確認なので各1回とし、所要時間は性能の結論に使わない。更新前の同一出力はVMに残っていなかったが、基準commit `276e22e` の成功したCI run `51332654855` から `msd-cardputerzero-build`・host test・kernel hardeningのartifactを取得し、生成物と監査結果の比較に使う。QEMU時間の基準は直近の[Buildroot・Unbound更新](2026-12-23-buildroot-unbound-refresh.md)と[カーネル・実機部品更新](2026-12-23-kernel-device-refresh.md)の記録も参照する。今回の採否は更新後revisionで実行した結果だけで判断する。

## 条件

| 項目 | 値 |
|---|---|
| 基準の commit | `276e22e`（`origin/main`） |
| 更新後の構築対象 | `88adb75794da639ae792fc5e2dfdac3afbf16366`。この構築の後に直すのは文書だけで、入力の固定点とfragmentは変えない。post-buildは同じcommitの時刻を使う。最終revisionはCIでも確認する |
| ホスト | Devin VM、Ubuntu 22.04.5 LTS、x86_64、2 vCPU、7,932 MiB |
| QEMU | 11.1.3。実行ファイルのSHA-256は `622c4b43e03ff872697be5fbde494420d0e088746281daa3d326107abe07bed4` |
| 使ったツールの版 | 開発image `inputs-e68b7e45761508d9`、image ID `69d8a40be8a8c89457412f0ac9a08b38ad49b37d26f5987908f5fd66065f6c43`、host GCC 14.2.0、Python 3.13.5 |
| Buildroot | `1874f50a55379705736b4c26b1d0d3983a156c4d` から `d315b345a1b68487e7ebac9fb7be0949d57ec327` |
| カーネル | Raspberry Pi Linux `ffa063910ce57d4d61d31097eb8e5bf2439d336c` から `ba32401d1a428be5a16e4900d03ec8334f8e5a42` |
| M5 overlay | `41162e3063b1dbaa22f6b3f46de4418696a364f0` から `2803b5d01d2a4af4de9e78cd5baf2fb062f35609` |
| yomiyasu | v3.6.0 `d0cb703cbca12320bbd800bd7a3ec3fd35a03288` から v3.6.1 `c39bffbcac7461f8d93c4f7c0c379d691ad947bc` |
| 出力先と状態 | `output/`。VMに既存の出力がないcold build |
| 変える条件 | 上記4件の固定点と、カーネルfragmentの `CONFIG_BATTERY_SBS` 無効化 |
| 変えない条件 | defconfigの選択package、RAUC、OpenSSL、QEMU、外部toolchain、`/data`・更新・ネットワークの製品設定 |
| 繰り返し | 構築とQEMU smokeは各1回。性能比較には使わない |
| 入力とバイナリ | カーネルtarballのSHA-256は `7f6b932535ab5ca02bddd72f3f35a77d93914fac830bf04850153330a5f50c11`。license fileのSHA-256は旧版と同じ |
| 初回と失敗の扱い | 失敗した試行はrun IDと理由を残す。途中の写しを成功結果と混ぜない |

## 手順

```sh
gh run download 51332654855 --repo uist1idrju3i/MSD-Linux \
  --name msd-cardputerzero-build --dir output/baseline-276e22e
gh run download 51332654855 --repo uist1idrju3i/MSD-Linux \
  --name host-test-results --dir output/baseline-276e22e-host
gh run download 51332654855 --repo uist1idrju3i/MSD-Linux \
  --name kernel-hardening-report --dir output/baseline-276e22e-khc
gh run download 51332654855 --repo uist1idrju3i/MSD-Linux \
  --name qemu-serial-logs --dir output/baseline-276e22e-qemu
gh run download 51850245019 --repo uist1idrju3i/MSD-Linux \
  --name product-cve-state --dir output/baseline-276e22e-security
docker/msd-dev python3 .github/scripts/check-pins.py consistency
docker/msd-dev tests/check-pins/run.sh
docker/msd-dev tests/check-kernel-fragment/run.sh
docker/msd-dev actionlint .github/workflows/*.yml
docker/msd-dev python3 .github/scripts/shellcheck-tracked.py
docker/msd-dev zizmor --offline --format=github .github/workflows/ .github/actions/
docker/msd-dev python3 .github/scripts/check-jisx0213.py
docker/msd-dev tests/rauc-update/run.sh
docker/msd-dev tests/rauc-backend/run.sh
docker/msd-dev python3 .github/scripts/run-host-tests.py --jobs 2 --output-dir output/host-tests
docker/msd-dev bash -euo pipefail -c '
  for p in test_v200_check.py test_v200_diff_full.py test_v200_diff_hedge_marks.py \
      test_v200_doc_type.py test_v200_hook.py test_v200_lint_output.py test_v200_versions.py; do
    python3 -m unittest discover -s vendor/yomiyasu/tests -p "$p"
  done
  python3 -m unittest discover -s vendor/yomiyasu/tests -p "test_v361*.py"
'
BR2_DL_DIR=$PWD/dl BR2_CCACHE_DIR=$PWD/.ccache CCACHE_MAXSIZE=3G \
  docker/msd-dev bash -c 'make -C vendor/buildroot BR2_EXTERNAL=/work O=/work/output msd_cardputerzero_defconfig && make -C output -j$(nproc)'
BR2_DL_DIR=$PWD/dl docker/msd-dev make -C output legal-info
docker/msd-dev python3 .github/scripts/legal-info-supplement.py --output output
docker/msd-dev bash -c 'make -s -C output printvars'
REPO=$PWD
KCFG=$(mktemp -d)
cd "$KCFG"
for spec in old:ffa063910ce57d4d61d31097eb8e5bf2439d336c new:ba32401d1a428be5a16e4900d03ec8334f8e5a42; do
  name=${spec%%:*}; sha=${spec#*:}
  curl -fL -o "$name.tar.gz" "https://github.com/raspberrypi/linux/archive/$sha.tar.gz"
  mkdir "$name" "build-$name"
  tar -xzf "$name.tar.gz" -C "$name" --strip-components=1
  make -C "$name" O="$KCFG/build-$name" ARCH=arm64 HOSTCC=gcc bcm2711_defconfig
  "$REPO/vendor/buildroot/support/kconfig/merge_config.sh" -m -O "$KCFG/build-$name" \
    "$KCFG/build-$name/.config" "$REPO/board/cardputerzero/linux.fragment"
  make -C "$name" O="$KCFG/build-$name" ARCH=arm64 HOSTCC=gcc olddefconfig
done
cmp "$KCFG/build-old/.config" "$KCFG/build-new/.config"
cd "$REPO"
GITHUB_SHA=$(git rev-parse HEAD) docker/msd-dev bash -euo pipefail -c '
  board/cardputerzero/tools/check-kernel-fragment.sh \
    board/cardputerzero/linux.fragment output/build/linux-custom/.config
  make -s -C output show-info > output/images/buildroot-show-info.json
  python3 vendor/buildroot/utils/generate-cyclonedx \
    --in-file output/images/buildroot-show-info.json \
    --project-name msd-linux \
    --project-version "$GITHUB_SHA" \
    > output/images/sbom.cdx.json
  python3 .github/scripts/set-kernel-version.py output/images/sbom.cdx.json \
    --kernel-makefile output/build/linux-custom/Makefile \
    --show-info output/images/buildroot-show-info.json \
    --project-version "$GITHUB_SHA"
'
KHC_TAG=v0.6.17.1 KHC_COMMIT=afc376f2a935994793343cfeb05953583cc30191 \
  docker/msd-dev bash -euo pipefail -c '
  checker_dir=/tmp/kernel-hardening-checker
  git clone --depth 1 --branch "$KHC_TAG" \
    https://github.com/a13xp0p0v/kernel-hardening-checker "$checker_dir"
  test "$(git -C "$checker_dir" rev-parse HEAD)" = "$KHC_COMMIT"
  for slot in a b; do
    "$checker_dir/bin/kernel-hardening-checker" \
      -c output/build/linux-custom/.config \
      -l "board/cardputerzero/cmdline_rootfs_${slot}.txt" \
      -m json > "output/images/kernel-hardening-${slot}.json"
  done
'
python3 .github/scripts/check-kernel-hardening.py \
  .github/kernel-hardening-baseline.json \
  output/images/kernel-hardening-a.json output/images/kernel-hardening-b.json
docker/msd-dev python3 board/cardputerzero/tools/bench/no-bluetooth-qemu.py \
  --build /work/output --out /work/output/t79-qemu-a --slot A
docker/msd-dev python3 board/cardputerzero/tools/bench/no-bluetooth-qemu.py \
  --build /work/output --out /work/output/t79-qemu-b --slot B
```

QEMUの詳細な起動条件は既存の `no-bluetooth-qemu.py` に従う。QEMU用にbluetooth nodeを追加で無効化せず、製品DTBでnodeが無効であること、モジュール不在、A/Bの初回・回復・再起動、旧password拒否、アイドル60秒と書き込み対照を確認する。ログは大きいためリポジトリへ入れず、再現条件とSHA-256を記録する。

カーネル設定の比較は、上流defconfigへ製品fragmentをmergeし、`olddefconfig` で正規化した全8,641行を対象にする。Buildrootのfixupは両固定点で同じ入力へ同じ規則を適用するため、merge済みの正規化結果が同じなら最終入力が変わらないと判断する。製品buildの `.config` でもfragmentの要求を別途照合する。

## 計測器の検証

QEMUの書き込み計測は、既存runnerが出すアイドル増分と書き込み対照を使う。対照で増分が出て、アイドルで0になることを確認する。今回の結果が両方とも0または両方とも同じ正の値だけの場合は、計測器の故障として扱い、成功としない。

## 結果

local検証は完了した。生の値は[生CSV](2026-12-26-dependency-refresh.csv)に記録した。

| 項目 | 結果 |
|---|---|
| pins、shellcheck、actionlint、zizmor、文書link、文書サイズ、release台帳、JIS X 0213 | すべて終了値0。全tracked fileのJIS X 0213 scanはerrors=0、既存の警告9件、1,995 file |
| host test | 19 suiteすべて終了値0 |
| yomiyasu | v3.6.1で追加された168件と、変更されたv2.0.0系test fileの364件が成功 |
| カーネル入力 | tarballのSHA-256は固定値と一致した |
| 正規化したカーネル設定 | 旧固定点と新固定点で8,641行がbyte-identicalだった |
| 製品buildのカーネル設定 | baselineと8,661行がbyte-identicalだった。SHA-256は `0587ae33a3405deb3bf688127b0e2b027cc526799d95dcb77eaf49c3100f3be2`、`CONFIG_BATTERY_SBS` は無効だった |
| libffi生成物 | Buildrootのstrip条件を適用した写しがbaselineとbyte-identicalだった。SHA-256は `47854ea1cff5fb6d0995d481612fa10493ee144dcf70e51fbc530020a3dc6d89`。依存libraryは `libc.so.6` と `ld-linux-aarch64.so.1` で変わらなかった |
| host-mtools | 構築済みbinaryは `4.0.50` を報告した |
| M5の製品入力 | CardputerZero用のmodule、firmware、keymap、DTBO入力に差分はなかった |

構築は終了値0で完了し、SD imageは1,241,513,984バイトでbaselineと同じサイズだった。slot A/Bへ入るrootfs.squashfsはともに26,681,344バイトで同一だった。圧縮済みkernelとrootfsのraw hashはbuild時刻・host名・署名鍵を含むため更新差分とは扱わない。最終カーネル `.config` はbaselineとbyte-identicalで、2個のDTBもbaselineとbyte-identicalだった。

rootfsは2,245件を展開して比較した。カーネルmoduleはxzを展開して署名を外し、BusyBox・OpenSSL・libnftablesに入るbuild時刻だけをmaskし、buildごとの `etc/issue`、`usr/lib/os-release`、`usr/lib/msd/version`、開発用RAUC CA証明書を除くと、残り2,241件に差分はなかった。正規化manifestのSHA-256は `b753aecc074a104846449b464daa413ea6176db8d9b9d251d48a5f51ac46bcd7`。squashfsのmetadata比較でも、moduleの圧縮sizeを除く1,554件はbaselineと一致した。boot partitionはA/Bとも396 fileで同一であり、圧縮kernelを除く395 fileのmanifestも一致した。

legal-infoは終了値0、ERROR 0件、WARNING 4件でbaselineと同じ数だった。target manifestの差分はlinuxとm5stack-cardputerzeroだけ、host manifestの差分はBuildrootのdescribe metadataとmtools 4.0.50だけだった。linux・M5・mtoolsのlicense file hashは変わらなかった。supplementはbaselineと同じく26 component・48 verified license fileで、24 source archive・patch・Bootlin builder treeは収集外だった。tar内のhardlinkを実体へ解決して比較すると、追加・削除はkernel・M5・mtools・Buildrootの版変更とlibffi patchだけで、変更fileはmanifest・buildroot.config・libffi series・hash metadataだけだった。hardlinkの実体がtarget側とhost側のどちらへ置かれるかはtarへ入る順序で変わるため、配置差は回帰と扱わない。構築したRAUCで44件のPKI testが通り、module依存index検査も終了値0だった。

baselineのSD imageは1,241,513,984バイト、slot A/Bのrootfs.squashfsはともに26,677,076バイトで同一だった。baselineのKHCはslot A/Bとも271項目中186 pass・85 fail、baselineのVEXはexploitable 148、in_triage 2、resolved 16,668、resolved_with_pedigree 6だった。candidateのKHCとSBOM component差分は期待した5 entryだけだった。local SBOMのproject versionは構築時commit `88adb75` を使うため、最終revisionのmetadataはCI artifactで確認する。

QEMU 11.1.3の深い起動benchはslot A/Bとも終了値0だった。初回・回復・再起動の秒数はAが380・64・108、Bが379・65・108だったが、2本を並行して動かしたため性能比較には使わない。bluetooth nodeの無効化とモジュール不在を確認し、アイドル60秒の書き込み増分は両slotで `[0, 0, 0, 0]`、1 MiBの書き込み対照は `[856, 0, 0, 856]` セクターだった。対照が正でアイドルが0なので、計測器の検証条件も満たした。image layoutは7 partitionの開始位置とp7のzero bytes検査に通り、kernel fragmentとimage tool version検査も終了値0だった。

## 捨てた試行と経緯

VMに更新前の製品binaryは残っていなかった。再計測はできないため、基準commitの成功したCI run `51332654855` からartifactを取得し、生成物・SBOM・legal-info・kernel hardeningのbefore値に使う。artifactにない実機項目や、artifact自体の再現性検査はbaselineとしない。

RAUCの初期host testで、DNS信頼点を保存する条件が失敗した。原因は依存更新ではなく、このVMで `board/cardputerzero/rootfs-overlay/etc/unbound/root.key` のmodeが664になっていたことだった。anchorはgroup/otherの書き込みを拒否する。modeを644へ直し、試験器と生成物を変えずに再実行した。再実行は通り、この失敗は製品回帰の証拠としない。

loadの高い構築中に全tracked fileのJIS X 0213 scanを始めた試行は、長時間終わらなかったため中断した。完了していないため成功とは扱わない。変更fileだけのscanと、中断後にやり直した全件scanは成功した。全件scanの警告9件は既存の第3・第4水準漢字の確認候補だった。

yomiyasuの全unittestは、静的に数えたtest functionで3,077件あり、構築と並行したままでは検証全体の完了を遅らせるため中断した。623件まで失敗0件だったが、完了していないため成功とは扱わない。代わりに、v3.6.1で追加された168件と、同じcommitで変更されたv2.0.0系test fileの364件を実行対象にする。

最初のlegal-infoでは、M5 upstream repositoryのnested submoduleがVMで初期化済みだったため、`examples/` 配下の未使用sourceまでsource tarへ入り、M5のtarが約15 MiBから約152 MiBへ増えた。これは依存更新ではなくlocal checkoutの状態差だった。nested submoduleはcleanであることを確認してdeinitし、legal-infoを消して作り直した。製品が使うCardputerZero module、生成rootfs、SBOMには到達しない。

## 結論

事前に決めたlocal採否基準は満たした。Buildroot `d315b345`、Raspberry Pi Linux `ba32401`、M5 overlay `2803b5d`、yomiyasu v3.6.1を採用できる。`CONFIG_BATTERY_SBS` は無効のまま、最終カーネル設定と正規化rootfsの実質内容はbaselineと一致した。host-mtoolsは4.0.50へ進み、legal-info・SBOM・KHC・RAUC host test・QEMU A/Bで更新差分以外の変化を検出しなかった。

このlocal検証は `88adb75` の生成物に対するものである。後続commitは文書だけだが、commitと時刻を埋め込む製品binaryは変わるため、最終revisionそのもののbuild・QEMU smoke・SBOM/VEX gateはPRのCI結果を最終証拠とする。QEMUの結果は実機受け入れの証拠にしない。

## 未確認の点

QEMUは実機起動、LCD・キーボード・GPIO・I2C、電池ゲージ、実Wi-Fi、物理SDカードのFTL・電源断、firmware tryboot、Standard/Lite実機受け入れの証拠にはしない。

## ログ

QEMUと検証のログは `output/` 配下の実行時artifactに残し、リポジトリへはコミットしない。再現条件はこの文書の手順、生の値はCSV、ログのSHA-256はCSVの `qemu-log` と `verification-log` 行に記録した。最終revisionのQEMU serial logとSBOM/VEX artifactはPRのCI artifactを参照する。
