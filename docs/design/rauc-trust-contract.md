# RAUC署名・PKI・版下限の承認契約

[親文書へ戻る](rauc-update-contract.md)。条件・理由・失敗記録を含め、本文を節単位で移しました。

## CMS・PKI・橋渡し

CMS/X.509を使い、offline root CAからrelease証明書を手作業で発行する。
中間issuing CAと短命証明書を前提とした旧計画は置き換える。
④aはECDSA P-256、SHA-256、CAの`keyCertSign`、leafの`digitalSignature`とEKUの`codeSigning`を使う。
固定版の用途検査と署名時刻の設定は[option調査](../research/component-options/rauc.md)、運用は[PKIの手順](../RAUC-PKI.md)に分ける。
root CAの秘密鍵はofflineだけに置き、GitHubへ置かない。
GitHub Secretへ登録するのはrelease秘密鍵とrelease証明書だけとし、Environment productionに限定する。
端末が信頼設定として持つのはCAの公開部分だけで、署名秘密鍵は置かない。
bundle内のrelease証明書まで端末が受け取らないという意味ではない。
再現可能なbuild成果物と、鍵を持つ署名処理を別環境・別権限に分ける。

release証明書は365日有効とし、期限の1か月前にofflineで更新・発行する。
④aの週次workflowは公開release証明書が未登録なら成功して何もしない。残り30日以内と期限切れをIssueで知らせ、同じ期限のIssueを重複作成しない。
④bでは利用者が発行した公開証明書を配置し、登録済みとの申告を受けたSecretへrelease-sign.ymlを接続する。Secretの値やliveの保護設定は未確認である。
公開CAのfingerprint、同一runの署名入力、Secretの証明書との一致と鍵の対応、署名後のrauc infoを検査する。
host RAUCの受渡しと公開CAのfingerprintは[PKIの手順](../RAUC-PKI.md#公開証明書とproductionの署名)を参照する。
指定がなければgitignore済みoutput内の`msd-rauc-dev/`にdev鍵を保存し、再利用する。秘密鍵をtarget・images・配布物へ渡さない。
公開CAを指定したrelease buildではdev鍵を生成・使用せず、既存のdev秘密鍵が残っていれば拒否する。
公開CAだけなら署名bundleを出さず、署名するときはrelease証明書と対応する秘密鍵を別途渡す。
devのpost-imageはboot・rootfsのverity bundleを作り、旧tarの生成も維持する。

release鍵の漏洩時は署名・配信を止め、GitHub Secretを無効化して新しいrelease鍵へ入れ替える。
offline CAで新しいrelease鍵と証明書を発行する。旧署名の失効には別のtrust更新・復旧が必要であり、④aはその実装を含めない。
assetの削除やSecretの交換だけで、端末が既に持つ旧bundleを失効できるとは扱わない。
署名時刻の利用では、漏洩鍵による過去時刻の署名を期限だけで防げない。
CRL等の失効情報の配布・更新と、信頼できない時計での評価は④の残件とする。
root CA漏洩時はrelease鍵だけの交換では足りず、新CAへの信頼切替と安全な復旧手段を別途用意する。
鍵保管・手動発行・失効・復旧の担当者は未割当である。

旧Ed25519方式による橋渡しreleaseは作らず、旧版の端末はSD imageを焼き直す。
④bのrelease workflowからEd25519署名、旧tarの配布、旧署名Secretの参照を外す。
④bでは端末側のwriterを切り替えず、.raucbをmsd-updateへ渡す更新経路も作らない。
⑤bでRAUCを唯一のwriterにし、msd-update本体・旧公開鍵・S99の旧経路をまとめて削除する。
writerの排他・永続下限の接続と復旧経路も⑤bで試す。④bで端末側だけを先に削除しない。

<a id="将来計画-ml-dsa-87への移行"></a>

### ML-DSA-87への移行と残る受入

Q1追加決定: root CAとrelease証明書はML-DSA-87へ直接移行し、CMS content digestはSHA-512だけを採用する。P-384は経由しない。br2-externalのpatchでML-DSA-44/65/87の署名・検証の両側に制限し、未指定時もSHA-512とする。releaseは明示指定を維持する。内部SHAKE256、X.509署名、image/hashは別である。[比較・拒否試験](../experiments/2026-12-07-rauc-mldsa-sha512-only.md)にSHA3/SHAKEの不採用理由と上流状況を記録した。製品policyを上流へ提案しない。

Q2: TLS groupsはSecP384r1MLKEM1024、X25519MLKEM768を優先し、X25519やP-256/384等も許す。証明書はSECLEVEL=2を維持し、設定変更は次PR。Q3: LUKS KDFとBtrfs checksumは現状維持する。[決定記録](product-decisions.md#暗号移行の決定2026-12-07)を正本とし、移行計画だけで現行設定は変更しない。

[初期host結果](../experiments/2026-12-07-mldsa87-host.md)の標準署名失敗は保持する。現在はpatch済みhostで生成・info・extractと他digest拒否を確認し、公開証明書も登録済み。target install全体は未確認で、Secret照合と実機受入は残る。

2026-11-29時点の一次資料による確認は次のとおり。実行試験ではなく、製品の移行可能判定でもない。

| 固定対象 | 確認済み | 未確認 |
|---|---|---|
| RAUC 1.15.2 | [署名実装](https://github.com/rauc/rauc/blob/v1.15.2/src/signature.c)は`CMS_add1_signer`と`CMS_verify`でOpenSSLを使う | ML-DSA-87のbundle作成・検証・install、codeSigning用途検査を含む組合せ動作 |
| OpenSSL 3.5.10 | Buildrootの[固定recipe](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/package/libopenssl/libopenssl.mk)を使用する。[署名API](https://github.com/openssl/openssl/blob/openssl-3.5.10/doc/man7/EVP_SIGNATURE-ML-DSA.pod)はML-DSA-87対応。[変更履歴](https://github.com/openssl/openssl/blob/openssl-3.5.10/CHANGES.md)と[CMS試験](https://github.com/openssl/openssl/blob/openssl-3.5.10/test/recipes/80-test_cms.t)、[発行試験](https://github.com/openssl/openssl/blob/openssl-3.5.10/test/recipes/25-test_req.t)を一次資料とする | ML-DSA-87でのroot CAからrelease証明書の発行・chain検証・CMS署名検証を通した製品での実行 |
| Buildroot 2026.11 | 固定commitは`fdd5941e9753447802dc5fdcd67da3fc31f86659`。[Makefile](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/Makefile)とrecipeを確認する。旧3.5.9 overrideの撤去条件・buildの成立確認は[更新記録](../experiments/2026-12-07-buildroot-202611.md)に分ける | 製品のbuild option・providerを含めたhost/target双方のML-DSA-87対応と、更新・回復までの動作 |

OpenSSL単体の対応記述だけで、3部品を組み合わせた移行条件を満たしたとは扱わない。
上表は当時の未patch版の調査であり、現在の製品patchと受入状態は本節冒頭と[PKI手順](../RAUC-PKI.md)を参照する。
今回の端末の信頼切替えは次の方針とする。

- 旧Ed25519版・現行P-256版ともSD imageを焼き直す。旧CA署名の橋渡しbundle、旧新CAの併置・段階移行の経路は作らない。
- 新imageに新CAと対応runtimeを同梱し、A/B両slotを新しい信頼構成で揃える。新構成内の中断回復・版下限・切戻しは引き続き検証する。
- root CAはofflineで再発行し、公開CA/fingerprintとrelease証明書・GitHub Secretを対応させる。秘密鍵はrepoへ置かず、利用者の手作業とする。

[固定版の更新確認](../../.github/workflows/pins-check.yml)は、[check-pins.py](../../.github/scripts/check-pins.py)で版・保守期限の表を生成する。
機能要件を登録する確認一覧はないため、今回はworkflowや自動判定を追加しない。
RAUC・OpenSSL・Buildrootの固定版を更新する際は、上表の未確認項目、CMSとX.509の対応、digestの制約を一次資料で再確認し、
host/targetの正負対照を含む検証計画を更新する。版番号の更新だけで移行可としない。

### 採用決定: 署名時刻と単調版

時計は案3を採用する。`use-bundle-signing-time=true`でbundleの署名時刻を基準に証明書を評価する。
証明書期限を完全に無効化する案は採用せず、`--no-check-time`を製品経路で使わない。
RAUC 1.15.2の`install`には同option自体が存在しない。
`use-bundle-signing-time`が変えるのはCMS検証の時刻だけであり、HTTPSのTLS証明書は端末の時計で検証される。
端末の時計がTLS証明書の有効期間外なら、取得はCMS検証の前に失敗する。
時計がずれた状態でのHTTPS取得と、時刻の補正（NTP、手動設定）の要否は⑤の試験対象とする。

replayとrollbackは、署名対象manifestに含めた内部版と`/data/rauc`の永続下限で拒否する。
内部版は[版の規則](../../.agents/skills/release-versioning/SKILL.md)どおりtag commitの`%ct`とし、
releaseごとに厳密に増加させる。同じ値・過去の値は通常の更新として受理しない。
署名検証後、slotへのwrite前に下限と比較し、版の欠落・不正や下限の読取り失敗・破損では更新を止める。
`min-bundle-version`はSemVer比較であり、この内部版の永続下限を自動更新する機能ではない。
比較・保存部品は[`rauc-version`](../../board/cardputerzero/rootfs-overlay/usr/libexec/msd/rauc-version)である。
ROの実行中の版は`/usr/lib/msd/version`から読む。⑤bで旧`/usr/share/msd-update/version`は撤去した。
RAUCのbundle作成とrelease署名入力は新pathを使い、tag commitの`%ct`との一致検査を維持する。
永続下限は`/data/rauc/min-version`へ、次の2行と末尾改行で保存する。

```text
format=1
version=<10進の正整数>
```

版はASCIIの数字だけとし、0・先頭0・符号・空白・空行・余分な行を拒否する。
同じ桁数でも浮動小数点数に変換せずに比較する。読取りでは残存する`.min-version.*`を無視する。

| subcommand | 処理と終了値 |
|---|---|
| `check <版>` | 読取りだけ。実行中の版以下、下限未満、下限の欠損・破損・読取り失敗を拒否する。成功0、失敗2 |
| `init` | 初回/data初期化の同意・progress内で使う。下限が無い時だけ実行中の版で作る。有効な既存fileは変更せず、破損やsymlinkは上書きしない |
| `raise <版>` | health・mark-good成功後、完了表示前だけ呼ぶ。下限を超えれば保存し、等値は無書込みで成功する。下げる要求、欠損・破損は失敗 |
| `reconcile --check` | 読取りだけ。引上げが必要なら0、不要なら1、不正・読取り失敗なら2。実行中の版が下限を超え、三者照合が一致し、DTのtrybootが0で、実行中slotがp1の確定primaryである時だけ必要とする |
| `reconcile` | 同じ条件で実行中の版まで引き上げる。不要なら無書込みで成功。不正・読取り失敗は失敗 |

書込みは同じdirectoryの一時file、`fsync`、`rename`、directoryの`fsync`で行う。
directoryを新設した場合は親も同期する。版下限helperでは`init`・`raise`・`reconcile`だけが`/data/rauc`を作れる。
この3経路の`save_floor`はdirectory fsync後に`msd-syncfs /data`の完了も待つ。
同期失敗はhelperの失敗として返す。rename済みの下限を古い値へ戻す処理は行わない。
呼出し元の既存progress内で待ち、同値時・読取り・回復不要の通常起動では同期しない。
[R50の測定](../experiments/2026-12-16-r50-floor-syncfs.md)を参照する。
通常起動での同値再書込みはしない。複数の書込み要求はRAMの`/run/msd-rauc/update.lock`で直列化し、helperの同時起動を許さない。
試し起動前に下限を上げず、旧slotへの回復を妨げない。
mark-goodと下限保存の間で中断した場合は、次の更新を許す前に必要性を調べ、表示付きのreconcileを完了させる。
保存失敗を更新完了としない。rename前の中断では旧値、rename後では新値が残るhost境界試験を追加したが、実SD電断は未確認である。

reconcileは既存の空directory `/mnt`へp1をread-only mountし、終了時にunmountする。directoryを作成せず、使用中・欠損時は失敗する。
host試験では`MSD_RAUC_P1_DIR`で既存directoryを指定する。
[`msd-boot-info`](../../board/cardputerzero/rootfs-overlay/usr/libexec/msd/msd-boot-info)は既存のcmdline・DT・実root三者照合を使い、
`slot=A|B`と`tryboot=0|1`を各1行で出力する。照合不一致は失敗し、file・directoryは作らない。

⑤aでは部品だけを追加し、⑤bで起動経路・更新commandと表示を接続した。
初回/data初期化のprogress内でboot coordinatorがinitを呼び、通常起動では呼ばない。S99はmark-good後のraiseと必要なreconcileを表示付きで行う。
時機・量・表示は[書き込みの計画](service-write-audit.md#rauc導入で追加する計画)に登録した。
SDの複製・巻戻しに耐えるhardware単調counterはない。実SDの電断・破損境界は⑥で確認する。
