# Task 22：QEMUのseed生成を止めていた二つの原因

## 目的と判定

製品のイメージには手を加えず、時間切れの箇所と、期限を延長した先の失敗を分ける。
`full`と`smoke`を各1回生成する。初回と複製からの再起動で事実が一致し、同期、通常の
mount解除、暗号mapperの終了、QMPによる停止、manifestの再照合が全て通ることを
採用条件とする。試験の通過を確かめるための回数であり、性能の比較には使わない。

## 条件と診断値

- 基準: `0589d4480c601b4b5bd9097e746ed576a8e5d830`。
  開発構成のBuildroot 2026.11の成果物を、元の由来記録のまま再利用する。
- amd64 Linux上のrootless Dockerで、固定開発用イメージ
  `sha256:65bf99ae5cfff341fbb65599515a7b60f35be62c2094f9fb86ec50202b534b28`を使用。
  QEMU 11.1.3、`raspi3b`、1 GiB、TCG、`icount=off`。診断時は並列ビルドが終了済み。
- 製品起動CIは`raspi3ap`、512 MiB、`icount=off`、起動待ち600秒で、seed生成とは処理範囲が異なる。
  過去の[試験](2026-12-22-t41-qemu-icount.md)では`icount`を有効にしても600秒で時間切れになった。

| 診断試行 | 到達時刻（起動からの秒） | 結果 |
|---|---:|---|
| 既定600秒、両profile | 600 | 生成失敗。元の試行では段階を特定できず。 |
| smoke、認証前の手動起動 | 約305 | 512 MiBの空領域検査を終え、PIN入力へ到達。 |
| smoke、終了値を記録 | 420.3 / 574.7 / 736.8 / 736.9 | partition情報 / rootfs A / rootfs B / probe完了。 |
| smoke、解除を単独で試行 | — | `/etc`配下のmountが15件あり、`umount /etc`がbusy。解除の終了値1。 |

長時間の観察用試行は別試行で原因が判明したため中断した。資格情報とそのhashは収録しない。

## 変更と期限

既定600秒は起動から解除までの共通期限だった。起動900秒は初回login約398秒に対し2倍超、
probe 900秒は約320秒に対し2倍超とした。root確認とhelper転送は約9秒だったため120秒とした。
解除は旧処理で約0.3秒後に失敗し、成功時の基準値がなかったため、同期と通常の解除の上限を
暫定120秒とした。QMPの停止期限は従来の5秒を変えない。

`/proc/self/mountinfo`から`/etc`配下を抽出し、親より先に子を通常の`umount`で解除する。
probeと解除処理は固有の識別子付きで終了値を返す。非ゼロはその場で失敗とし、終了値が0でも
probe完了または解除成功の印がなければ拒否する。

修正後の最初の2試行はrootless Dockerの再起動で中断した。再起動後は両profileの初回と
cold bootが完了したが、実serialの診断用JSONが公開先に残り、manifestの構成検査が
`seed_bundle_members`で拒否した。診断用JSONにも従来どおり資格情報検査を行い、検査後に
その2ファイルだけを取り除く。公開前にも検証側と同じファイル一覧を照合する。
最初の生成物は承認用のseedとして使わない。

## 再現手順

[seed生成と照合の手順](../design/fs-compare-seed.md)の`plan`、`create`、`verify`を
`full`と`smoke`に対して実行する。ホスト試験は`tests/fs-compare-v2/run.sh`。
QEMUの結果は実機や実SDの受入れを意味しない。承認用smoke planは実行しない。

## 生成と独立した照合の結果

生成時の試験器は `b7314284c464647b2197c8a43e887ed9d920a222`。QEMU実行ファイルの
SHA-256は `2eff884d459da3b0253f5dd066736f9a07adbcfba725c5c276f0eb247268c936`、
buildの由来記録のSHA-256は
`8ad1778e92bd6d8db9d608226931a915a60bcc5b3689acd8f39f0f0fb8ac6b22`。

両profileで初回とcold bootの事実が一致した。各回で認証・通常のmount解除・QMP停止・
プロセスの回収が成功し、終了値は0だった。公開後に別コマンドで`verify`を実行し、
8 GiBのイメージとmanifestのSHA-256を再計算した。次の値は資格情報のhashではない。

| profile | イメージのSHA-256 | manifestのSHA-256 |
|---|---|---|
| full | `161c9eb447d9c050d5c23d7e82457ad200471e97abc8716308841c9567d83287` | `3b7cc7112f0a313ed060228df02bb09fdc28fa8df07b3a4a75be05289695748b` |
| smoke | `8ed239f2582b7bde6cae256386ee3f01a423be86a80e504b2628590e5147fd04` | `f7d7f346af126c5fc39617408cd8a2851d24f0e88dd28b3c5c80b53560ef16fa` |

固定開発用イメージ内のホスト試験は209件が通過した。seedを使うsmoke試行は未実施。
