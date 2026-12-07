# RAUCのCAとrelease証明書

[文書の案内](README.md) / [導入契約](design/rauc-update-contract.md) /
[旧P-256の検証記録](experiments/2026-11-29-rauc-pki.md) /
[ML-DSA-87のdigest指定試験](experiments/2026-12-07-rauc-signing-digest.md)

## CMS digestの制限

ML-DSA-87のCMS digestはSHA-512だけを採用する。RAUCの製品patchはML-DSA-44/65にも同じ制限を適用し、通常署名・署名追加と検証の双方で他のdigestを拒否する。未指定ならML-DSAだけSHA-512を選ぶが、release/helperは引き続き`--signing-digest=sha512`を必ず渡す。非ML-DSAの既定動作は変えない。

SHA3-512とSHAKE256は評価したが、RFC 9882のSHA-512実装必須、CNSAの方針、既存経路との互換、host速度を理由に見送った。SHA3-384とSHA-256もML-DSA-87では拒否する。これはCMS content digestの制限であり、ML-DSA内部のSHAKE256やX.509署名へ外部digestを加える変更ではない。

[比較・正負試験と上流状況](experiments/2026-12-07-rauc-mldsa-sha512-only.md)を参照。info・extract・resignの拒否はhostで確認済み。installの共通検証経路はsourceで確認したが、target install全体は未確認である。製品policyとして保持し、上流へ提案しない。

④aのdev署名に続き、④bでは公開CA・release証明書とproductionのSecretをrelease workflowへ接続する。
release workflowが署名・配布する更新物はRAUCの.raucbだけとし、Ed25519署名と旧tarの配布は行わない。旧版の端末はSD imageを焼き直す。
⑤bではRAUCを唯一のwriterとし、ローカルbundle用の更新入口を有効にした。
旧writer・Ed25519公開鍵・S99の旧確定経路・旧tar生成は撤去した。[端末の更新手順](UPDATE.md)を参照する。
⑥aの現在の入口は`msd-rauc-update install <local .raucb | https URL>`である。
URLの制限・同意・通信・中断は[更新入口の契約](design/rauc-update-entry.md)に従う。

外部の署名済みbundleと対応SD imageを検査する場合は、[QEMU受入れ手順](research/rauc-external-qemu.md)を使う。
image自身のCAを保持した旧番号seedで、通常更新と中断後の回復を確認する。
本番鍵の署名check専用bundleとは用途を分け、install・A/B・中断の事前確認には使い捨てCAを持つ開発imageを使う。

発行するroot CAとrelease鍵・証明書はML-DSA-87、CMS content digestはSHA-512とする。
固定OpenSSL 3.5.10と、digest指定patchを適用したRAUC 1.15.2を使う。
本番のML-DSA-87公開CA・release証明書を登録した。P-256とML-DSA-87の混在は引き続き拒否する。
公開fileとSecretの交換・照合・受入れが終わるまで、利用者はversion tagの発行を止める。
本番署名の確認だけは、[tagなしの手動経路](RELEASE-SIGNING.md#tagを作らない本番署名確認)で行う。
旧端末はSD imageを焼き直す。橋渡しbundleと両CAの併置は作らない。
実機の受入れは[導入契約の移行計画](design/rauc-update-contract.md#将来計画-ml-dsa-87への移行)で別に管理する。

## 保管するもの

| 対象 | 保管先と権限 |
|---|---|
| 本番root CAの秘密鍵 | offline機だけ。暗号化PEMと別保管のpassphrase、暗号化したbackup。GitHubとbuild出力へ渡さない |
| 本番release秘密鍵 | 発行先のrepository外のdirectory。0600。移送後はrelease用Secretだけへ登録する。targetと配布物へ渡さない |
| CAとrelease証明書 | 公開情報。CAのfingerprintをofflineの記録と照合してからrepositoryへ登録する |
| dev CAとdev releaseの秘密鍵 | gitignore済みの`$BASE_DIR/msd-rauc-dev/`だけ。directoryは0700、秘密鍵は0600。再署名用に再利用する |

本番用の鍵とdev鍵を流用しない。通常のbuildはdevであり、本番用のtrustを表さない。
RAUCの由来はtargetの`/usr/lib/rauc/key-origin`へ`dev`または`release`として記録する。
旧Ed25519のtrust directoryと旧version pathは配置しない。

## offlineでの発行

Python 3.9以降と固定OpenSSL 3.5.10を用意する。信頼できるsource一式をoffline機へ移し、scriptのhashを別経路で照合する。
以下の`OPENSSL`は、その固定版binaryの絶対pathとする。runnerやOSの別版へ代替しない。
以下の`SOURCE`はsource一式の根、`OFFLINE`はrepositoryとbuild出力の外にある保管先とする。
発行先directoryは新規に作る。既存の鍵を上書きしない。rootの作成と利用にはpassphraseをTTYで入力する。

```sh
umask 077
"$OPENSSL" version
python3 "$SOURCE/board/cardputerzero/tools/rauc-pki.py" --openssl "$OPENSSL" root "$OFFLINE/root-01"
python3 "$SOURCE/board/cardputerzero/tools/rauc-pki.py" --openssl "$OPENSSL" issue \
  --ca "$OFFLINE/root-01" "$OFFLINE/release-01"
"$OPENSSL" x509 -in "$OFFLINE/root-01/ca.pem" -noout -fingerprint -sha512
"$OPENSSL" x509 -in "$OFFLINE/release-01/release.pem" -noout -fingerprint -sha512 -dates -text
"$OPENSSL" verify -CAfile "$OFFLINE/root-01/ca.pem" -purpose codesign "$OFFLINE/release-01/release.pem"
```

rootはML-DSA-87、有効期間3,650日、`CA:TRUE,pathlen:0`、keyUsageは`keyCertSign,cRLSign`で作る。
releaseは新しいML-DSA-87鍵、有効期間365日、`CA:FALSE`、`digitalSignature`、EKUの`codeSigning`で発行する。
X.509とCSRの署名はpure ML-DSA-87であり、外部digestを指定しない。SHA-512はRAUCのCMS content digestで、HashML-DSAへの変更ではない。
rootの期限より先までreleaseを運用しない。CAを交換する端末のbackupとSD焼き直し・復旧を先に計画する。
scriptはrepositoryとBuildroot出力への本番鍵の作成を拒否するが、保管先のbackupや移送の管理までは代行しない。

offline機から出すのは公開CA・公開release証明書と、そのrelease秘密鍵だけである。root秘密鍵とpassphraseは出さない。
release秘密鍵は暗号化した移送媒体等で署名管理者へ渡し、受領を確認して不要な移送用の写しを処分する。

## buildと開発用の再署名

公開CAを指定しなければ、post-buildがdev CA・release鍵と証明書を生成または再利用する。
旧P-256のdev鍵と証明書、ML-DSA-87証明書に対応しない秘密鍵は再利用せず拒否する。旧出力を保存した上で新しい出力先を使う。
post-imageはbootとrootfsを含むverity形式の`images/msd-update.raucb`を作る。
compatibleは`msd_cardputerzero`、versionは旧方式と同じ内部更新番号である。
両imageに`adaptive=block-hash-index`を指定するが、adaptive installの動作確認とは別である。
完成したboot.vfatはbundle内だけboot.imgという名前で格納する。RAUC 1.15.2は拡張子からimage typeを決めるため、契約どおりrawになる。
FAT imageのbyte列とbuild成果物の`boot.vfat`という名前は変えない。旧tarは生成しない。

本番用CAを使う場合は、container内で参照できる公開fileを指定する。

```sh
MSD_DEV_IMAGE=msd-dev:work-rauc docker/msd-dev env \
  MSD_RAUC_CA_CERT=/work/board/cardputerzero/keys/rauc-ca.pem \
  make -C /work/output
```

`MSD_RAUC_CA_CERT`を指定すると、dev鍵を生成せず、既存のdev秘密鍵があれば失敗する。別のcleanな`O=`を使う。
公開CAだけのbuildはtargetへCAと`release`の由来を置き、RAUC署名bundleは出力しない。古い`.raucb`も残さない。
署名する場合は、repositoryとbuild出力の外にあるfileへのpathを`MSD_RAUC_RELEASE_CERT`と`MSD_RAUC_SIGNING_KEY`へ渡す。
この三つはbuild時のpathであり、Secretに保存するPEM本文とは異なる。containerへの安全な読取り専用mountは署名管理者が用意する。
公開CAがないのにrelease用入力だけを指定した場合や、証明書と鍵が一致しない場合は失敗する。

dev bundleだけを作り直す例は次のとおり。

```sh
MSD_DEV_IMAGE=msd-dev:work-rauc docker/msd-dev python3 board/cardputerzero/tools/rauc-pki.py \
  --openssl /work/output/host/bin/openssl bundle --base /work/output \
  --target /work/output/target --images /work/output/images --rauc /work/output/host/bin/rauc
```

post-buildはtarget、post-imageはimages全体と署名前の内容を検査し、PEM秘密鍵を見つけると拒否する。
秘密鍵はbundleの入力へコピーせず、CMSには公開証明書だけを入れる。圧縮済みrootfsの検査は、その生成元targetの検査と組み合わせる。

dev release証明書は、provision時に残り30日以内なら鍵とともに発行し直す。期限に余裕がある間は同じ鍵と証明書を再利用する。
ただし、CAの更新が中断して旧CAの証明書が残っている場合は、期限に関係なくrelease鍵と証明書を発行し直す。
dev CAは、新leafの365日と更新猶予30日を確保するため、残り395日以内ならCA鍵・CA証明書・leafを作り直す。
CAの更新後は以前のdev bundleを新CAで検証できないため、rootfsとbundleを再buildする。単独のbundle生成ではCAを更新しない。
これは開発用だけの処理であり、公開CAを指定したrelease buildやofflineの本番CA・release証明書を自動更新しない。

## 公開証明書とproductionの署名

公開情報は`board/cardputerzero/keys/rauc-ca.pem`と`board/cardputerzero/keys/rauc-release.pem`である。
利用者がofflineで発行・照合した両公開fileをbyte一致で配置した。固定OpenSSL 3.5.9でもchain、codeSigning用途、ML-DSA-87の公開鍵・署名算法を確認した。
`tests/rauc-pki`は両証明書のDERのSHA-512を固定し、本番公開証明書の受入れとP-256・混在・dev trustの拒否を検査する。公開証明書の登録による停止は解消したが、Secretとの不一致や不正なtrustを許すものではない。dev鍵へ代替しない。

| 公開証明書 | 有効期間（UTC） | 制約 |
|---|---|---|
| root CA | 2026-12-07 11:39:26〜2036-12-04 11:39:26 | ML-DSA-87、CA:TRUE、pathlen:0 |
| release | 2026-12-07 11:41:42〜2027-12-07 11:41:42 | ML-DSA-87、CA:FALSE、codeSigning |

root CAのSHA-512 fingerprint:
`A5:C4:DD:03:C7:A9:B3:66:9E:EE:60:27:C8:66:A1:E4:6A:EF:FD:54:6B:43:E9:50:12:E1:08:44:B5:1C:1C:62:8A:0B:3D:7D:44:CD:00:22:DD:BC:03:F5:9A:A6:D7:73:F2:B5:72:F9:78:97:F0:00:15:12:56:EE:7C:98:F0:D8`

releaseのSHA-512 fingerprint:
`34:6B:AC:D3:C3:70:EA:E2:68:F7:20:83:FC:4C:97:15:C7:F8:FA:17:8C:A5:FA:B6:E3:4E:BE:59:ED:D2:8C:B2:2F:F6:DB:4E:7D:DB:C0:1B:3E:DD:EE:D8:F0:98:08:CA:3D:9A:64:90:A9:B2:47:11:FF:46:4E:2D:83:C4:9D:89`

更新時も両公開証明書のfingerprintを別経路で照合し、秘密鍵なしで公開情報だけをcommitする。
本番root秘密鍵を受領したりGitHubへ登録したりはしない。
週次workflowは公開release証明書がなければ成功して何もしない。残り30日以内と期限切れを通知し、同じ期限のIssueは閉じたものも含めて重複作成しない。
未登録・workflow停止・GitHub障害時は通知されないため、offlineの管理台帳にも期限と担当者を記録する。

以前の二つのSecretの登録申告は、新ML-DSA-87鍵への切替え完了を意味しない。公開証明書の照合後、利用者が対応する組で次の二つを差し替える。値をこちらから確認したという意味ではない。
登録先はEnvironment `production`に限定し、repositoryやOrganizationのSecretには登録しない。

```sh
gh secret set MSD_RAUC_SIGNING_KEY --env production --repo uist1idrju3i/MSD-Linux < "$RELEASE/release.key"
gh secret set MSD_RAUC_RELEASE_CERT --env production --repo uist1idrju3i/MSD-Linux < "$RELEASE/release.pem"
```

`release-sign.yml`のrelease経路は利用者が作るversion tagで動く。mainの未tag commitからの手動確認は別jobである。
build jobは共通で公開CAだけを指定し、dev鍵なし・由来releaseを確認する。
production承認後の`sign`又は`signing-check` jobだけが二つのSecretを受け、鍵と証明書の一時fileをRUNNER_TEMPに0600で置く。
Secretの証明書を正規化したPEMがcommit済みの証明書と一致し、秘密鍵から導いた公開鍵も一致することを検査する。改行の表現差以外の別証明書へ代替しない。
署名後はcommit済みCAとcodesign用途検査・署名時刻検査を使うrauc infoを通す。失敗したbundleは配布しない。
一時fileはalwaysの後始末で削除し、署名前の入力と署名後の出力にもPEM秘密鍵が残っていないことを検査する。

### sign jobのhost RAUC

| 方法 | 採否と理由 |
|---|---|
| 同じbuild jobのhost RAUCを渡す | 採用。digest指定patch済み1.15.2、OpenSSL 3.5.10、mksquashfsとBuildroot hostの共有libraryをruntimeへ複製する。鍵はbuildへ渡さない |
| sign jobでhost RAUCを再buildする | 今回は不採用。依存も含む二重buildと15分のsign job制限を避ける |
| runnerのRAUCや別のOCIを導入する | 今回は不採用。固定版・既存optionとの不一致や新しい依存を増やさない |

buildとsignは同じsourceの開発OCIを使い、runtimeのsystem libraryとの互換性を保つ。
runtimeの作成時にBuildroot固定版のhost-patchelfを使い、ELFのRPATHをbinaryは`$ORIGIN/../lib`、libraryは`$ORIGIN`に変える。元のbuildのlibraryを許可するだけの修正はしない。
patchelfはruntimeの作成だけに使い、sign jobには渡さない。無変更の絶対RPATHを許す案は再配置を満たさず、sign側の再buildは二重buildになるため採用しない。
sign jobは同じartifactのOpenSSL 3.5.10、RAUC 1.15.2と`--signing-digest`の有無を検査し、署名時には必ず`--signing-digest=sha512`を渡す。
mksquashfsがrootfs用sort wrapperに置き換わっている場合は、元のmksquashfs.origのELFを渡し、build treeへの絶対pathを持ち込まない。
同一runのartifact名、COMMIT、各fileのSHA256SUMS、その一覧自体のbuild outputのhashを署名前に照合する。
artifactで失われる実行権限はhash照合後に復元する。runtimeは署名入力と同じくbuild jobの成果物を信頼する設計であり、独立したtoolchainの証明を追加したものではない。
署名scriptは`.github/scripts/rauc-release.py`である。署名jobのSecretはそのstepだけに渡し、containerへは一時directoryをmountする。鍵のPEM本文をcontainerの環境変数へ転送しない。
tag経路の署名済みartifactは.raucb、COMMIT、SHA256SUMSだけであり、旧tarを含まない。
手動確認は製品とは異なるcompatibleで署名し、bundleは削除して公開しない。公開fingerprint・CMS検証ログとbundleのSHA-256・sizeを1日保持する。[実行・取得手順](RELEASE-SIGNING.md#tagを作らない本番署名確認)を参照する。
焼き直し用sdcard.img.xzはunsigned build artifactに残すが、SD image全体を署名した意味ではない。

## 年次更新

期限の1か月前にoffline機で新しいrelease鍵と365日証明書を発行し、公開証明書とEnvironment `production`の二つのSecretを更新する。
公開証明書と固定fingerprintの試験を更新するPRも作る。公開fileとSecretの証明書が異なる間は署名jobが失敗するため、組にして切り替える。
新bundleのhost検証とtarget検証が完了するまで旧署名環境を破棄しない。root CAが同じならCAを入れ替える必要はない。
`use-bundle-signing-time=true`により、期限後も有効期間中の署名は受理できる。期限到来だけで既存bundleを失効させる運用ではない。

## 漏洩・紛失と復旧

release鍵の漏洩が疑われたら署名と配信を停止し、Environment `production`の該当Secretを削除する。
GitHubの操作履歴と配布物を調べ、offlineで新しいrelease鍵と証明書を発行し、Secretは同じEnvironmentにだけ登録する。
新証明書の発行やasset削除だけでは、保存済みの旧署名を拒否できない。漏洩鍵では過去の署名時刻も作れるため、期限検査だけでは防げない。
④aはCRL配布・失効・旧leafだけの拒否を実装していない。漏洩時は新CAへの切替えを含むtrust更新と、信頼できる既存の復旧経路によるimage交換を管理者が判断する。
その切替えの実装と実機復旧の検証は、今回の合格範囲には含めない。writerをRAUCへ切り替えたことを、将来の失効機構が完成した意味に読み替えない。

root秘密鍵の漏洩は同じCA配下のrelease鍵の交換では回復できない。旧CAを廃止し、新CAをofflineで作り、安全な復旧経路から信頼設定を交換する。
root鍵やpassphraseを紛失したら、検証済みのoffline backupから復旧する。backupもなければ新CAへの切替えが必要である。
担当者・backup保管場所・fingerprint・更新期限・実機復旧の結果は、秘密値を含めず組織の管理台帳へ残す。
