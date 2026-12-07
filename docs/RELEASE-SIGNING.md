# Releaseの保護とRAUC署名

対象はリポジトリ管理者です。[文書案内](README.md)、
[RAUCの導入契約](design/rauc-update-contract.md)、
[CA・証明書の手順](RAUC-PKI.md)を合わせて確認します。

④bからrelease workflowが署名・配布する更新bundleはRAUCの`.raucb`だけです。
Ed25519署名、旧msd-updateのtar、旧署名Secretの参照はworkflowから外しました。
旧版の端末はSD imageを焼き直します。旧方式による橋渡しreleaseは作りません。
⑤bで端末もRAUCだけのwriterへ切り替え、旧command・旧公開鍵・S99の旧経路を撤去しました。
更新の入口は`msd-rauc-update install <local .raucb | https URL>`です。
URLの制限と処理の順序は[更新入口の契約](design/rauc-update-entry.md)に従い、操作には[端末の更新手順](UPDATE.md)を使います。

本番秘密鍵はEnvironment `production`のSecretだけから、承認後のsign jobへ渡します。
build job、cache、artifact、repositoryへ秘密鍵を渡しません。root CA秘密鍵はofflineだけに置きます。
ML-DSA-87の本番公開CA・release証明書を登録しました。Secretの値やliveの保護設定はこちらから確認していません。
公開CA・release証明書とSecretの切替え、host検証とtarget受入れが終わるまで、version tagを作らず、以下の手動確認だけで本番署名を試してください。
公開証明書の未登録による停止は解消しました。P-256とML-DSA-87の混在、Secretの証明書・秘密鍵の不一致は引き続き拒否します。dev鍵で本番署名を代替しません。

## 1. 管理権限とReleaseの保護

1. [Settings](https://github.com/uist1idrju3i/MSD-Linux/settings)で管理権限を確認します。個人所有のrepositoryでは所有者の権限が必要です。
2. GeneralのReleases欄でEnable release immutabilityを有効にします。[GitHubの手順](https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/establish-provenance-and-integrity/prevent-release-changes)と照合し、使えない状態を保護済みと扱いません。
3. 今後のReleaseに適用する設定です。既存の開発pre-release `v0.0.0`が自動でimmutableになるわけではありません。
4. release rulesetの`refs/tags/v*`の削除禁止・non-fast-forward禁止を確認します。これだけで新規tagの作成者、SemVer、試験、asset変更まで制限できるとは扱いません。
5. workflowの既定権限は読取りだけにし、公開に必要な書込み権限はそのjobだけへ付けます。保護を弱めて実行しません。

## 2. productionの保護とSecret

1. [Environments](https://github.com/uist1idrju3i/MSD-Linux/settings/environments)でproductionを先に作ります。存在しないEnvironmentをworkflowから参照すると、保護なしで自動作成される場合があります。github-pagesは流用しません。
2. Required reviewersにcommitとassetを確認する人を指定します。複数人を列挙しても、GitHub標準ではそのうち1人の承認であり、全員の同意を必須にするものではありません。
3. 別の承認者がいる場合はPrevent self-reviewを有効にします。所有者1人だけで自己承認する場合は実行不能になるため、別の承認者を用意するか、自己承認のリスクを明示して先に決めます。
4. 管理者による保護の迂回を許可しません。Deployment branches and tagsはSelected branches and tagsとし、Tagの`v*`だけを許可します。
5. [Environmentの管理手順](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)と画面を照合し、保存を確認します。

| 名前 | 内容 |
|---|---|
| `MSD_RAUC_SIGNING_KEY` | offline CAで発行したrelease証明書に対応するML-DSA-87秘密鍵のPEM本文 |
| `MSD_RAUC_RELEASE_CERT` | commit済みの公開release証明書と同じ証明書のPEM本文 |
| `MSD_RAUC_CA_CERT` | buildで渡す公開CAのfile path。Secretではない |

登録先はEnvironment productionだけです。Repository secretsやOrganization secretsには登録しません。
offlineでの発行、CLI登録、365日の有効期間、期限1か月前の更新・漏洩時の手順は[PKIの手順](RAUC-PKI.md)を使います。
秘密鍵の本文をチャット、Issue、PRや画面共有へ出しません。Secretを唯一のbackupにしません。
公開証明書は`board/cardputerzero/keys/rauc-ca.pem`と`board/cardputerzero/keys/rauc-release.pem`です。
登録済みroot CAの有効期間は2026-12-07 11:39:26〜2036-12-04 11:39:26 UTC、releaseは2026-12-07 11:41:42〜2027-12-07 11:41:42 UTCです。
両証明書のSHA-512 fingerprintは[PKIの公開証明書記録](RAUC-PKI.md#公開証明書とproductionの署名)を正本とします。利用者は次の順序で切り替えます。

1. 固定OpenSSL 3.5.10を用意したoffline機で、[PKIの発行手順](RAUC-PKI.md#offlineでの発行)に従い暗号化root鍵・CAとrelease鍵・codeSigning証明書を新規発行します。root秘密鍵はofflineから出しません。
2. 両公開証明書のDERのSHA-512 fingerprintを移送前後・別経路で照合し、chain、算法、用途、期限を確認します。今回の公開fileとhost試験の固定値は更新済みです。次回の証明書交換でも同じ照合を行います。
3. Environment `production`の`MSD_RAUC_SIGNING_KEY`と`MSD_RAUC_RELEASE_CERT`を、照合したrelease鍵・証明書の組で差し替えます。[登録コマンド](RAUC-PKI.md#公開証明書とproductionの署名)を使い、RepositoryやOrganizationのSecretへは置きません。
4. 保護設定とhost検証・target受入れを確認してから、tagの発行と署名を再開します。SDを焼き直す旧端末のbackupと復旧も先に確認します。

## 3. tagと署名jobの実行

tagとReleaseを作るのは利用者だけです。agentは作成しません。
[release-sign.yml](../.github/workflows/release-sign.yml)のrelease経路はversion tagのpushで起動します。
通常branchのpushでは署名しません。tagなしの手動確認は次節の別jobに分けます。
正式版は`vX.Y.Z`、RCは`vX.Y.Z-rc.N`です。tagはmainの履歴上のcommitを指す必要があります。
CHANGELOGに版の見出しがあり、[Release台帳](releases/README.md)の既存版よりSemVerと内部更新番号が増えていることを検査します。
内部更新番号はtag commitのcommit時刻です。同じcommitに別tagを付けて正式版へ昇格させません。
RCの署名に失敗した場合もtagを削除・付け替え・公開せず、修正PRで次のRC番号へ進めます。
productionの承認後、署名直前にもtag・台帳・Environmentの保護を再検査します。

build jobはcommit済みの公開CAを渡し、dev鍵がなく、targetのCAと由来releaseが一致することを確認します。
同時に、targetに旧commandと旧trust directoryが無いことを検査します。Ed25519の公開鍵配置・秘密鍵・署名は使いません。
raw FATとSquashFS、機種・versionのmetadata、digest指定patch済みhost RAUC 1.15.2と固定OpenSSL 3.5.10のruntimeを同一runのartifactでsign jobへ渡します。
受渡しのhash、権限分離、runtimeを選んだ理由は[PKIの手順](RAUC-PKI.md#sign-jobのhost-rauc)を参照してください。

sign jobはSecretの証明書とcommit済み証明書の一致、秘密鍵との対応を検査します。
CAとrelease証明書の公開鍵・X.509署名はML-DSA-87に限定し、RAUCには`--signing-digest=sha512`を必ず渡します。X.509署名へ外部SHA-512を指定する意味ではありません。
署名後はcommit済みのCA、codesign用途検査、`use-bundle-signing-time=true`でrauc infoを通します。
失敗時にdev鍵へ代替しません。一時の秘密鍵と証明書はalwaysの後始末で削除し、入力・出力のPEM秘密鍵残留も検査します。

### tagを作らない本番署名確認

この変更をmainへmergeした後、管理者が`workflow_dispatch`で起動します。
対象は**版tagが付いていないmainのcommitだけ**です。branch・tag・版番号の入力欄は設けません。
同じbuild jobと公開CAを使い、productionで承認した`signing-check` jobだけへ本番Secretを渡します。
元のtag経路は別の`sign` jobのままで、tag・Releaseを作成・変更する処理は追加しません。

内部更新番号は対象commitの`%ct`を使い、`MSD_UPDATE_VERSION`で上書きしません。
例えば対象commitの`%ct`が`1796666222`なら、その数値を使います。run番号や将来の大きな番号を予約すると、
単調増加の下限を押し上げて次の通常更新を拒むため採用しません。
公開SemVerは割り当てず、imageの表示は`unreleased`のままです。
署名対象manifestのdescriptionは`Production signing check; not a release`とします。
compatibleは製品の`msd_cardputerzero`に対して`msd_cardputerzero-signing-check`とし、
製品のsystem.confとは一致させません。descriptionだけに拒否を頼りません。
**生成bundleは一時directory内だけで検証して削除し、artifactへ出しません。公開するのは検証ログ、bundleのSHA-256とsizeだけです。**

1. productionのRequired reviewers・管理者迂回禁止を維持したまま、Selected branches and tagsへ、
   既存のTag `v*`に加えてBranch `main`を一時的に追加します。`*`や他のbranchは許可しません。
   手動経路はこの2規則だけを検査します。tag経路は従来のTag `v*`だけを要求するので、
   main許可を戻すまではtag署名を開始しないでください。live設定を自動変更する処理はありません。
2. mainの未tag commitを確認して起動します。承認時にも対象SHAを確認します。

   ```sh
   gh workflow run release-sign.yml --ref main --repo uist1idrju3i/MSD-Linux
   gh run list --workflow release-sign.yml --event workflow_dispatch --limit 5 --repo uist1idrju3i/MSD-Linux
   ```

3. productionの承認後、署名の直前にjob tokenでGitHub APIへ問い合わせます。
   remoteの全tagをpaginationで確認し、軽量tagと注釈付きtagのどちらも対象SHAを指していないこと、
   remote mainのSHAが対象SHAのままであることを要求します。localのorigin/mainやtag一覧だけには頼りません。
   取得失敗・不正な応答・pagination上限超過は拒否します。その後、Secretの証明書・秘密鍵の対応を確認して署名します。
   同じrunのruntimeで、登録CAによるRAUC検証、codeSigning用途、実際のCMS signerのDER SHA-512 fingerprintと
   登録release証明書の一致、CMSのdigest集合とSignerInfoのSHA-512、単一のML-DSA-87 signerを検査します。
   確認用descriptionと製品とは異なるcompatibleも署名済みmanifestから読みます。失敗すれば署名確認artifactはuploadしません。
4. run IDとattemptを指定して取得します。以下の数値は対象runへ置き換えます。

   ```sh
   run_id=123456789
   attempt=1
   gh run download "$run_id" --repo uist1idrju3i/MSD-Linux \
     --name "production-signing-check-${run_id}-${attempt}" --dir signing-check
   (cd signing-check && sha256sum -c SHA256SUMS)
   cat signing-check/VERIFICATION.txt
   ```

   署名確認artifactの保持は1日です。内容は`VERIFICATION.txt`、COMMIT、SHA256SUMSだけです。
   ログには検証結果、compatible、公開fingerprint、commit、内部番号、bundleのSHA-256とbyte数を記録します。
   uploadはこの3 fileの明示列挙に限定し、`.raucb`を含めません。
   同じrunのunsigned artifactは従来どおり7日保持しますが、確認bundleは含まず、SD image全体の署名でもありません。
   COMMITと対象SHAを照合してください。SHA256SUMSはログの転送時の照合です。
5. 成否にかかわらず、一時的なBranch `main`許可を削除してTag `v*`だけへ戻します。
   mainがbuild後に進んだ場合や版tagが付いた場合も署名前の再検査で止まります。許可を広げず、対象を確認して再実行します。

この操作でtag、GitHub Release、Release台帳は作成・変更しません。
本番鍵の接続・CMS検証の証拠はこのcheckで取り、install・A/B・中断のQEMU受入れは使い捨てML-DSA-87 CAを
最初から持つ対応imageとbundleで分けて検査します。[QEMU harnessの適用範囲](research/production-signing-qemu.md)を参照してください。
本番checkのcompatibleを端末へ追加したり、版下限を緩めてinstallしたりしないでください。
host試験は使い捨て鍵だけを使います。本番Secretでのworkflow実行、QEMU install、実機確認を実施済みとは扱いません。

## 4. 公開する成果物と焼き直し

署名済みartifactの内容は`msd-update.raucb`、COMMIT、SHA256SUMSだけです。旧tarは公開しません。
焼き直し用`sdcard.img.xz`はunsigned build artifactから取得します。.raucbのCMS署名はSD image全体の署名ではありません。
同じrunのhashは成果物を結び付ける証拠であり、初回導入用imageの独立した認証を追加したものではありません。
旧版の端末は、信頼できる経路で取得・照合したSD imageを焼き直します。保存済みdataのbackupと復旧を先に確認します。

1. 対象tag、commit、公開SemVer、内部番号、公開CAのfingerprint、buildと試験結果を確認します。
2. draft Releaseへ必要なasset、SBOM、license資料をそろえます。公開後の追加・差替えは前提にしません。
3. ダウンロードし直した.raucbの長さ・hashを照合し、同じCAと固定RAUC設定で署名を再検証します。SD imageもbuild artifactのhashと照合します。
4. 利用者が承認してpublishし、Immutable表示を確認します。説明文やlatestの指定だけを端末の信頼判断に使いません。
5. 対応するGitHub CLIでimmutable assetを確認します。以下のtagは実在する対象へ置き換えます。

```sh
tag='vX.Y.Z'
gh release verify "$tag" --repo uist1idrju3i/MSD-Linux
gh release verify-asset "$tag" ./msd-update.raucb --repo uist1idrju3i/MSD-Linux
```

GitHubが自動生成するsource archiveはasset検証の対象外です。GitHubの検証とRAUCのCMS検証は別です。
既存のv0.0.0を、このimmutable検証の成功例として使いません。

## 5. 確認範囲と復旧

同じ署名scriptをdev鍵で実行する試験は[rauc-pki](../tests/rauc-pki/run.py)、
tagの制限、後始末と残留検査は[release-signing](../tests/release-signing/run.py)で再実行します。
writer切替えとdev署名の実installの受入範囲は[⑤bの記録](experiments/2026-11-29-rauc-writer-switch.md)を参照します。本番Secretの値、liveの保護設定、実tagによるproduction job、実機での復旧は未確認です。
過去の[Ed25519のQEMU受入試験](experiments/2026-11-13-release-signing-qemu.md)は旧方式の記録であり、RAUCの受入れや署名jobの実行実績へ読み替えません。

漏洩時は署名と公開を止め、productionの該当Secretを削除し、workflow・run・公開物を調べます。
鍵の更新・紛失・漏洩時のtrust切替えは[PKIの復旧手順](RAUC-PKI.md#漏洩紛失と復旧)に従います。
新Secretや新証明書への交換だけでは保存済み旧署名は失効しません。immutable assetを差し替えず、新しいReleaseと復旧案内で対処します。
