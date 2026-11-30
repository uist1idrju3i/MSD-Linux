# RAUCのCAとrelease証明書

[文書の案内](README.md) / [導入契約](design/rauc-update-contract.md) /
[P-256の検証記録](experiments/2026-11-29-rauc-pki.md)

④aのdev署名に続き、④bでは公開CA・release証明書とproductionのSecretをrelease workflowへ接続する。
release workflowが署名・配布する更新物はRAUCの.raucbだけとし、Ed25519署名と旧tarの配布は行わない。旧版の端末はSD imageを焼き直す。
⑤bではRAUCを唯一のwriterとし、ローカルbundle用の更新入口を有効にした。
旧writer・Ed25519公開鍵・S99の旧確定経路・旧tar生成は撤去した。[端末の更新手順](UPDATE.md)を参照する。
⑥aの現在の入口は`msd-rauc-update install <local .raucb | https URL>`である。
URLの制限・同意・通信・中断は[更新入口の契約](design/rauc-update-entry.md)に従う。

将来は固定版の対応と製品での検証を条件に、root CAを含めML-DSA-87へ移行し、digestも最新化する。
対応の確認範囲、公開CAを届けるbundleとSD image焼き直しの未決事項は、[導入契約の移行計画](design/rauc-update-contract.md#将来計画-ml-dsa-87への移行)を参照する。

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

Python 3.9以降とP-256対応のOpenSSLを用意する。信頼できるsource一式をoffline機へ移し、scriptのhashを別経路で照合する。
以下の`SOURCE`はsource一式の根、`OFFLINE`はrepositoryとbuild出力の外にある保管先とする。
発行先directoryは新規に作る。既存の鍵を上書きしない。rootの作成と利用にはpassphraseをTTYで入力する。

```sh
umask 077
python3 "$SOURCE/board/cardputerzero/tools/rauc-pki.py" root "$OFFLINE/root-01"
python3 "$SOURCE/board/cardputerzero/tools/rauc-pki.py" issue \
  --ca "$OFFLINE/root-01" "$OFFLINE/release-01"
openssl x509 -in "$OFFLINE/root-01/ca.pem" -noout -fingerprint -sha256
openssl x509 -in "$OFFLINE/release-01/release.pem" -noout -dates -text
```

rootはP-256・SHA-256、有効期間3,650日、`CA:TRUE,pathlen:0`、keyUsageは`keyCertSign,cRLSign`で作る。
releaseは新しいP-256鍵、有効期間365日、`CA:FALSE`、`digitalSignature`、EKUの`codeSigning`で発行する。
rootの期限より先までreleaseを運用しない。rootを更新する場合は、既存端末が新CAを信頼するためのimage更新と復旧を先に計画する。
scriptはrepositoryとBuildroot出力への本番鍵の作成を拒否するが、保管先のbackupや移送の管理までは代行しない。

offline機から出すのは公開CA・公開release証明書と、そのrelease秘密鍵だけである。root秘密鍵とpassphraseは出さない。
release秘密鍵は暗号化した移送媒体等で署名管理者へ渡し、受領を確認して不要な移送用の写しを処分する。

## buildと開発用の再署名

公開CAを指定しなければ、post-buildがdev CA・release鍵と証明書を生成または再利用する。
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
利用者がofflineで発行した公開fileをbyte一致で配置し、証明書DERのSHA-256をhost testで固定する。
CAのfingerprintは`05:BF:B6:BA:F2:6D:06:99:E9:C3:79:79:B4:19:FB:E7:8B:33:E5:60:57:E8:D4:BC:EC:CE:FF:9D:EF:BE:86:65`である。
CAの期限は2036-11-26、release証明書の期限は2027-11-29である。root秘密鍵を受領したりGitHubへ登録したりはしていない。
週次workflowは公開release証明書がなければ成功して何もしない。残り30日以内と期限切れを通知し、同じ期限のIssueは閉じたものも含めて重複作成しない。
未登録・workflow停止・GitHub障害時は通知されないため、offlineの管理台帳にも期限と担当者を記録する。

利用者から次の二つを登録済みと申告されている。値やEnvironmentの保護設定をこちらから読み取ったという意味ではない。
登録先はEnvironment `production`に限定し、repositoryやOrganizationのSecretには登録しない。

```sh
gh secret set MSD_RAUC_SIGNING_KEY --env production --repo uist1idrju3i/MSD-Linux < "$RELEASE/release.key"
gh secret set MSD_RAUC_RELEASE_CERT --env production --repo uist1idrju3i/MSD-Linux < "$RELEASE/release.pem"
```

`release-sign.yml`は利用者が作るversion tagだけで動く。build jobは公開CAだけを指定し、dev鍵なし・由来releaseを確認する。
sign jobだけがproductionの二つのSecretを受け、鍵と証明書の一時fileをRUNNER_TEMPに0600で置く。
Secretの証明書を正規化したPEMがcommit済みの証明書と一致し、秘密鍵から導いた公開鍵も一致することを検査する。改行の表現差以外の別証明書へ代替しない。
署名後はcommit済みCAとcodesign用途検査・署名時刻検査を使うrauc infoを通す。失敗したbundleは配布しない。
一時fileはalwaysの後始末で削除し、署名前の入力と署名後の出力にもPEM秘密鍵が残っていないことを検査する。

### sign jobのhost RAUC

| 方法 | 採否と理由 |
|---|---|
| 同じbuild jobのhost RAUCを渡す | 採用。固定版1.15.2とmksquashfs、Buildroot hostの共有libraryだけをruntimeへ複製する。鍵はbuildへ渡さない |
| sign jobでhost RAUCを再buildする | 今回は不採用。依存も含む二重buildと15分のsign job制限を避ける |
| runnerのRAUCや別のOCIを導入する | 今回は不採用。固定版・既存optionとの不一致や新しい依存を増やさない |

buildとsignは同じsourceの開発OCIを使い、runtimeのsystem libraryとの互換性を保つ。
mksquashfsがrootfs用sort wrapperに置き換わっている場合は、元のmksquashfs.origのELFを渡し、build treeへの絶対pathを持ち込まない。
同一runのartifact名、COMMIT、各fileのSHA256SUMS、その一覧自体のbuild outputのhashを署名前に照合する。
artifactで失われる実行権限はhash照合後に復元する。runtimeは署名入力と同じくbuild jobの成果物を信頼する設計であり、独立したtoolchainの証明を追加したものではない。
署名scriptは`.github/scripts/rauc-release.py`である。署名jobのSecretはそのstepだけに渡し、containerへは一時directoryをmountする。鍵のPEM本文をcontainerの環境変数へ転送しない。
署名済みartifactは.raucb、COMMIT、SHA256SUMSだけであり、旧tarを含まない。焼き直し用sdcard.img.xzはunsigned build artifactに残すが、SD image全体を署名した意味ではない。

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
