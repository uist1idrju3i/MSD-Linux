# RAUC streamingのTLS group指定

[option索引](README.md) / [更新入口](../../design/rauc-update-entry.md) /
[実験記録](../../experiments/2026-12-08-rauc-tls-groups.md)

## 対象と採用方式

利用者のQ2決定を製品のHTTPS更新へ適用する。
RAUC 1.15.2、固定Buildrootのlibcurl 8.23.0、OpenSSL 3.5.10を維持し、依存の更新は行わない。
製品の経路は`msd-rauc-update`からRAUCのstreaming子process、
`src/nbd.c`のcurl easy handle、libcurlのOpenSSL backendである。
`src/network.c`の全量取得は製品では使わない。
独立curl CLIや別downloaderは追加しない。

| 方法 | 固定版での到達性・範囲 | 採否 |
|---|---|---|
| system `openssl.cnf`の`Groups` | libcurlは`OPENSSL_INIT_LOAD_CONFIG`を指定するため、SSL_CTXのsystem_defaultへ到達する。ただしapplicationが上書きでき、同じ設定を読むopenssl CLIや将来のEAP-TLS等にも影響する | 不採用。他consumerの要件を更新clientへ巻き込まない |
| `CURLOPT_SSL_EC_CURVES` | libcurlは接続時に`SSL_CTX_set1_curves_list`へ渡す。固定OpenSSLではhybridを含むgroup listとして扱う。easy handleごとの指定なのでredirect先にも同じ制限で接続する | 採用。RAUC patchで各streaming handleへ固定文字列を渡す |
| `CURLOPT_SSL_CTX_FUNCTION`の独自callback | SSL_CTXへ直接設定可能だがbackend依存のcallbackと追加codeが必要 | 不採用。既存の専用optionで足りる |
| libraryのDEFAULT変更・独自download | 全consumerに広がる、又はwriter前の取得経路とRAM消費を変える | 不採用。今回の範囲外 |

一次資料は[libcurl option](https://curl.se/libcurl/c/CURLOPT_SSL_EC_CURVES.html)、
[OpenSSL group list](https://docs.openssl.org/3.5/man3/SSL_CTX_set1_groups/)、
[system設定](https://docs.openssl.org/3.5/man3/SSL_CTX_config/)。
固定sourceのRAUC `src/nbd.c`、libcurl `lib/vtls/openssl.c`の初期化とcurves適用も照合する。
host接続試験ではsystem Groupsだけの対照とhandleによる上書きを分ける。

## listと互換性

```text
SecP384r1MLKEM1024:X25519MLKEM768:secp384r1:X25519:secp256r1
```

先頭2件は承認済みのhybrid順である。
古典部分はP-384を先にし、既存のP-384以上を優先する文書方針とそろえる。
次に広く使われるX25519、最後にP-256を残す。
これは全接続に192-bit以上を要求する意味ではなく、128-bit級のfallbackも利用者が認めた契約である。
P-521、X448、FFDHE、P-224は今回の明示listへ追加しない。
server側の優先設定までclientから強制するものではない。
TLS1.2のDHEやRSA鍵交換をcipher listから消す変更でもない。
group listだけで全TLS1.2鍵交換を制限したとは扱わず、
弱いgroupの拒否試験ではserverをECDHEだけに限定する。

`?`で未実装groupを無視せず、buildやproviderの欠落を接続失敗として扱う。
`*`を指定しないため、OpenSSLは先頭groupのkeyshareを先送する。
相手が別groupしか使えない場合はHRRと追加roundtripを伴い得る。
既定の2 keyshare送信とは違い、hybridの交換量とCPU費用も増え得る。
今回の機能試験からA53の速度・RAM・実networkの互換性は推定しない。

## option面と変更しない項目

RAUCの全18 Meson項目・Buildroot symbol・設定/CLI母集団は
[既存台帳](rauc.md#採否表と母集団)を再利用する。
今回はCLI、system.conf key、環境変数、Kconfig、Configure引数を増やさず、
runtime APIの固定policyだけを追加する。既存の全library APIの新たな棚卸しではない。

| 設定 | 既定・既存値 | 製品の判断 |
|---|---|---|
| RAUC `network` / `streaming` | 製品true、通常host false | 製品維持。接続試験用hostだけ両方true |
| `streaming_user` | nobody | 維持。TLS変更をR04の専用UID分離完了と扱わない |
| `BR2_PACKAGE_LIBCURL_OPENSSL` | y | 維持。他backend向けのfallbackを追加しない |
| `CURLOPT_SSL_EC_CURVES` | NULL、libraryの既定group | 上記listを各NBD transferで指定。利用可能なのはlibcurl 7.73.0以降 |
| `Groups` / `Curves` | system未指定、後者はOpenSSLの別名 | systemへは追加しない |
| `CipherString` | `DEFAULT:@SECLEVEL=2` | 維持。第三者証明書へ新しいPQC署名要件を課さない |
| `MinProtocol` | TLSv1.2 | 維持。hybridはTLS1.3、古典はTLS1.2/1.3で使用可能 |
| `Ciphersuites` / `CURLOPT_TLS13_CIPHERS` | 既定、未指定 | 維持 |
| `CURLOPT_SSL_CIPHER_LIST` / sigalgs | 上流の既定、追加指定なし | 維持。group変更をcipher・証明書署名・CMS変更と混同しない |
| `CURLOPT_SSL_VERIFYPEER` / `CURLOPT_SSL_VERIFYHOST` | 有効、hostname検証あり | 維持。誤CAも拒否試験する |
| `CURLOPT_CAINFO` / RAUC `tls-ca` | 製品CA bundle | 維持。CMS keyringとは別 |
| `OPENSSL_CONF` | libraryのsystem設定 | 製品入口へ新しい環境変数依存を追加しない。実験だけ製品設定の写しを指定 |

今回のpatchはRAUCのLGPL-2.1-or-later対象sourceに適用する製品policyである。
既存frameworkのformat・writer・licenseを変更せず、上流への提案・投稿は行わない。
