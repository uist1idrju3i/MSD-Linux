# RAUC streamingのTLS hybrid group優先

## 計画と合格条件

基準はmain `edd1c4316fc6f3cebb5d3a55c9bf718f2bd959e8`。
RAUC 1.15.2、OpenSSL 3.5.10、Buildroot 2026.11を維持する。
利用者の決定に従い、SecP384r1MLKEM1024、X25519MLKEM768、
secp384r1、X25519、secp256r1の順を指定する。
SECLEVEL=2、CA・hostname・期限検証、cipher設定は変更しない。

systemのGroupsとcurl handleのCURLOPT_SSL_EC_CURVESを比較する。
RAUCの実handleへ適用でき、他toolを変えない後者を第一候補とする。
hostは製品と同じRAUC patch・libcurl/OpenSSLを使い、network/streamingを有効にする。
OpenSSL s_serverに各hybridだけ、古典だけ、両hybrid、禁止groupだけを提示させる。
serverが記録する交渉groupとTLS失敗を判定し、単なるclient設定表示では合格にしない。
CA不一致も拒否する。system Groupsだけの対照と、handle指定による上書きを比較する。
鍵は使い捨てでRAMへ置き、証拠archiveへ秘密鍵を含めない。

各条件1回の機能成立試験であり、性能を比較しない。
製品は既存main出力の独立したwarm copyからRAUCを再buildし、
QEMUのA/B fresh・restartを確認する。実機・実network性能は対象外。
出力は独立directoryへexclusive作成し、失敗試行も残す。
結果・版・binary/input hash・制限は実行後に追記する。

## 予備試行と計測器の修正

初回run01はrootless Dockerのroot UIDとcap-drop ALLの組合せで、
RAUC子のsetgroupsが拒否され、TLSまで到達しなかった。
同じ環境のtransport suiteも同じ理由で失敗した。
daemonを特権化せず、以後のhost試験は`MSD_DEV_ROOTLESS=0`で明示的に非root UIDを使う。
これは製品のnobody設定を変更するものではない。
product buildとQEMUはこのsetgroups経路を通らない。

run02は接続・CA/名前検証・SecP384r1MLKEM1024の交渉に成功したが、
s_serverの`-www -brief`がserver logへsummaryを出さず、集計を失敗とした。
負の対照ではなく計測器の問題である。以後はlibcurlが実SSL接続から取得した
`SSL connection using`のgroup欄を読む。設定・supported_groups一覧を成功の証拠にしない。
別のopenssl s_client対照は実接続のPeer Temp Keyを使う。
この修正とparserの正負試験を追加してから、独立したrun03で全条件を実行する。

run03はOpenSSLの`x25519`という表示を大文字の期待名と比べて失敗した。
alias正規化だけを直し、製品policyは変更しなかった。
run04はhybridと古典の6条件を通過したが、P-224 serverがTLS1.2のDHE cipherへ
fallbackしたため、group拒否の負の対照として不適切だった。
client logに`DHE-RSA-AES256-GCM-SHA384 / [blank]`が残る。
run05では負の対照のserverだけECDHE-RSA-AES256-GCM-SHA384へ限定する。
製品cipherは変更しない。P-224を明示したs_client対照でも同じserverを使う。

run05では誤CAのときもKEXのgroupが表示された。
KEX成立と証明書認証成功を混同した判定だったため、誤CAは明示的な検証errorと
HTTP GETが出ないことを条件に直した。run06では11条件すべてが成立した。
予備試行の既成功値を消したり、製品の接続失敗として集計したりしない。

## 入力・構築条件

host・productとも`output-kernel-hardening-main/build-main`の独立したwarm copyを使った。
toolchain、kernel、OpenSSL等のcacheを再利用し、cold build時間の比較はしない。
初回はcopy終了前にbuildを開始したため停止し、copy終了後にRAUCをdircleanしてやり直した。
最終productは`output-rauc-tls-product`、hostは`output-rauc-tls-host`である。
product build終了値は0。kernel configとopenssl.cnfは基準と全byte一致した。
各入力・最終binary・image・runnerのSHA-256は
[metadata](2026-12-08-rauc-tls-groups.metadata.json)に記載する。

実使用版はRAUC 1.15.2、libcurl 8.23.0、OpenSSL 3.5.10。
hostのlddでもlibcurlとlibssl/libcryptoの参照先を確認した。
hostは実験用にnetwork/streaming/createを有効にし、libcurlのprotocolも製品より多い。
製品と同じpatchとOpenSSL backendのhandle設定を使うが、ARM binaryのTLS通信ではない。
hostのNBD子は非root UID 1001であり、製品のrootからnobodyへの移行の実測ではない。

**build出力は配布禁止**。基準から開発用の使い捨てPKIも継承している。
rootfsのCAは登録済み本番公開CAとは異なる。release用のguardを回避していない。
既定recipeが作る開発署名bundleも、本番署名・更新受入れの証拠には使わない。
TLSのsystem CA bundleとCMSの開発CAは別であり、今回どちらも変更していない。

## 結果

全試行・失敗は[CSV](2026-12-08-rauc-tls-groups.csv)へ保存した。
成功したTLS条件でもs_serverは意図的にHTTP 200を返すため、
RAUC info自体はRange非対応で終了1になる。
TLS成功は交渉group、証明書検証、HTTP到達で判断し、bundle検証成功と呼ばない。

| run06のserver条件 | 実接続の結果 |
|---|---|
| SecP384r1MLKEM1024だけ | 同group |
| X25519MLKEM768だけ | 同group |
| hybridのserver listを逆順 | SecP384r1MLKEM1024 |
| X25519・P-256・P-384を逆順 | P-384 |
| X25519だけ / P-256だけ | それぞれの古典group |
| TLS1.2・ECDHE・P-224だけ | RAUCはTLS失敗。P-224を明示したs_clientは成功し、server自体の不備を除外 |
| 誤CA | 自己署名証明書の検証error、HTTP GETなし |
| system Groups=P-256、s_client | SecP384r1MLKEM1024だけのserverへ失敗 |
| 同じsystem Groups、patch適用RAUC | SecP384r1MLKEM1024で成功。handle指定の到達とsystem設定との差を確認 |

関連transport試験は10件、160.236秒で終了0。
HTTPS redirect、HTTP redirect拒否、Range 206、403、429の秒数/HTTP-date、
低速・stall、誤CA、manifest差替え後のslot無書込みも確認した。
最終parser/policy試験3件、既存backend 82件（1 skip）、
buildroot 33件も終了0。全update suiteはnetwork指定なしで既存の7 skipを含む。

QEMUはA/Bを並行実行し、各fresh/restartを1回ずつ確認した。
4 processすべてQMP quit・終了0・reap済み、fallbackなし。

| slot | fresh ready | restart ready | driver終了値 |
|---|---:|---:|---:|
| A / p5 | 412秒 | 40秒 | 0 |
| B / p6 | 409秒 | 40秒 | 0 |

これは通常bootとmodule/login markerの回帰確認であり、
QEMU内のHTTPS install、firmware tryboot、実機、LCD/keyboard/I2C、実電源断は未確認。
速度比較・WAN endpoint対応・全middleboxでの接続保証には使わない。

## 再現手順

既存出力を上書きせず、新しいOとログ名を使う。
通常製品buildは`msd_cardputerzero_defconfig`と既存のBuildroot手順を使い、
warm copyなら`rauc-dirclean`後に全imageを再生成する。
hostだけ以下のmake引数でnetworkを有効にした。

```sh
docker/msd-dev make -C output-rauc-tls-host host-rauc-dirclean
docker/msd-dev make -C output-rauc-tls-host BR2_JLEVEL=4 NINJA_OPTS=-j4 host-rauc \
  'HOST_RAUC_CONF_OPTS=-Djson=enabled -Dnetwork=true -Dstreaming=true -Dservice=false -Dtests=false -Dpkcs11_engine=false -Dgpt=disabled' \
  'HOST_RAUC_DEPENDENCIES=host-json-glib host-pkgconf host-openssl host-libglib2 host-squashfs host-libcurl host-libnl'
MSD_DEV_ROOTLESS=0 docker/msd-dev python3 tests/rauc-update/tls-groups.py \
  --host /work/output-rauc-tls-host/host \
  --openssl-conf /work/output-rauc-tls-product/target/etc/ssl/openssl.cnf \
  --out /work/output-rauc-tls-probes/run06
OUTPUT_DIR="$PWD/output-rauc-tls-product" QEMU_LOG_DIR="$PWD/output-rauc-tls-qemu-a" \
  docker/msd-dev board/cardputerzero/qemu/test-boot.sh
OUTPUT_DIR="$PWD/output-rauc-tls-product" QEMU_LOG_DIR="$PWD/output-rauc-tls-qemu-b" \
  docker/msd-dev board/cardputerzero/qemu/test-ab.sh
```

rootless Dockerでは非rootが書ける出力directoryを先に用意する。
使い捨て秘密鍵はhost試験中の`/dev/shm`だけに作り、archiveへ入れない。
public CA・loopback URL・command・終了値・各失敗を含む生logは
[証拠archive](2026-12-08-rauc-tls-groups-evidence.tar.gz)に保存する。
archiveのSHA-256とmember hashはmetadataで照合する。
110 memberを再読込みして元fileと照合した。CSVは73行である。
予備run01〜05のrunnerは各時点のhashとlogを保存したが、sourceの写しは残していない。
最終run06のrunnerはrepoのfileとhashで固定した。
