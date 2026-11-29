# RAUCのCAとrelease証明書

[文書の案内](README.md) / [導入契約](design/rauc-update-contract.md) /
[P-256の検証記録](experiments/2026-11-29-rauc-pki.md)

④aではP-256の公開CAをimageへ入れ、開発用bundleを生成する。正式なwriterは引き続きmsd-updateである。
`release-sign.yml`と既存Ed25519署名は変更しない。Secretの登録とrelease workflowへの接続は④b、橋渡し・排他・版の永続下限は④cで扱う。

## 保管するもの

| 対象 | 保管先と権限 |
|---|---|
| 本番root CAの秘密鍵 | offline機だけ。暗号化PEMと別保管のpassphrase、暗号化したbackup。GitHubとbuild出力へ渡さない |
| 本番release秘密鍵 | 発行先のrepository外のdirectory。0600。移送後はrelease用Secretだけへ登録する。targetと配布物へ渡さない |
| CAとrelease証明書 | 公開情報。CAのfingerprintをofflineの記録と照合してからrepositoryへ登録する |
| dev CAとdev releaseの秘密鍵 | gitignore済みの`$BASE_DIR/msd-rauc-dev/`だけ。directoryは0700、秘密鍵は0600。再署名用に再利用する |

本番用の鍵とdev鍵を流用しない。通常のbuildはdevであり、本番用のtrustを表さない。
RAUCの由来はtargetの`/usr/lib/rauc/key-origin`へ`dev`または`release`として記録する。
旧Ed25519の`/usr/share/msd-update/key-origin`とは別の記録である。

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
FAT imageのbyte列は変えず、旧tarのboot.vfatという名前も変えない。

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

## ④bで行うSecret登録と年次更新

repositoryへ置く公開情報の予定pathは`board/cardputerzero/keys/rauc-ca.pem`と`rauc-release.pem`である。
実際の本番証明書は利用者が用意し、公開CAのfingerprintを確認してからcommitする。④aには本番証明書を含めない。
週次workflowは公開release証明書がなければ成功して何もしない。残り30日以内と期限切れを通知し、同じ期限のIssueは閉じたものも含めて重複作成しない。
未登録・workflow停止・GitHub障害時は通知されないため、offlineの管理台帳にも期限と担当者を記録する。

④bで利用者が行う登録は、署名管理用のonline機で次の二つだけとする。④aのworkflowはまだ使用しない。
今のEd25519と同じくEnvironment `production`に限定し、repositoryやOrganizationのSecretには登録しない。

```sh
gh secret set MSD_RAUC_SIGNING_KEY --env production --repo uist1idrju3i/MSD-Linux < "$RELEASE/release.key"
gh secret set MSD_RAUC_RELEASE_CERT --env production --repo uist1idrju3i/MSD-Linux < "$RELEASE/release.pem"
```

期限の1か月前にoffline機で新しいrelease鍵と365日証明書を発行し、公開証明書とEnvironment `production`の二つのSecretを更新する。
新bundleのhost検証とtarget検証が完了するまで旧署名環境を破棄しない。root CAが同じならCAを入れ替える必要はない。
`use-bundle-signing-time=true`により、期限後も有効期間中の署名は受理できる。期限到来だけで既存bundleを失効させる運用ではない。

## 漏洩・紛失と復旧

release鍵の漏洩が疑われたら署名と配信を停止し、Environment `production`の該当Secretを削除する。
GitHubの操作履歴と配布物を調べ、offlineで新しいrelease鍵と証明書を発行し、Secretは同じEnvironmentにだけ登録する。
新証明書の発行やasset削除だけでは、保存済みの旧署名を拒否できない。漏洩鍵では過去の署名時刻も作れるため、期限検査だけでは防げない。
④aはCRL配布・失効・旧leafだけの拒否を実装していない。漏洩時は新CAへの切替えを含むtrust更新と、信頼できる既存の復旧経路によるimage交換を管理者が判断する。
その切替えの実装と実機復旧の検証は、今回の合格範囲には含めない。writerがmsd-updateであることを、将来のRAUC失効機構が完成した意味に読み替えない。

root秘密鍵の漏洩は同じCA配下のrelease鍵の交換では回復できない。旧CAを廃止し、新CAをofflineで作り、安全な復旧経路から信頼設定を交換する。
root鍵やpassphraseを紛失したら、検証済みのoffline backupから復旧する。backupもなければ新CAへの切替えが必要である。
担当者・backup保管場所・fingerprint・更新期限・実機復旧の結果は、秘密値を含めず組織の管理台帳へ残す。
