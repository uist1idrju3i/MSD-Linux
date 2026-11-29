# RAUCのBuildroot統合と非常駐の確認

[実験一覧](README.md) / [RAUC導入契約](../design/rauc-update-contract.md) /
[option採否](../research/component-options/rauc.md)

## 目的と事前の採否基準

契約②だけを実装し、現行msd-updateを維持したままRAUC 1.15.2とhost-raucをbuildする。
backend、PKI、実証明書、配信UI、既存writerの置換は対象外である。
Mesonの全18 optionを採否表と照合し、targetのservice=false、create=false、
network=true、streaming=true、json=enabled、pkcs11_engine=falseと、
hostのcreate=true・service/network/streaming=false・json=enabled・pkcs11_engine=falseを要求する。
kernelのloop、device mapper、verity、SquashFS、SHA256、NBDと、streaming用nobodyのuidを最終生成物で照合する。

mainと変更後のimage・rootfsの絶対サイズと差、依存、legal-infoとSBOMを保存する。
これらは構築可否と静的な容量の確認を各1回行うもので、build時間・起動性能の優劣は結論にしない。
QEMUは本作業では常に1本ずつ実行する。boot-test、A/B、GPIO6 smokeとmsd-updateのhost回帰を要求する。
RAUCのversion、RO設定の読取り、常駐processとinit呼出しがないことも確認する。

idleはRAUCを起動しない通常状態を2区間観測し、block書込みの差0を要求する。
同じ計測器に試験専用の明示writeを与え、差が正になることを先に確認する。
他のprocessのwriteをRAUCへ帰属させず、非zeroの場合は時点・source・processを調べる。
署名失敗時の全partition write 0、install、adaptive、実電断の受入を代用しない。

## 固定した条件

- 基準mainは`3777cd895adbe06cc8215fb8808a73b25eab6938`。
- Buildrootは`bbbdab36565d4941b6b0449a0eedb5aac8a10c2e`、RAUC sourceはv1.15.2。
- 開発imageは専用tag `msd-dev:work-rauc`、IDは
  `sha256:3e45df0ab536bf9e143510609d4da48b15a3210d574947bf779f0f1c32f84a9b`。
  QEMU 11.1.3のbinary SHA-256は`82248f8b0b31dcdc63d59c3f21b1f57a74e3f57346c582d740d33c0e8edcef04`。
  target GCCは14.3.0、host GCCは14.2.0、genimageは20、SquashFS toolsは4.7.5、kernelは6.18.64-v8。
- mainはfreshな`O=output-main`、変更後は別のfreshな`O=output`を使う。
  clone内のdownload cacheとccacheは共有するが、出力treeは共有しない。
  ccache上限は2 GiB、build並列数は2とする。cache状態の差をbuild時間比較に使わない。
- mainの製品sourceを途中で変えないため、変更後の公開symbolだけを設定した作業用defconfigを
  `output/rauc-preview.defconfig`に置き、別の`O=output`でstock依存だけを先行buildする。
  この段階ではRAUC本体、kernel、rootfsの最終化を行わない。
  依存完了後は`output/rauc-source`のdetached worktreeで製品4 fileだけを変更し、
  同じ依存設定のまま本体とimageをbuildする。main側のtracked fileとHEADは変えない。
  `BR2_EXTERNAL`はこの作業用source、`O=output`、DLと2 GiB cacheは共通とする。
  main完了後に製品4 fileを主worktreeへ反映し、hashを照合する。
  二つのbuildが重なる間も、各makeの並列数は2である。
- 両側とも既存のdevelopment署名経路を使う。buildが生成する鍵と時刻の差を含む静的な観測差であり、
  RAUC単独のbyte数とは断定しない。imageには公開鍵だけを入れ、秘密鍵を証拠へ収録しない。
- 試行12のclone・image・出力には触れない。専用cloneと専用imageの追加使用を30 GB以内に抑える。
- 利用者の承認により試行12の1本と本作業の1本は並行できる。本作業のQEMUは直列とした。
  host上でQEMU 2 processを観測した記録をrawに残す。途中には1 processの時点もある。
  競合負荷を一定にしていないため、経過秒はbaseline品質の性能値ではない。

## 結果

### buildと容量

両側のfull buildは終了値0でpost-imageまで完了した。7 partitionの8192 sector境界と
p7の536,870,912 byteを検査した。製品4 fileはbuild用sourceとprimaryのbyte一致を照合した。
kernelの正規化した6,845 symbolには差がなく、NBDは両側ともmoduleだった。
②のfragmentでは`CONFIG_BLK_DEV_NBD=m`を明示し、上流defconfigへの暗黙依存をなくした。
MD、DM、loop、DM_VERITY、SquashFS、SHA256はすべてyである。

| 対象 | main（byte） | ②（byte） | 差（byte） |
|---|---:|---:|---:|
| Image | 19,286,528 | 19,286,528 | 0 |
| rootfs.squashfs | 24,047,616 | 26,660,864 | +2,613,248 |
| sdcard.imgの論理長 | 1,241,513,984 | 1,241,513,984 | 0 |
| target通常fileの長さ合計 | 45,694,304 | 53,300,684 | +7,606,380 |

Imageは長さと設定が同じでもhashは異なる。埋込みのbuild host名にも差がある。
開発用署名鍵等の差を含む1 buildずつの観測であり、完全再現buildやRAUC単体の容量差とは扱わない。
slotとSD imageの論理長を変えず、2枚のrootfs payloadが大きくなった。

### Mesonと依存

`rauc-buildroot.py options`でtarget/hostの最終`intro-buildoptions.json`を読み、
採否CSVの全18項目と未知のproject optionがないことを照合した。両側とも一致した。
targetはservice/create=false、network/streaming=true、json=enabled。
hostはcreate=true、service/network/streaming=false、json=enabled。
gpt/composefs=disabled、pkcs11_engine=false、streaming_user=nobody、配置5項目は空文字、
htmldocs/manpages/tests/fuzzing=falseは共通である。生の値はCSVとJSONに残す。

| 区分 | 最終依存と選択されたtool |
|---|---|
| target RAUCのbuild/link | libglib2、openssl、libcurl、libnl、json-glib。toolchain/skeletonとhost-ccache/meson/pkgconfも含む |
| targetの選択効果 | SquashFS tool、OpenSSL libcryptoとENGINE。ENGINEはMesonのpkcs11_engine=falseとは別 |
| host-rauc | host-json-glib、host-pkgconf、host-openssl、host-libglib2、host-squashfs。host-ccache/meson/skeletonも含む |

新たなshow-info entryは12件で、target側はrauc 1.15.2、json-glib 1.10.8、libcurl 8.23.0、
libffi 3.8.0、libglib2 2.88.4、libnl 3.12.0、pcre2 10.49、squashfs 4.7.5。
host側はhost-rauc、host-json-glib、host-libglib2、host-pcre2である。
Buildrootのgitlinkと各recipeの版は変更せず、pin済みのpackageを新たに選択した。
OpenSSLのENGINEはmainのnからyになったが、RAUCのPKCS#11 ENGINE利用は無効にした。
D-Bus package/RAUC_DBUSは無効で、常駐serviceは登録しない。
受動的な`usr/share/dbus-1/interfaces/de.pengutronix.rauc.Installer.xml`は上流から配置されるが、
activation用service fileやD-Bus daemonは導入しない。
標準TLS CA storeの`BR2_PACKAGE_CA_CERTIFICATES`は両側ともnである。
HTTPS実通信・TLS trust storeの受入は⑤に残し、TLS検証を無効化する変更は加えていない。

### licenseとSBOM

RAUC source archiveのSHA-256は`127a24cde208c65b837ae978c695a00730f1094ee8b6c7d48cf58ef846eae340`、
COPYINGは`20e50fe7aae3e56378ebf0417d9de904f55a0e61e4df315333e632a4d3555d95`でrecipeのhashと一致した。
recipe表記はLGPL-2.1、上流Mesonの表記はLGPL-2.1-or-laterである。
RAUC 1.15.2のCHANGESと既存の全option調査を照合し、packageの版を進める変更はしていない。
新依存のlicenseはlegal-infoのtarget/host manifestで別々に保存した。

両側でlegal-info、補完script、show-info、CycloneDX生成とkernel版補正が終了値0。
SBOM componentは82から94になった。kernelのCPEを6.18.64へ補正した。
両側にBuildroot source未保存、Bootlinのlicense定義欠損の警告がある。
補完後も23 source archive、patch、Bootlin builder tree、Linux headers 5.4.296のlicenseが未回収である。
firmware等のunknown表記も残り、完全な再配布source一式がそろったとは扱わない。
NVD/VEXの再走査は本作業では行っておらず、SBOM生成をCVE 0の証拠とはしない。

### RAUCとidle計測器

第3試行はfreshから起動し、guestの`rauc --version`で`rauc 1.15.2`を確認した。
`nobody`はuid/gidとも65534で、`modprobe nbd`も成功した。
`system.conf`はRO rootにあり、`/etc/rauc/system.conf`と`/run/rauc/system.conf`は存在しない。
CAとbackendの実体、`/data/rauc`、RAUC processは検査の前後とも存在しなかった。
`rauc -d info /run/msd-rauc-missing.raucb`は既定探索でRO設定を読み、
欠損bundleを示して終了値1となった。署名検証やinstallの成功を示す試験ではない。

計測器の対照はSD上のBtrfsである`/data`へ次のcommandを実行した。

```sh
dd if=/dev/zero of=/data/.rauc-idle-meter-control bs=4096 count=16 oflag=direct conv=fsync &&
sync && sleep 3 && rm /data/.rauc-idle-meter-control && sync && sleep 3
```

QMPの`query-blockstats`全entry、`query-named-block-nodes`と
`query-blockstats`の`query-nodes=true`の応答を前後ともJSONへ保存した。
SD imageのfilenameで一致したnodeはfileの`#block049`とrawの`#block107`であり、
後者はqdev `/machine/unattached/device[0]`に接続されていた。
両nodeの`wr_bytes`差はdirect write後も0だった。一方、guestのSD全体の書込み差は602,112 byteとなった。
page cacheだけに留まったwriteや、`sd0`という名前の思い込みだけでは、この0を説明できない。
この条件のQMP counterは採用しない。

[S03の既存記録](2026-10-19-s03-data-ext4-writes.md)にも同じ制約があり、
`fs-compare-v2/fs-compare-guest`もguest block statを使っている。
そのfield 7に512を掛ける方式を再利用した。今回はp7だけでなく、SD全体の`mmcblk0/stat`を測った。
この計測器でもう一度同じ対照を実行し、差602,112 byteを確認してからidleを2窓測った。
両窓とも60秒待機し、前後は40,779,776 byteで変わらず、増分は0だった。
対照の値はfileの64 KiBだけでなく、Btrfsのdata・metadataと削除を含むSD block layerの量である。
dirty bitmapは使っていない。実SDのFTL/NAND writeや、install・statusの無書込みを保証しない。
第3試行のQMP quit・reap・終了値0を確認し、fallbackはなかった。

#### statusとinfoの違い：PR #317のsource照合

RAUC 1.15.2の[command表](https://github.com/rauc/rauc/blob/v1.15.2/src/main.c#L2838)では
infoはAUTO、statusはREQUIREDである。`main.c`のcommand dispatchはこのmodeをcontextへ渡す。
service有効時にはstatusをNONEへ変える分岐もあるが、今回のservice=falseでは通らない。
`--conf`を省いても、statusは既定探索で配置済みのRO設定を読む。
[context設定](https://github.com/rauc/rauc/blob/v1.15.2/src/context.c#L444)はREQUIREDなら
`r_context_configure_target()`へ進み、同関数の先頭で`g_mkdir_with_parents(data_directory, 0700)`を呼ぶ。
したがって、書込み可能な`/data`に`/data/rauc`がない状態で`rauc status`を明示実行すると、
status処理より前にdirectoryを作成する。後続で失敗しても作成は残る。
infoのAUTOではこのtarget設定を飛ばすため、今回のinfo検査と区別する。

これはsourceの到達経路を確認した結果であり、statusのQEMU再実行や書込み量の追加測定はしていない。
上のidle 2窓にはstatusの実行を含めていない。通常bootからの自動実行も追加していない。
③でstatusの呼出し方と`data-directory`の扱いを決める。②では製品設定を変えない。

### A/BとGPIO6の回帰

| 試行 | fresh ready（秒） | ready restart（秒） | 結果 |
|---|---:|---:|---|
| A：qemu-boot-a-01 | 413 | 45 | 成功、rootはp5 |
| B：qemu-boot-b-01 | 419 | 48 | 成功、rootはp6 |
| GPIO6：qemu-gpio6-03 | 406 | 48 | 成功、実際の`/data`がro、write拒否 |

各2起動の計6起動でQMP quit・終了値0・reapを確認し、fallbackはなかった。
GPIO6は合成DTBにdeviceがある状態でdriverがprobeし、実際のGPIO6操作による通知と
SysRq U要求後に`MSD_POWERFAIL_DATA_STATUS=0`を確認した。
第1試行で欠けていたDT overlayを既存wrapperが供給したもので、製品や検査の判定条件は緩めていない。
full host runnerは最終sourceで17 suiteがすべてpassedとなり、新しいRAUC suiteは29 testが成功した。
既存msd-updateは製品と試験の両方で維持した。実機の電断、LCD、keyboard、firmware trybootは未確認である。

## 再実行とrawの対応

基準mainと候補を別source treeに用意し、各treeで専用開発imageを使う。
通常の候補buildは次の形で再実行できる。main側は同じcommandの`O=`を`output-main`に変える。
build時の作業用worktreeと先行依存buildの扱いは「固定した条件」のとおりで、当時の全logも保存した。

```sh
MSD_DEV_IMAGE=msd-dev:work-rauc docker/msd-dev sh -ec '
make -C vendor/buildroot BR2_EXTERNAL="$PWD" O="$PWD/output" msd_cardputerzero_defconfig
make -C output -j2
make -C output legal-info
make -s --no-print-directory -C output show-info > output/images/buildroot-show-info.json
mkdir -p output/rauc-integration-evidence
python3 board/cardputerzero/tools/bench/rauc-buildroot.py snapshot \
  --build-dir output --output output/rauc-integration-evidence/rauc-snapshot-new.json
python3 board/cardputerzero/tools/bench/rauc-buildroot.py options \
  --build-dir output --output output/rauc-integration-evidence/meson-options-new.json
'
MSD_DEV_IMAGE=msd-dev:work-rauc docker/msd-dev sh -ec '
export QEMU_BOOT_TIMEOUT=1800
QEMU_LOG_DIR=output/rauc-integration-evidence/qemu-boot-a-new board/cardputerzero/qemu/test-boot.sh
QEMU_LOG_DIR=output/rauc-integration-evidence/qemu-boot-b-new board/cardputerzero/qemu/test-ab.sh
QEMU_LOG_DIR=output/rauc-integration-evidence/qemu-gpio6-new board/cardputerzero/qemu/test-powerfail.sh --smoke
python3 board/cardputerzero/tools/bench/rauc-buildroot-qemu.py \
  --output-dir output/rauc-integration-evidence/qemu-rauc-new --idle-seconds 60
'
```

snapshotは`images/{Image,rootfs.squashfs,sdcard.img,buildroot-show-info.json}`、
`target/`と`build/linux-custom/include/config/kernel.release`を読む。
先にfull buildとshow-infoの保存を完了する。imageだけを別directoryへ移しても入力はそろわない。
optionsはtarget/hostの`build/*rauc-*/buildroot-build/meson-info/intro-buildoptions.json`を読む。
mainとの比較では基準commitの別checkoutで同じdefconfig・full build・show-info保存を実行し、
snapshotの出力名を`main-snapshot-new.json`へ替える。RAUCを含まない基準側ではoptionsは実行しない。
既存の出力JSONは上書きしないため、再実行時は未使用の出力名を選ぶ。

rawはarchive内の`evidence/`以下に置いた。
`main-build-01.log`と`rauc-build-01.log`がfull build、`*-snapshot.json`が容量・package、
`kernel-config-diff.json`が最終kernel差分、`meson-options-final.json`が採否照合の結果である。
`build-metadata/`には両側のmanifest・license本文・補完metadata・SBOMと候補の元のMeson JSONを収録した。
`qemu-rauc-01`〜`03`はserial・result・process記録で、最終のQMP全応答とSD counterは第3試行の`result.json`にある。
`qemu-boot-a-01`、`qemu-boot-b-01`、`qemu-gpio6-01`と`qemu-gpio6-03`には各serialとprocess記録がある。
第2のGPIO6呼出しはVM起動前の取消で、`cancelled-gpio6-02.json`に区別した。
`concurrent-load-final.log`は本作業と試行12のQEMU 2 processを観測した記録である。
大きなdisk imageと秘密鍵は収録せず、imageの入力hash・実行後hashと再生成の手順を残した。

証拠は同じrepositoryの`data/rauc-buildroot-experiments`へ保存した。
[固定commitの保存先](https://github.com/uist1idrju3i/MSD-Linux/tree/af6de83a3c43e83fba2919b8b3c815c982f96d66/experiments/2026-11-28-rauc-buildroot)は
`experiments/2026-11-28-rauc-buildroot/`である。
`integration-evidence.tar.gz`は531 member、3,139,708 byteで、SHA-256は
`650e21f11f75307fb26fe5aa74fc5f505f5b32c1f24eeb6f8946b47733690e8b`。
全memberを読み戻し、同梱の`MEMBER_SHA256.json`に記録した長さとhashを照合した。
最終文書と検査記録のarchiveは同じdata branchの後続commitに分ける。

```sh
git fetch origin data/rauc-buildroot-experiments
git show af6de83a3c43e83fba2919b8b3c815c982f96d66:experiments/2026-11-28-rauc-buildroot/integration-evidence.tar.gz > integration-evidence.tar.gz
printf '650e21f11f75307fb26fe5aa74fc5f505f5b32c1f24eeb6f8946b47733690e8b  integration-evidence.tar.gz\n' | sha256sum -c -
mkdir rauc-evidence
tar -xzf integration-evidence.tar.gz -C rauc-evidence
```

### 失敗した試行

- 候補metadata第1試行はcontainer内のuid/path条件が合わず、`.br2-external.mk`のpermissionとvendor版取得で停止した。
  製品sourceは変えず、同じ専用imageでrootとhost pathのbindを明示した第2試行が完了した。両logを保存した。
- QEMU RAUC第1試行はversion、nobodyのuid/gid、NBD、RO設定と予約file欠損、process不在まで成功したが、
  `info`の期待文言が誤っており測定器が停止した。実際は設定の読込み後に終了値1で
  `No such file: /run/msd-rauc-missing.raucb`と表示した。上流`src/main.c`の文言と一致する。
  製品は変えず、測定器の期待値と空・誤pathの回帰試験を直して別directoryでfreshから再実行した。
  原log、結果、disk hashは保持し、第1試行のidleと正常QMP終了を成功には数えない。
- QEMU RAUC第2試行は設定検査を通過したが、旧計測器の`sd0.stats.wr_bytes`が
  明示writeの前後とも0だった。正の対照が失敗したためidle窓を開始せず、無書込みとは判定しなかった。
- GPIO6第1試行はfreshのreadyまで成功し、restartのdata検査後にevent待ちでtimeoutとなった。
  `test-boot.sh --gpio-smoke`を直接呼び、GPIO6 deviceを追加するDT overlayを渡していなかった。
  使用したCM0のDTBには`cardputerzero,powerfail-suo`がなく、driverのprobe・IRQ登録に到達しない。
  既存の`test-powerfail.sh --smoke`はoverlayを合成してから同じboot検査を呼ぶ。
  待機中だった同条件の第2呼出しは起動時に取り消し、正しいwrapperで別試行とする。
  第1試行のprocess記録はSIGTERM fallbackであり、GPIO6成功には数えない。
- 最初の最終文書検査ではCSVのCRLF改行が`git diff --cached --check`で末尾空白と判定された。
  fieldの値は変えずにLFへそろえ、diff検査を取り直した。元の失敗logも残した。
