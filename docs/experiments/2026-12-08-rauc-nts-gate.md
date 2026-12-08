# HTTPS更新のNTS同期gate

- 状態: host・製品build・QEMU Aのgateと非root偽造拒否を確認。HTTPS install完了・実機は未確認
- 日付: 2026-12-08
- 基準: main `6bc00ca`。PR #361のmerge後。
- 関連: [更新入口](../design/rauc-update-entry.md)、[時刻設計](../design/time-sync.md)

## 目的と採否の基準

HTTPS更新だけにntpdのsys同期を要求する。local bundleは変更しない。
未同期・状態欠損・記録秒との差が3を超えた状態・非root偽造では、通信前に英日表示と終了75で拒否する。
秒未満を切り捨てるため、公開後の鮮度上限は4秒未満となる。
leap 0/1/2、stratum 1〜15、選択NTS peerの成立を受け入れ、kernel同期は追加条件にしない。
RAM fileはrootが作り、ntpdが継承FDへ毎秒129 byteを書いて128 byteのfileを更新する。新しい権限・永続状態は加えない。

## 条件と手順

| 項目 | 値 |
|---|---|
| 基準commit | `6bc00ca40e5293e5a1aebdf3b13fd8fc127c50be` |
| host | Ubuntu 26.04.1、GCC 15.2.0、Python 3.14 |
| 開発image | `sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743` |
| 製品toolchain | Buildroot 2026.11、Bootlin 2026.08-1 GCC 15.3.0、Linux 6.18.64 |
| QEMU | 開発image内の11.1.3、raspi3ap、512 MiB、TCG、slirpのIPv4/IPv6を明示 |
| 出力先 | `output/r04-build`をwarm利用。NTPsecはdirclean、msd-timeはrebuild |
| 比較対象 | 同期前後と停止中の状態。性能比較・実機の代用にはしない |

hostでは公開器と読取器を同じfixtureで動かし、root metadataの正の対照はfstatの写しで作る。
実際の非root所有fileに対する拒否は、差替えのない読取器でも検査する。
各条件1回の機能試験で、性能の統計には使わない。偽造だけは計測器の不備を修正して補測する。
製品は既存の`O=output/r04-build`をwarm buildし、NTPsecだけ再展開・patch適用する。
QEMU AではRTC不在で待機する間の拒否と、実際のNTS同期後の通過を調べる。
公開HTTPS bundleのinstallまで扱えない場合は、gate通過と通信・install完了を分けて記録する。

```sh
sh tests/rauc-update/run.sh
python3 tests/msd-time/run.py
docker/msd-dev make -C output/r04-build msd-ntpsec-dirclean
docker/msd-dev make -C output/r04-build msd-time-rebuild
docker/msd-dev make -C output/r04-build -j2
docker/msd-dev python3 tests/rauc-update/nts-qemu.py --build output/r04-build \
  --out output/rauc-nts-gate/qemu-A-01 --slot A --fresh-only
docker/msd-dev python3 tests/rauc-update/nts-qemu.py --build output/r04-build \
  --out output/rauc-nts-gate/qemu-A-forgery-02 --slot A --fresh-only --forgery-only
```

transportの7条件は既存の`output-rauc-tls-host/host/bin/rauc`を使い、container内UID/GID 1000で実行した。
rootless Dockerのwrapperはcontainer内root・capabilityなしになるため、この試験だけは次の条件にする。

```sh
docker run --rm --user 1000:1000 --env HOME=/tmp \
  --env MSD_RAUC_NETWORK_HOST=/work/output-rauc-tls-host/host/bin/rauc \
  --env MSD_RAUC_HOST_DIR=/work/output-rauc-tls-host/host \
  --volume "$PWD:/work" --workdir /work --security-opt no-new-privileges \
  --cap-drop ALL --entrypoint python3 msd-dev:local tests/rauc-update/transport.py TransportTests
```

## 結果

| 条件 | 生の値 | 判定 |
|---|---|---|
| stateと入口のhost試験 | 4 test成功。同期成立・leap 1/2を許可し、16種類の欠損・不正・未同期を拒否 | 正負の対照を確認 |
| 既存RAUC host suite | lifecycle 8、入口とfixture 46、size 2、QEMU計測器59、matrix 16、transport policy 3が成功。入口とfixtureの2件はskip | skipは下記に分離 |
| 追加transport | 7 test成功 | 実HTTP/TLSの負の対照も確認 |
| NTS host | 本体14、query 9、archive 5、trace 3、集計6が成功 | optionは150行、欠落・余分0 |
| 製品warm build | 終了0、SquashFSは前回NTS生成物から+4096 byte | source・target・imageを照合 |
| A01 同期前 | HTTPS入口の終了75、英日message、RAUCのwork directory未作成 | 通信前に拒否 |
| A01 同期後 | leap 0、stratum 2、peer 20460、NTS-KE good 4 / bad 0、kernel STA_UNSYNC 1 | kernelを条件にせずsys同期で通過 |
| A01 HTTPS | 署名検証段へ進み、実HTTPSのHTTP 404、終了1 | gate通過と通信開始を確認。install完了ではない |
| A01 鮮度 | ntpdをSTOPして5秒後に読取器が拒否、CONT後に再許可 | 失効と復帰を確認 |
| A01 所有権 | root 0、mode 0644、size 128 | 実ntpdの継承FDから公開 |
| A01 全phase | 終了0、923秒。全SDと対象partitionのwrite回数・sector増分0 | rootfsはRO、資格情報は従来値 |
| A02 偽造だけの補測 | UID 1000を実測し、書込みはPermission denied・終了73。phase終了0、571秒、write増分0 | 偽造拒否を確認 |

A02は同期を待たず偽造だけを再検査する。result.jsonのsynchronized欄のfalseは同期試験を省いた値であり、同期不成立の実測とは混ぜない。

NTP状態照会は同期loop終了後の`NTP_MONOTONIC=897`、`ss_uptime=320`であり、同期が成立した正確な時刻ではない。
ntpdのUID/GIDは204、CapEffは`0000000002000400`、ambient 0、NoNewPrivs 1、seccomp 2を確認した。
HTTPSへの通信を開始した時もkernelは未同期だった。これは[sysとkernelを分ける条件](../design/time-sync.md)の正の対照になる。

元のNTS harnessには公開HTTPSでinstallを完了する署名済みbundleのfixtureがない。
今回は存在しない明示tagのassetを使い、同期後のRAUCによるTLS接続・HTTP応答までを確認した。
成功bundleによるinactive slotへの書込み・trying・再起動は測っていない。

## 失敗と未成立の試行

- A01の偽造試験は`/bin/sh is already running`でcommandが起動せず、終了非0を誤って書込み拒否と扱っていた。
  この項目だけを受入れ証拠から除外する。PID fileによる起動対象の限定、UID 1000、専用の終了73を必須に直した。
  A02では実際にUID 1000のcommandが起動し、書込み拒否後に終了73を確認した。
- host transportの最初の実行は`setgroups failed`で7 test中12 assertionが失敗した。
  container内root・capabilityなしの条件でRAUCが権限降格へ進んだためで、入口・ntpdには到達していない。
  container内を非rootにし、同じbinary・同じ7条件が成功した。capabilityの追加・製品変更はしていない。
- 最初のhost suiteではmtoolsとraw loopの試験がskipだった。mtoolsの1件は開発image内で補い成功した。
  host kernelのraw loop resource試験は未実施のままとする。
- option checkerの引数不足・help file名の誤り、FAT fixtureのclass名誤りを生logに残した。
  正しい引数でそれぞれ150 option照合と1 testを実行し成功した。製品の失敗件数には混ぜない。

## 未確認の点

LCDの視覚表示、RX8130、実SDのFTL write・実機電断は未確認。QEMU Bと再起動の再試験は今回の対象外。
検査後の通信中までNTS同期の継続を保証するものではない。root・ntpd自体の侵害はこのgateの検証範囲外とする。

## 証拠

raw、PCAP、source snapshotと各memberのmanifestを[archive](2026-12-08-rauc-nts-gate-evidence.tar.gz)へ保存した。
[SHA-256](2026-12-08-rauc-nts-gate-evidence.tar.gz.sha256)は次の値で、94資料fileを再読してmanifestと照合した。

```text
ce7e0cdf54b9bc03c9ab8617fc3949ee082b001538058125b9ecfdf3dde42dc5
```

QEMU resultのrunner_sha256は基礎となる`tests/msd-time/qemu.py`を指す。追加wrapperもsource snapshotで保存する。
追加sourceの元pathは`raw/baseline/source-index.json`に記録し、選別用の`.conf`拡張子で保存した。
CSVの34行をhostのtest数・QEMUの値と照合した。実行失敗・無効な偽造試験も行を残し、成功件数には足さない。
archiveの再生成は同じraw directoryとsource snapshotを用意して、既存の`tests/msd-time/archive.py`の`create`関数で行う。

```sh
python3 - <<'PY'
import importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location('nts_archive', 'tests/msd-time/archive.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.create(Path('output/rauc-nts-gate'), Path('output/rauc-nts-gate/recreated-evidence.tar.gz'))
PY
```

圧縮時刻を含むため再生成したarchive自体のhashは一致しない。各入力の一致はmanifestのmember hashで確認する。
