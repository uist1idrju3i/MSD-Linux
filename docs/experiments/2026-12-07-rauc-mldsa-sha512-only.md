# RAUCのML-DSA CMSをSHA-512に限定する

- 状態: 完了（host限定）
- 日付: 2026-12-07
- 担当: Devin
- 関連: [digest指定](2026-12-07-rauc-signing-digest.md)、[PKI](../RAUC-PKI.md)、[暗号の判断](../research/security/crypto-strength.md)

## 目的と仮説

利用者はCMS digestをSHA-512だけにすると決めた。明示指定だけでは、外部で作った別digestのCMSを受理してしまうため、署名・検証の両側で制限する。ML-DSA内部のSHAKE256やX.509署名算法は変更しない。

先行probeの報告値は、SHA-512/SHA3-512/SHAKE256/SHA3-384/SHA-256がすべて生成・info成功、512-bit digestのCMS約12726 bytes、messageDigest 64 bytes、info約10〜11 msだった。1 KiBのhost digest速度はSHA-512約400 MB/s、SHA3-512約136 MB/s、SHAKE256約254 MB/s。これは依頼元から受け取った概数で、こちらでは当該試行の生ログを取得していない。以下の新しい比較とは混ぜない。

## 採否の基準

依頼で定めた条件は、SHA-512の生成・info・extractが成功し、他の4 digestは署名・appendと検証時のinfo・extract・resignですべて拒否されること。P-256の既定SHA-256を維持し、空・未知のdigest、異CA、改ざんも拒否する。ML-DSA-44/65も製品の制限を統一し、未指定ならSHA-512を選ぶ。

性能は採否の条件にしない。新しい比較はinfoとdigest速度を各5回測り、中央値と最小・最大を示す。機能の正負試験は構築可否を見る1回で、成功率・性能の推定には使わない。文書の雛形を実行前に保存する手順は漏れたため、この節は依頼条件を実行後に転記した記録である。

## 条件

| 項目 | 値 |
|---|---|
| 基準commit | `41ef973d4cacb3c45c40ab85d38e8755e6d7ace1`に今回のpatchとrunnerを追加 |
| host | x86_64、Intel Xeon D-1531、Linux 7.0.0-44-generic。固定`docker/msd-dev`内のDebian 13/glibc 2.41 |
| Buildroot / compiler | `bbbdab36565d4941b6b0449a0eedb5aac8a10c2e` / host GCC 14.2.0 |
| 実binaryの版 | RAUC 1.15.2、OpenSSL 3.5.9、mksquashfs 4.7.5 |
| 出力先と状態 | `O=output-mldsa87-host`。既存host依存は再利用し、host-raucだけdirclean後に再構築。targetは構築しない |
| 比較前 | 0002適用済み、0003未適用のRAUCを`output-signing-digest-baseline/rauc-before-policy`へ保存 |
| 比較後 | [0003](../../board/cardputerzero/patches/rauc/0003-signature-require-sha512-for-mldsa.patch)をBuildrootで適用し、host-raucを再構築 |
| 入力 | runnerがRAM上に作る使い捨てCA・leaf、同じ小規模verity bundle。秘密鍵は記録しない |
| 可変条件 | CMS digestの5種類、制限の有無、ML-DSA-44/65/87とP-256 |
| 繰り返し | 比較前binaryのinfoは各5回、OpenSSL speedは3 digestを各5回、1回1秒・1024 bytes |
| warm/cold | cacheを落とさないwarm条件。各infoは新しいprocessで、起動時間を含む。実行順は固定で、同時負荷・周波数は統制していない |
| hash | [metadata](2026-12-07-rauc-mldsa-sha512-only-meta.json)にrunner、2 patch、前後binary、ツールのSHA-256 |
| QEMU / 製品build | 未実行。A53、target install、電断試験も対象外 |

## 手順

比較前のbinaryは0003を追加する前にコピーしておく。再構築の設定は[digest指定の記録](2026-12-07-rauc-signing-digest.md)と同じ。

```sh
cp output-mldsa87-host/host/bin/rauc output-signing-digest-baseline/rauc-before-policy
docker/msd-dev make -C output-mldsa87-host host-rauc-dirclean
docker/msd-dev make -C output-mldsa87-host host-rauc
docker/msd-dev tests/rauc-signing-digest/run.sh \
  --host-bin output-mldsa87-host/host/bin \
  --baseline-rauc output-signing-digest-baseline/rauc-before-policy \
  --work-dir /dev/shm --output-dir output-mldsa-sha512-policy-04 \
  --run-id mldsa-sha512-policy-04
docker/msd-dev make -C output-mldsa87-host host-rauc-legal-info
```

runnerは出力先が既存なら停止する。再実行では新しいrun IDと出力先を使う。比較には0002適用済みのbinaryが必要で、未patch版なら比較部分だけskipする。

## 計測器の検証

既存のA/A試験は、同一P-256 bundleを比較前後のbinaryで検証し、双方成功を確認した。負対照は、外部OpenSSLで作った他digestのCMSをまずOpenSSLで検証してからbundleへ結合し、新しいRAUCがpolicyのエラーで拒否することを確認した。単なる破損や未知optionによる失敗とは分けている。比較前RAUCは同じ5 digestをすべて受理した。署名生成時のdigest名と、生成されたCMSのdigest名も照合した。

## 結果

[最終試行CSV](2026-12-07-rauc-mldsa-sha512-only.csv)は433行、invalid=0。旧binaryの比較と新binaryの正負試験をvariant名で区別する。次表のinfoは制限導入前のbinaryの値である。速度はOpenSSL単体で、RAUCのbundle処理速度ではない。

| CMS digest | CMS bytes | info ms 中央値（最小〜最大） | digest MB/s 中央値（最小〜最大） |
|---|---:|---:|---:|
| SHA-512 | 12787 | 10.929（9.858〜15.600） | 390.115（388.008〜396.322） |
| SHA3-512 | 12787 | 8.453（8.268〜9.563） | 134.032（132.677〜137.210） |
| SHAKE256 | 12787 | 8.992（8.230〜14.592） | 255.430（253.266〜255.674） |
| SHA3-384 | 12770 | 8.148（7.880〜10.832） | 未測定 |
| SHA-256 | 12754 | 9.326（8.940〜17.123） | 未測定 |

MB/sは10進で、OpenSSLのkbytes/sをbytes/sへ直した値をCSVに残す。CMSには証明書を含むため、先行probeとの61 bytes差をdigestによる差とはしない。今回のfixtureは証明書名等が異なる。

```text
Ran 14 tests in 17.193s
OK
signing-digest: tests=14 failures=0 errors=0 skipped=0
COPYING: OK (sha256: 20e50fe7aae3e56378ebf0417d9de904f55a0e61e4df315333e632a4d3555d95)
```

## 捨てた試行と経緯

初回`mldsa-sha512-policy-01`は13試験中4失敗。[初回CSV](2026-12-07-rauc-mldsa-sha512-only-attempt01.csv)とログを保存した。検証の負試験でinfo・extractへ署名専用`--signing-digest`を渡したため、期待したpolicyのエラーより先に未知optionで止まった。RAUC側ではなくrunnerを修正し、終了後に別IDでやり直した。初回runnerの実体は未保存で、metadataのhashと失敗ログだけが残る。初回の時間を上表へ混ぜていない。

[第2試行](2026-12-07-rauc-mldsa-sha512-only-attempt02.csv)は14試験成功。追加したP-256の再利用digest不一致試験も含む[第3試行](2026-12-07-rauc-mldsa-sha512-only-attempt03.csv)は、比較前binaryの機能判定でrootのhelpを読んだため比較を1件skipした。署名optionが載るbundleのhelpへ直し、第4試行はskipなしで成功した。第2〜4試行のraw値とログも残し、上表は第4試行だけから集計した。

## 結論と選択肢

| 候補 | 判断と理由 |
|---|---|
| SHA-512 | 採用。[RFC 9882 §3.3](https://www.rfc-editor.org/rfc/rfc9882.html#section-3.3)の実装必須、既存releaseとの互換、host速度を優先する |
| SHA3-512 | 見送り。RFC上はML-DSA-87に適切だが、既存SHA-512から変える利点が今回の条件ではなく、hostで遅い |
| SHAKE256 | 見送り。RFCは実装を推奨するが製品で全候補を許す義務ではない。対応範囲を増やさず、hostではSHA-512より遅い |
| SHA3-384 / SHA-256 | 拒否。CMS生成・暗号学的な検証ができても、RFCのML-DSA-87に適切なdigestの表には含まれない |

[CNSA 2.0資料](https://www.nsa.gov/Cybersecurity/Post-Quantum-Cybersecurity-Resources/)のSHA-384/512の方針も採用理由の一つとし、これだけで製品がCNSA準拠とはしない。[Rugix PR #171](https://github.com/rugix/rugix/pull/171)もML-DSA-87はSHA-512に限定する参考例である。RFCがSHA3-512やSHAKE256を禁止しているという意味ではなく、今回の制限は製品の判断である。ML-DSA-44/65にも同じ制限を適用し、parameter setごとの分岐を増やさない。

patchはRAUC 1.15.2への製品policyで、LGPL-2.1-or-laterを維持する。破壊的変更はML-DSAの他digest拒否、既定値変更はML-DSA未指定時のSHA-512である。新しいCLI/build option、依存版、licenseの変更はない。非ML-DSAは従来どおり。上流へ提案しない。

## 未確認の点

installは`install.c`の`check_bundle(..., CHECK_BUNDLE_DEFAULT, ...)`から、`bundle.c`の`cms_verify_fd`又は`cms_verify_sig`、共通の`cms_verify_bytes`へ至ることをsourceで確認した。追加制限は`CMS_verify`成功後、認証されたsigner証明書と各SignerInfoのdigestAlgorithmを照合する。info・extract・resignは実行済みだが、target install全体、実機の速度・RAM、製品image容量、SBOM/VEXの再測定は未実施。明示的な`--no-verify`を安全な検証入口として扱わない。

上流master `1e6ff0d6ae6a02c2919c554547eb5245e91d5599`は1.16-devで、同等のdigest/PQC実装は見つからなかった。[#1913](https://github.com/rauc/rauc/issues/1913)のOpenSSL 4.0 build修正はRAUC 1.16向け。今回の3.5.9を変更しない。[#1802](https://github.com/rauc/rauc/pull/1802)の複数署名はOpenSSL 4.1予定の`CMS_VERIFY_PARTIAL`対応に依存する議論であり、この製品の受入済み機能ではない。

## ログ

[証拠archive](2026-12-07-rauc-mldsa-sha512-only-evidence-04.tar.gz)に4試行のmetadata、CSV、CMS、コマンド出力、build・legal-info・PKI・release・buildroot・backend・update試験ログを収録した。773 filesを読み、秘密鍵blockがないことも検査した。SHA-256は次のとおり。

```text
d3659d91add4cf791e5aa25e5906c4e9d68b9c31b0bc8b7869e55de2bb01b58d
```
