# wpa_supplicant 2.12.2の更新と受入れ

[生値CSV](2026-12-15-wpa-supplicant-2.12.2.csv) / [入力・生成物とlogのhash](2026-12-15-wpa-supplicant-2.12.2.json) / [変更と採否](../research/dependencies/wpa-supplicant-2.12.2.md)

- 状態: 製品build・host・QEMU確認済み。実機とCVE鮮度は未確認。
- 基準: origin/mainの27f21a4。製品の有線ready時のWi-Fi待機方式は変えない。
- 目的: 2.12から2.12.2への更新でsecurity修正を取り込み、既存のstation機能と書込み制約を維持する。

## 採否の基準と計画

実行前に次の基準を固定する。機能の可否を調べる試験を各1回行い、
性能差や実機の安全性についての統計的な結論には使わない。
全ての失敗・中止した試行もこの記録に追記する。

1. wpa_supplicantをdircleanし、展開・patch処理とローカルpatchのpreflightを通す。
2. 製品imageを生成する。kernel設定とwpaのbuild設定は更新前後で比較する。
3. tests/msd-network/run.pyを通す。
4. QEMUのhwsimでWPA2、SAE、PMF拒否、誤password、保存・復元を確かめる。
   通常動作・loader・idleの親block counter増分は0を要求する。
   保存・削除のprogress中の書込みは別に計測し、終了後40秒は増分0を要求する。
5. legal-infoを生成し、wpa_supplicantのarchive・license hashに不備がなく、
   manifestとSBOMの版が2.12.2であることを確かめる。
6. vendor-updateのboot A/BとRAUC host回帰も確認する。

出力先は既存のoutput-kernel-hardening-productを使うwarm build。
wpaだけはdircleanでcoldにし、他の依存を使い回す。
旧packageのsource・生成設定・成果物hashは削除前に保全する。
試験用hostapdは製品に入れず、既存の固定2.12を対向として維持する。
QEMUの結果は実機・実SD/FTL・物理電源断・無線RFの確認とは扱わない。

## 結果

### 入力と実行環境

製品sourceの基準は`27f21a4f7195d0edf8f01a3abd6ec0dcfbc6f1b7`。build時点はこのcommitにboard overrideとhashを加えた作業treeであり、基準commitだけで2.12.2が作られるという意味ではない。版・hash・生成設定・binaryの対応は同名JSONに保持する。性能比較ではなく、構築と機能の各1回の確認である。

- 固定環境は`docker/msd-dev`。rootless Docker、QEMU 11.1.3、`raspi3ap`、512 MiB、icountなし。
- target compilerはBootlin 2026.08-1のGCC 15.3.0。
- QEMU binaryのSHA-256は`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。`run-qemu`が各serial logへ出したhashを読む。
- kernel Imageは19,257,856 bytes、SHA-256は`be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19`。更新前後で同一。
- kernelの最終`.config`とsupplicantの生成`.config`は更新前後でbyte一致。BE/RRMは有効、EAP/AP/P2P/mesh等は無効を維持する。
- 対向hostapdは試験専用2.12、補助BusyBoxは1.38.0。製品のtargetへ追加しない。hashと試験用rootfsの変更範囲を同名JSONへ記録する。

### dirclean・patch・build

```sh
docker/msd-dev make -C output-kernel-hardening-product wpa_supplicant-dirclean
docker/msd-dev make -C output-kernel-hardening-product wpa_supplicant-patch
docker/msd-dev make -C output-kernel-hardening-product
```

wpa_supplicantのvendor側・board側に既存のsource patchはない。board側のhashをglobal patch directoryから読み、2.12.2 archiveを検証して展開した。他のローカルpatchのpreflightも成功したが、この補助照合の独立logは保存できていない。実際の適用file一覧は生成treeの`.applied_patches_list`から同名JSONへ保存し、wpaのpatch処理logと区別する。

```text
wpa_supplicant-2.12.2.tar.gz: OK (sha256: 69355cba5418b1beefbb0ab1dee8516ad863b19abab942b22535b6cd113012c5)
>>> wpa_supplicant 2.12.2 Extracting
>>> wpa_supplicant 2.12.2 Patching
LOCAL_PATCH_PREFLIGHT=PASS
```

実行logは`output/wpa-2.12.2-dirclean-final.log`、`patch-final.log`、`build-final.log`。同じprefixを省略したfile名は同じoutput内にある。最終buildでimageと署名bundleを生成した。再現buildのbyte一致を検証したという意味ではない。

### host

```text
docker/msd-dev python3 tests/msd-network/run.py
Ran 88 tests in 51.074s
OK

docker/msd-dev tests/check-sbom/run.sh
Ran 11 tests in 0.046s
OK
```

固定版監視には正常版、更新候補、2桁minor、RC除外、空応答、取得失敗、不正/重複override、pinより古いindexを加えた。component-optionsの表は2.12.2から再生成し、network 788、kernel 680、NVRAM 384項目のmissing/extraはいずれも0、112入力のhashを照合した。15件の抽出器回帰も成功した。token集合の一致を不正frameの安全性や電力効果の証拠とはしない。

RAUC入口とbackendの既存host回帰も実行する。network用の明示したhost RAUCがない条件など、元のsuiteがskipする試験は実行済みとしない。個々の出力・skip数は同名JSONへ転記する。

### Wi-FiのQEMU受入れ

```sh
docker/msd-dev python3 tests/msd-network/hwsim_qemu.py \
  --build output-kernel-hardening-product --out output/wpa-2.12.2-hwsim --reusable
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- \
  python3 tests/msd-network/persist_qemu.py --build output-kernel-hardening-product \
  --prepared output/wpa-2.12.2-hwsim --seed output/wpa-2.12.2-hwsim/disk.img \
  --out output/wpa-2.12.2-persist-fakeroot
```

```text
HWSIM_CASE case=wpa2 status=PASS seconds=15
HWSIM_CASE case=wpa2 status=PASS seconds=13
HWSIM_CASE case=wpa2 status=PASS seconds=12
HWSIM_CASE case=sae status=PASS seconds=14
HWSIM_CASE case=wrong status=PASS seconds=34
HWSIM_CASE case=missing status=PASS seconds=69
HWSIM_CASE case=nonpmf status=PASS seconds=20
HWSIM_CASE case=noaddr status=PASS seconds=159
HWSIM_WRITE_CALIBRATION=PASS
HWSIM_IDLE_WRITES=0
HWSIM_PRODUCT_WRITES=0
HWSIM_ALL_PASS=1
HWSIM_QEMU status=0 seconds=1047
```

WPA2の3行は異なるaddress条件を含む機能検査で、同条件の性能反復ではない。nonpmfとwrongのPASSは接続成功ではなく、PMF非対応・誤passwordを拒否すること。missingはAP不在、noaddrは認証後のaddress未取得を検査する。forgetと秘密のauditは各caseにあり、校正の明示writeでcounterが反応することも確認する。

```text
PERSIST_QEMU mode=wpa2 phase=save status=0 seconds=153
PERSIST_QEMU mode=wpa2 phase=restore status=0 seconds=185
PERSIST_QEMU mode=sae phase=save status=0 seconds=150
PERSIST_QEMU mode=sae phase=restore status=0 seconds=180
```

書込みの単位はguest親block counterの512-byte sectors。save/deleteの確認、処理、同期を含む窓を次に分ける。保存を拒否した窓・loaderから自動接続まで・通常動作・各操作の終了後40秒は増分0だった。

| 明示操作 | 窓の前 | 窓の後 | 増分 | 終了後40秒 |
|---|---:|---:|---:|---:|
| WPA2保存 | 872 | 1752 | 880 | 0 |
| SAE保存 | 872 | 1480 | 608 | 0 |
| WPA2削除 | 872 | 1344 | 472 | 0 |
| SAE削除 | 872 | 1344 | 472 | 0 |

保存前のcounter校正が非0に反応し、拒否・idle時は0になることを確認した。全partitionの生counterと校正値はJSONに保持する。明示操作中の書込みと通常動作の0を混ぜず、host側のimage作成もguestの操作counterには数えない。

boot A/Bは通常imageの写しを使う。hwsimと保存試験のtest-only rootfsとは別に、fresh設定・再起動・login・sudo・root slotを確認する。基準側Aと更新側A/Bの結果はCSV/JSONに保持する。並行するQEMUの負荷があり、ready時間の統計的な性能比較は行わない。

| image/slot | freshのready秒 | 設定済みのready秒 | 結果 |
|---|---:|---:|---|
| main基準A | 420 | 54 | PASS |
| 2.12.2 A | 435 | 77 | PASS |
| 2.12.2 B | 455 | 75 | PASS |

通常rootfs.squashfsの容量はmain基準30,068,736 bytesから30,072,832 bytesへ4,096 bytes増えた。同じkernel・製品configで比較し、実験用に展開し直したrootfsの容量ではない。

### legal-infoとSBOM

```sh
docker/msd-dev make -C output-kernel-hardening-product legal-info
docker/msd-dev make -s -C output-kernel-hardening-product show-info
```

show-infoからBuildrootの`utils/generate-cyclonedx`でSBOMを生成し、`.github/scripts/set-kernel-version.py`にkernel Makefile、show-info、基準SHAを渡した。Linuxは6.18.64に正規化した。show-info、target manifest、SBOMはwpa_supplicant 2.12.2。SBOMのCPEも`cpe:2.3:a:w1.fi:wpa_supplicant:2.12.2:-:*:*:*:*:*:*`で、source URLとSHA-256がboard hashに一致する。

更新前後のtarget manifestの差はwpa_supplicant 1行だけで、版、archive名、siteのhttpからhttpsへの変更である。licenseはBSD-3-Clauseを維持し、READMEのhashも一致した。

legal-infoは終了0。ただし全packageの許諾確認が終わったわけではない。基準側と同じ、ローカルpackageのCOPYINGに対するhash不足2件、Buildroot source未保存、BootlinのLICENSE_FILES未定義という警告が残る。wpa_supplicantのarchive/READMEにはhash欠落やERRORがない。これら既存の不足は[配布監査の残件](../research/dependencies/README.md#2026-11-13のlegal-info補足)として維持する。

### CVE監視

新SBOMを既存の`cve-monitor.py cve-check --no-nvd-update --include-resolved`へ渡してVEXを生成した。しかし保存されていた公式NVD snapshotの鮮度が不足し、state生成は次のエラーで終了1となった。

```text
cve-monitor: 監視不能: NVD verified sync or modified meta is older than 24 hours / invalid
```

更新前後の最新情報によるexploitable CVE件数は未判定。古いsnapshotで得たVEXを最新の安全性の証拠にしない。例外・VEXの手書き除外・鮮度制限の緩和は行わない。wpa_supplicantのrelease監視を追加し、advisoryの個別判定とNVD監視を分けた。

## 失敗・訂正・制約

- 最初のpatch処理は2.12の出力だった。overrideの評価とdircleanをやり直し、最終logで2.12.2のhash検証・展開を確認した。最初の出力を更新成功の証拠に使わない。
- 最初の保存試験はrootfs展開で停止した。rootless Dockerのcontainer内UID 0にはcapabilityがなく、unsquashfsがmuromiとwww-dataへのchownに失敗した。環境を確認し、同じ固定imageのBuildroot fakeroot内で再実行した。失敗した`output/wpa-2.12.2-persist`は保全し、再試行は別directoryへ出した。testの拒否条件や製品sourceは変えていない。
- SBOM host試験が出す引数エラーは無効な組合せを拒否する負の試験。最終11件は成功している。
- 実機のRF、brcmfmac/firmwareのoffload、全不正無線frame、実SD/FTL、物理電源断、LCD、電力・性能は未確認。QEMUの終了時間を実機性能へ換算しない。
- PRは作成しない。push後のPR CIや実機確認を、このローカル結果だけで成功扱いしない。
