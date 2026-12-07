# RAUCの署名digest指定patchのhost試験

[実験索引](README.md) / [RAUC option採否](../research/component-options/rauc.md)

## 目的と事前の合格条件

移行①として、固定RAUC 1.15.2に署名用`--signing-digest`を加える。
本番PKI、helper、release-sign、公開CA、製品設定は変えない。
QEMUと製品build、installは行わない。
ML-DSA内部のSHAKE256と、CMS content digestのSHA-512は別の処理である。

合格条件は、次の全項目を満たし、host試験の失敗とskipがともに0であること。

- 使い捨てML-DSA-87 root CAとcodeSigning leafで、`sha512`指定のbundleが生成できる。
- `info`、`extract`が成功し、取り出したpayloadが入力と一致する。CMS SignerInfoはSHA-512。
- P-256の未指定はSHA-256のまま。patch前のhost binaryでも同じ入力の検証が成功する。
- 別CA、payload改ざん、未知・空のdigestを拒否する。署名追加は同じdigestなら成功し、
  不一致・未知・空なら拒否する。明示指定が失敗しても既定digestへ戻さない。
- 通常の署名差替え、P-256の明示SHA-512、detachedのplain formatも検証する。

成立可否は各条件1回で判定する。性能の採否は決めない。
ML-DSAの同じbundleの`info`だけ5回反復し、計測器のA/A確認として中央値・最小・最大を記録する。
時刻・乱数・EC署名値を含むbundle全体のbyte一致は要求しない。

## 条件と再現手順

基準mainは`ee661c7d27392af886367ebb688fdbf40ca63bee`。
Buildrootは`bbbdab36565d4941b6b0449a0eedb5aac8a10c2e`、RAUCは1.15.2、
host OpenSSLは実際のbinaryの表示で3.5.9、mksquashfsは4.7.5。
hostはIntel Xeon D-1531 2.20 GHz、x86_64、Debian 13の固定開発container、
GCCは14.2.0である。container image ID、binaryとpatch・runnerのSHA-256は
[metadata](2026-12-07-rauc-signing-digest-meta.json)と後述の証拠archiveに残した。

前の[ML-DSA成立確認（PR #344）](https://github.com/uist1idrju3i/MSD-Linux/pull/344)で
使った`O=output-mldsa87-host`を再利用した。host依存はwarmのまま、host-raucだけ
`dirclean`で展開・patch・compile・installをやり直した。製品buildは実行していない。
build速度やcold/warmの性能比較はしていない。既存のHTTPS patchも一緒に適用された。
再build前のhost RAUCを退避し、同じOpenSSL libraryでP-256の基準とした。

```sh
# 初めてhost toolsを用意するときだけ。製品のmakeは実行しない。
docker/msd-dev make -C vendor/buildroot BR2_EXTERNAL=/work O=/work/output-mldsa87-host msd_cardputerzero_defconfig
docker/msd-dev make -C output-mldsa87-host -j8 host-rauc

# 今回は、変更前binaryをoutput-signing-digest-baseline/raucへ退避した後に実行。
docker/msd-dev make -C output-mldsa87-host host-rauc-dirclean
docker/msd-dev make -C output-mldsa87-host -j8 host-rauc
docker/msd-dev make -C output-mldsa87-host host-rauc-legal-info
docker/msd-dev tests/rauc-signing-digest/run.sh \
  --host-bin output-mldsa87-host/host/bin \
  --baseline-rauc output-signing-digest-baseline/rauc \
  --work-dir /dev/shm --output-dir output-signing-digest-attempt05 \
  --run-id signing-digest-05
```

初回buildの手順と今回の再buildは別である。既にpatch済みのbinaryを退避しても、
patch前との比較にはならない。変更前binaryがなければ`--baseline-rauc`を省き、
既定SHA-256の検査だけを行う。指定したbinaryがなければ試験は失敗し、skipしない。
出力先は既存なら拒否する。再試行は新しいdirectoryとrun IDを使う。

runnerは32,768 bytesの圧縮しにくい固定payloadを作り、ML-DSA-87とP-256の使い捨てCA、
各2枚のcodeSigning leaf、別のML-DSA-87 CAを発行する。
鍵は`--work-dir`内の一時directoryにだけ置き、試験終了時に消す。
`/dev/shm`はこのcontainerではtmpfsで、RAUCのexclusive access検査を通せる。
`--no-verify`も`--trust-environment`も使わない。CMS解析結果・終了値・経過時間は永続出力先に残す。
署名追加はSignerInfoが2件、両方が同じdigestであることと、OpenSSL CMS検証の成功で判定する。
この検証の`-purpose any`はOpenSSL標準CLIの範囲であり、RAUCのcodesign検証と区別する。
RAUCの既存の単一signer制約を広げる試験・実装ではない。

## 結果

[生CSV](2026-12-07-rauc-signing-digest.csv)は155行、`valid=0`は0行。
負対照の非0終了は期待どおりなので`valid=1`とした。
SHA-512はCMSのcontent digestで、ML-DSAの内部SHAKE256やHashML-DSAの指定ではない。
signed attributesを保ち、`CMS_NOATTR`は使っていない。

| 条件 | 結果 |
|---|---|
| ML-DSA-87、`--signing-digest=sha512` | bundle、codesignを要求したinfoとextractが成功。抽出payload一致、CMS SHA-512 |
| P-256、digest未指定 | patch前後ともbundle・info・extract成功、CMS SHA-256 |
| P-256、明示SHA-512 | verityとdetached plainの両formatで生成・info・extract成功 |
| 別CA | info・extractが署名検証で拒否 |
| payloadの1 bit改ざん | extractが`bundle payload is corrupted`で拒否 |
| CMS署名の1 bit改ざん | info・extractが署名検証で拒否 |
| 未知・空digest | 通常署名と署名追加の両方で拒否、出力bundleなし |
| 既知だがEC署名に使えない`shake128` | 署名生成で拒否、既定へのfallbackなし |
| ML-DSA-87へのSHA-512署名追加 | SignerInfo 2件ともSHA-512、OpenSSLで両署名を検証 |
| P-256の未指定署名追加 | SignerInfo 2件ともSHA-256、OpenSSLで両署名を検証 |
| SHA-512署名へSHA-256を再利用して追加 | `no matching digest`で拒否、出力bundleなし |
| P-256の通常resign | SHA-256から明示SHA-512への署名差替え成功、info・extract成功 |

```text
Ran 10 tests in 0.826s
OK
signing-digest: tests=10 failures=0 errors=0 skipped=0
```

ML-DSA-87のCMSは12,787 bytes、署名追加後は25,137 bytesで、RAUC既定上限64 KiB内。
このCMSは証明書を含む値で、raw ML-DSA署名の長さではない。
前記PR #344の12,793 bytesとはsubject等のfixtureが異なる。
P-256未指定はpatch前1,101 bytes、patch後1,100 bytesだった。
EC署名値の長さの違いであり、digest変更ではない。
stripped host RAUCは407,896から407,928 bytesへ32 bytes増えた。
target binary・rootfs容量・RAMは測っていない。

同じML-DSA bundleの`info`5回は、中央値8.884 ms、最小8.198、最大10.612。
各回は新しいprocessで、host側cacheは制御していない。
計測値は正で一定ではなく、負対照では成功判定が消えることも確認した。
A53の速度や、PR #344からの性能改善を示す値ではない。

## 失敗した準備と再試行

失敗を成功行へ混ぜず、各回のCSVを別に保存した。attempt04と05だけが全試験成功である。

| 試行 | 結果・修正 |
|---|---|
| [attempt01](2026-12-07-rauc-signing-digest-attempt01.csv) | `rauc -version`が誤りでsetup失敗。`--version`へ修正。metadata採取前なのでmetadataなし |
| [attempt02](2026-12-07-rauc-signing-digest-attempt02.csv) | fixtureが圧縮後4,096 bytesになりverityの最小サイズを満たさなかった。固定hash列の32 KiBへ変更 |
| [attempt03](2026-12-07-rauc-signing-digest-attempt03.csv) | `/work`に対応するmount deviceがcontainerに見えず、payload検査へ到達しない。fixtureだけをtmpfsへ移し、期待する改ざんエラーもsourceと照合 |
| [attempt04](2026-12-07-rauc-signing-digest-attempt04.csv) | 正負10試験成功。その後patch headerのlicense表記をMeson宣言と合わせた。Cの差分は不変 |
| attempt05 | 最終patchとrunnerのhashで10試験成功。本文の数値はこの回だけを使用 |

初期runnerの写しは保存していないため、初期の失敗は生ログ・CSVと上表の変更内容で追う。
最終runnerは`tests/rauc-signing-digest/run.py`にある。

## patchの理由・license・回帰範囲

[0002 patch](../../board/cardputerzero/patches/rauc/0002-signature-explicit-signing-digest.patch)は
RAUC v1.15.2（`4fb7c798d6ae412344fb8f8d310d773046af3441`）に対する独立した差分である。
upstreamの版・固定hash・Buildroot submoduleは更新していないので、版間の変更履歴はない。
確認済みmaster `1e6ff0d6ae6a02c2919c554547eb5245e91d5599`でもdigestは未指定だった。
上流へ投稿していないため`Upstream-Status: Pending`とした。

変更はCLI文字列、contextの保持・解放、`cms_sign`と`cms_append_signature`だけ。
明示時の通常署名は`CMS_PARTIAL`で作り、`CMS_add1_signer`と`CMS_final`で完了させる。
署名追加では明示digestを`CMS_add1_signer`へ渡し、`CMS_REUSE_DIGEST`による一致要求を保つ。
OpenSSLのエラーを返すだけで、未指定digestへの再試行はしない。
未指定時の通常署名は元の`CMS_sign`をそのまま呼ぶ。
代替のCMS手動差替えは診断には使えたが、製品helperに別経路を足すため採用しない。
新optionの採否は[RAUCの表](../research/component-options/rauc-options.csv)へ追加した。

licenseはRAUCの`meson.build`の宣言どおりLGPL-2.1-or-later。
Buildroot recipeの既存表記`LGPL-2.1`は変えていない。
`COPYING`は不変でSHA-256は
`20e50fe7aae3e56378ebf0417d9de904f55a0e61e4df315333e632a4d3555d95`、
recipeのhashと一致した。`host-rauc-legal-info`は終了0、対象のlicense hash警告なし。
製品全体のlegal-info、SBOM/VEX、kernel config差分、製品容量、boot時間は今回の対象外である。

buildログのMeson最小版に関するwarningと、PKCS#11無効時の未使用label 2件は、
変更していない上流部分から出ている。固定環境は読み込まれており、新しい依存不足ではない。
host依存のPythonをPATHの先頭に置くと`_ssl`がないため、既存PKI試験はcontainerのPythonを使用した。
`/dev/shm`はnoexecでもあるため、実行fileを再配置する既存PKI試験には使わず既定の`/tmp`へ戻した。

既存試験の実行:

```sh
docker/msd-dev env MSD_RAUC_HOST_BIN=/work/output-mldsa87-host/host/bin/rauc \
  /usr/bin/python3 tests/rauc-pki/run.py
docker/msd-dev tests/release-signing/run.sh
docker/msd-dev tests/rauc-buildroot/run.sh
docker/msd-dev tests/rauc-update/run.sh
docker/msd-dev tests/rauc-backend/run.sh
```

release-signingは46件、rauc-buildrootは33件成功。
rauc-updateは各subsuiteが終了0、transportの実ネットワーク用7件は未指定のためskipした。
rauc-backendも各subsuiteが終了0だが実host RAUC指定を要求する1件はskipした。
これらに含むQEMU用runnerのunit試験はmockであり、QEMU自体は起動していない。

**既存rauc-pkiは32件中1 errorで、全通過ではない。**
runtime再配置後の依存検査が次で止まった。

```text
ValueError: runtime dependency outside allowed directories: /work/output-mldsa87-host/host/lib/libjson-glib-1.0.so.0
Ran 32 tests in 12.118s
FAILED (errors=1)
```

同じhost library・元のinstall先でpatch前binaryへ一時的に戻し、
`Release.test_relocated_runtime_signs_only_rauc_and_verifies`だけを実行して同じ例外を再現した。
その後patch済みbinaryのhash一致を確認して復元した。実行手順とログはarchiveに残した。
今回のdigest差分とは独立した、host libraryの絶対pathを含むruntime再配置の制約である。
本番helperの修正は依頼の対象外なので行っていない。

## 証拠と未確認

生ログ、失敗回のmetadata、CMS DER、build・legal-info・回帰試験・基準binaryでの失敗ログは
[証拠archive](2026-12-07-rauc-signing-digest-evidence.tar.gz)に保存した。
file別hashはarchive内の`SHA256SUMS`、archive自体のhashは
[checksum](2026-12-07-rauc-signing-digest-evidence.sha256)で照合できる。
秘密鍵・本番素材・binaryそのものは収録していない。
製品PKI/helper/release-signは変更せず、製品build・QEMU・実機・installは実行していない。
暗号移行の採用完了、実機速度、A/B更新や電源断の受入成功を示す結果ではない。
