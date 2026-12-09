# 暗号とhashの強度・移行判断

[security](README.md) / [暗号の代替比較](../alternatives/crypto.md) / [PR計画](../audit-plan.md)

## Q1〜Q3の決定と未判断

2026-12-07の利用者決定を、監査C3の未判断と区別する。この表の記録だけでは製品設定を変更しない。

- Q1追加決定: br2-externalのRAUC patchでroot CA・release証明書をML-DSA-87、CMS content digestをSHA-512へ直接移行する。P-384は経由せず、旧端末はSD imageを焼き直し、橋渡し経路は作らない。[初期host結果](https://github.com/uist1idrju3i/MSD-Linux/blob/549c9b1d8c081ad4fd3c73000ffa95a1b9538e5b/docs/experiments/2026-12-07-mldsa87-host.md)の標準署名失敗は当時の記録として保持する。現在の実装と残る受入は本書の追加決定に記す。X.509署名へ外部SHA-512を加える意味ではなく、内部SHAKE256とも区別する。
- Q2: TLS groupsはSecP384r1MLKEM1024、X25519MLKEM768の順。相手非対応なら古典方式も許す。今回、RAUC streamingのcurl handleに限定し、古典部分はP-384、X25519、P-256の順で実装する。証明書は現行SECLEVEL=2のまま。[設定の比較](../component-options/rauc-tls-groups.md)と[試験範囲](../../experiments/2026-12-08-rauc-tls-groups.md)に分ける。
- Q3: LUKSのKDFとBtrfs checksumは変更しない。Argon2idの現行指定とxxhash64を維持する。

**未判断**はrootfs dm-verityのhash、recoveryのbit数、password hash、GitHub attestationの適用範囲。kernel module鍵や独自metadata等、Q1のCMS/CAの範囲外まで同時変更する承認とも解釈しない。RSA2048/Ed25519を自分の新しい署名鍵候補に戻さない一方、Q2が許す第三者証明書や古典fallbackを一律拒否へ変更しない。

## 根拠の版と尺度

### CMS digestの追加決定

現行のhelper・公開証明書と受入状況は[PKI手順](../../RAUC-PKI.md#公開証明書とproductionの署名)、算法ごとの拒否・既定値・明示指定は[CMS digestの制限](../../RAUC-PKI.md#cms-digestの制限)を参照する。以下の表は採用理由の記録である。

| 候補 | 判断 |
|---|---|
| SHA-512 | 採用。RFC 9882の実装必須、CNSAのSHA-384/512方針、既存経路との互換とhost速度を優先 |
| SHA3-512 | RFCではML-DSA-87に適切だが不採用。今回のhostではSHA-512より遅く、対応範囲を広げない |
| SHAKE256 | RFCは実装推奨だが製品では不採用。内部SHAKE256とは別。host速度と互換を優先 |
| SHA3-384 / SHA-256 | ML-DSA-87に適切なdigestの表に含まれず拒否 |

[比較と一次資料](../../experiments/2026-12-07-rauc-mldsa-sha512-only.md)に生データ、初回失敗、上流の確認範囲を記録した。1.16-devに同等digest/PQC実装は見つからず、OpenSSL 4.0 build修正はRAUC #1913、複数署名は#1802とOpenSSL 4.1予定のCMS_VERIFY_PARTIAL対応の議論を追跡する。当時はRAUC 1.15.2/OpenSSL 3.5.9で固定した。今回のTLS試験は現行の固定版RAUC 1.15.2/OpenSSL 3.5.10を使い、版の更新や上流への提案はしない。host値をA53の性能とはしない。

監査基準は`ee661c7d27392af886367ebb688fdbf40ca63bee`。固定版はOpenSSL 3.5.9、RAUC 1.15.2、cryptsetup 2.8.9。実装根拠は[PKI helper](../../../board/cardputerzero/tools/rauc-pki.py)、[LUKS backend](../../../package/msd-data-unlock/crypt-backend.c)、[boot処理](../../../package/msd-data-unlock/boot-main.c)、[kernel fragment](../../../board/cardputerzero/linux.fragment)、固定Buildrootの各recipeとsource。選択肢の提供と製品の組合せ成立は別である。

旧測定用生成物のBUILD_IDは`922816928c5637fbdc07020dd445f109b7a90ff4-dirty`。以下の既定値・kernel cryptoの参考値を、最新mainの新規build結果とは呼ばない。生成configの識別は[compile監査](../component-options/audit-gaps.md)にまとめる。P-384は古典192-bitの目安、P-521は256-bit、ML-DSA-87/ML-KEM-1024はcategory 5。非暗号checksum、hashの衝突強度、cipher鍵長、署名、乱数entropyを一つのbit数で比較しない。

旧測定の認証構成はmuromi未実装・製品root password空で、Buildroot既定はSHA-256、参考BusyBoxはyescrypt対応だった。以下のpassword行は、この旧構成ではなく[現行の製品認証](../../design/r02-login.md)を示す。

## C3の現行値・固定版の選択肢・制限

| 対象 | 現在値 | 固定版で選べる強度・制限 | 影響・判断の状態 |
|---|---|---|---|
| RAUC CMS | ML-DSA-87/CMS SHA-512。発行/受入helperもML-DSA-87に限定 | 製品patchでML-DSA-44/65/87の他digestを拒否。非ML-DSAの既定値は不変 | host生成・info・extractと拒否試験済み。Secret照合と実機install受入は残る |
| root CA/release証明書 | offline root・releaseともML-DSA-87。pathlen:0、中間CAなし、releaseはcodeSigning。公開証明書登録済み | 中間CAはchain/pathlen/失効の再設計。SKIのSHA-1識別子を署名digestと混同しない | [PKI手順](../../RAUC-PKI.md)にfingerprintと実際の期限。Secretとの対応は利用者が確認。旧端末はSD焼き直し |
| RAUC image/readback/adaptive/verity | SHA-256。4 KiB indexは32 byte/4 KiB | 固定RAUCのformat/index/consumerに依存し、標準設定だけでSHA-384/512へ一括変更不可 | Q1のCMSとは別。index/CPU/容量、互換と上流追従を提示してから範囲を決める |
| LUKS2 cipher | AES-XTS plain64、総鍵64 bytes、sector512、integrityなし | AES-256を2本使用するが512-bit安全性ではない。PQCをdm-cryptへ指定不可。Serpent/Twofish/Camellia/Adiantumはkernelの実装/mode/用途次第 | 今回変更なし。XTSは認証しない。認証追加はwrite量・容量・復旧の別判断。A53実測なし |
| LUKS2 KDF/slot/digest | Argon2id、time_ms=2000、max_memory_kb=65536、threads=1。実iterationはbenchmarkで決定。keyslot既定AES-XTS512、PBKDF2 digest既定SHA-256 | time/memory/parallelの増加は可能だが512 MiB RAMと待ち時間を消費。header/AF/digestのSHA-512化はArgon2強化と別 | Q3でKDF維持。64 MiBは上限指定で、実メモリ・iterationの新測定ではない。短PINのentropyやRAM限定10回counterは変わらない |
| PIN/recovery/乱数 | PIN4〜64文字、弱い入力は警告後許可。getrandom(0)の20 bytesをbase32の32文字にした160-bit recovery。seed保存なし、BCM2835 hwrng | recovery256-bit化は表記長/parser/入力/照合を全変更。hwrng設定やPQC採用はentropy品質の証拠でない | recovery bit数は未判断。写取り負担、再入力、総当たり耐性を提示。PIN必須の既決事項は維持 |
| Btrfs checksum | xxhash64、DUP/DUP、zstd:3 | CRC32C/xxhash/SHA-256/BLAKE2b-256。SHA-384/512/SHA3はそのまま指定不可。csum変更は単なるmount option変更でない | Q3でxxhash64維持。非暗号学的checksum。SHA系でも署名/MACにはならない |
| rootfs dm-verity/FEC | CRC32C案、kernel対応あり、製品mapper/tree/FEC接続なし | 参考configでSHA-512 built-in、SHA3はmodule。early rootにはbuilt-inとtree生成/署名rootが必要 | hash未判断。CRC32Cは誤り検出だけ。tree寸法、CPU/boot、信頼起点を示す。FECや同SD内のhashは全SD交換の防御にならない |
| module署名/kernel crypto | SHA-256、署名強制。参考configはRSA鍵、既定生成設定は4096-bit | 固定kernelのcerts/KconfigとMakefileはECDSA P-384、SHA-384/512/SHA3-384/512を提供。ML-DSA kernel鍵対応は確認できず | RSA4096をRSA2048と誤記しない。変更するなら全module/trust更新を設計。userspaceのPQC対応を転用しない |
| TLS groups | 更新streamingのcurl handle、DNS専用OpenSSL設定、NTSのtlsecdhcurvesにSecP384r1MLKEM1024、X25519MLKEM768、P-384、X25519、P-256を指定。system全体のGroupsは変えない | 固定3.5.10で提供。先頭のkeyshareを先送。pure ML-KEM APIとTLS groupは別 | Q2を更新handle限定で実装し、DNS・NTSも各設定で指定。hybrid-onlyにはしない。実機速度と実networkは未確認 |
| TLS sigalgs/ciphers/SECLEVEL | 更新はTLS1.2以上、DNS・NTSはTLS1.3以上。systemとDNS専用設定はDEFAULT:@SECLEVEL=2。sigalgs/Ciphersuitesは未固定。Groupsは上記の各経路で指定 | ECDSA P384/SHA384、P521/SHA512、ML-DSAを提供。TLS1.3 AES256-GCM-SHA384/ChaCha20-Poly1305-SHA256等。cipher/KDF hashと証明書署名は別 | Q2で証明書SECLEVEL2維持。SECLEVEL4一括強制やTLS1.3 cipherへの任意SHA512追加はしない。全consumerのcnf尊重は検証が必要 |
| password hash/mkpasswd | 製品はmuromi、root lock、libxcryptのyescrypt（$y$）。初回設定・passwd変更・recovery後の再設定はmsd-authがhashを生成し、sudoは本人passwordで再認証 | Buildroot host mkpasswdのmethod一覧はSHA256/SHA512等でyescryptなし。製品のhash生成はhost mkpasswdを使わない | [認証の書込み契約](../../design/auth-write-policy.md)と[QEMU確認](../../experiments/2026-12-08-auth-password-recovery.md)。実機は未確認。rounds増とmemory-hardは別 |
| seed/release/SBOM/識別hash | 測定seed、release SHA256SUMS、SBOM補助hash、OCI digestはSHA-256 | 自分のmetadataへSHA-384/512/SHA3追加は可。RAUC/OCI/GitHubのformatや既存source hashを一斉置換できない | hashだけで認証としない。CMS対象外のsdcard/SBOMを誰が署名/検証するか、追加CPUと互換を先に決める |
| GitHub Actions署名 | 自主管理bundleはRAUC ML-DSA-87/CMS SHA-512。OCIはattest-sbom/build-provenance、OIDC、subject sha256 | managed鍵/証明書/実署名digestはrepoから固定できない。実attestation bundleの算法は未取得で未確認 | 適用範囲は未判断。managed証拠と自主管理の強い独立署名を区別し、live確認を管理者へ分ける |
| SSH（未導入） | OpenSSH優先候補、採用なし | 候補のML-KEM/sntrup+X25519 KEXとECDSA P384/P521鍵。OpenSSLのTLS hybridやML-DSAをSSHへ指定できるとはしない | client-only/暗号依存/保存writeの比較が先。新しい鍵候補にRSA2048/Ed25519を選ばない。導入必須にはしない |

## 性能資料の限界

[既存PQC記録](../../experiments/2026-11-13-pqc-groups.md)のX25519とX25519MLKEM768の値はQEMU guest CPU計時。実A53やTLS handshake/秒、SecP384r1MLKEM1024の値ではない。同条件ClientHelloはDEFAULT 1552 bytes、X25519単独318 bytes、PQC3方式を全削減してもSquashFS差72 KiBだった。過去hostでhybrid-onlyが失敗した記録を現在の全endpointの対応とはしない。

今回のhost診断ではML-DSA raw署名4627 bytes、診断用CMS12793 bytes、info中央値11.745 ms。process起動等を含むXeon hostの値で、P-384との純粋な算法比較でもA53実測でもない。P384/MLDSA87/SHA512/Argon2の同条件A53実測は監査資料に見つかっていない。速度・RAM・互換性の追加trade-offは利用者へ提示してから変更する。
