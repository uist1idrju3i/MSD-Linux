# NTPsecの採用とoption

[索引](README.md)へ戻る。

## 対象と比較

利用者がNTPsecを選択した。固定Buildroot 2026.11のNTPsec 1.2.6を使う。
時刻clientは4 operatorの認証済み応答から3つ以上を必要とし、平文fallbackをしない。
CAは製品trust store、TLS下限は1.3とする。

| 候補 | 採否と理由 |
|---|---|
| NTPsec 1.2.6 | 採用。C製ntpd、NTS、minsane、Linux capability降格、seccompを備える |
| chrony | NTSと権限分離を備える代替。今回は利用者がNTPsecを選択したため不採用 |
| BusyBox ntpd | 小さいがNTSを満たさず不採用 |
| 自作NTS・選択器 | 暗号protocol・clock discipline・falseticker処理を再実装しない |

## buildとruntimeの区別

[全build option](nts-build-options.csv)は一次資料のhelp tokenとBuildrootの全Kconfig symbolを照合する。
`meaning_upstream`はhelpの原文引用である。汎用のAutoconf構文例は実optionではないため除く。
NTPsec固有のoptionは`wafhelpers/options.py`、文書optionは`wafhelpers/asciidoc.py`も読む。
明記のない既定値は推測で補わず、最終configure logで採用値を確認する。

Buildroot recipeはPython3・libcap・OpenSSLを選択する。
製品側の`msd-ntpsec` recipeは同じversion・archive・license宣言を参照し、
`--enable-pylib=none`を渡してCのntpdだけを配送する。
標準のNTPSEC Kconfigを選択せず、build時のhost-python3だけを必要とする。
target Python3を選択しないので、選択済みpackageのfileを後から消す方法ではない。
ntpq・ntpmon・ntpleapfetchはtargetへ入れない。ntpqはhost測定だけに使う。
最終targetにPython fileは0、ntpqもない。変更前もPythonは0なので、除去ではなく追加の回避である。
標準recipeでPythonを含めた比較imageはbuildしていない。

NTSはbuildで有効にするだけでは使われない。4つすべてのserver行に`nts`を指定する。
1.2.6の`nts_client.c:make_ssl_client_ctx()`は`nts_load_versions()`と
`nts_load_ecdhcurves()`を呼び、後者は`SSL_CTX_set1_groups_list()`へ設定値を渡す。
指定順は`SecP384r1MLKEM1024:X25519MLKEM768:secp384r1:X25519:secp256r1`とする。
client cookieはpeerのRAM構造体に保持する。server用cookie keyの永続化とは区別する。

## 権限と追加依存

upstreamの降格後capabilityはSYS_NICE・SYS_TIME・動的interface用NET_BIND_SERVICEである。
SYS_NICEは製品では外部patchで外し、通常のscheduler優先度で動かす。
NET_ADMINは起動launcherのfirewall検査にだけ必要で、ntpdへ渡さない。

libseccompの固定recipeは2.6.1だが、上流2.6.2にはBPF生成など4件のsecurity修正がある。
全差分とadvisoryを確認し、外部patchで4修正と回帰試験をbackportした。
hostの上流回帰は7,973件成功、89件skip。targetへのpatch適用とbuildも完了した。
NTPsec固有の実到達性は未確認であり、CVE名だけから製品での迂回成立を断定しない。
libseccompはLGPL-2.1、NTPsecはrecipe記載の複数licenseである。legal-infoで原文hashを照合する。

## 製品の実行時設定

| option | 上流の既定値・固定版 | 製品の扱い・理由と影響 |
|---|---|---|
| `server ... nts iburst` | NTSはpeerごとの明示指定。1.2.6で使用可 | 4 operatorすべてを認証。iburstで初期sampleを得る。平文peer・pool・refclockを加えない |
| `tos minsane` | 既定1、1.2.6で使用可 | 3を固定。3つの独立した運用者からの候補が揃わなければ選択しない |
| `nts ca` | system default CA、1.2.6で使用可 | 製品CA bundleを明示。`noval`を使わずhostname・期限を検証 |
| `nts mintls` | OpenSSL側の下限に依存、1.2.6で使用可 | NTS contextだけTLS 1.3を要求。他applicationのTLS設定は変えない |
| `nts tlsecdhcurves` | 未指定ならOpenSSL側、1.2.6で使用可 | 利用者指定のhybrid優先list。製品とhostのOpenSSL 3.5.10でlist設定に成功 |
| `nts cookie` | server用keyの既定pathあり、1.2.6で使用可 | /runへ変更。client cookieはprocessのRAM、serverは無効 |
| `driftfile`・`logfile`・`statsdir` | pathは指定に従う。statsdir既定は/var/NTP | すべて/run。統計無効に加え、将来の誤設定でもSD pathを既定に残さない |
| `disable monitor stats` | default restrictionのlimitedがmonitorを要求する | `unrestrict default limited`と組み合わせMRU・統計を止める。nopeerは上流が無視する廃止flagなので使わない |
| `restrict default nomodify noquery` | noquery・limitedを含む既定restrictionあり | remote mode6照会・変更を拒否。localhost照会は許可するがntpqは配送しない |
| `-n -g -u ntp:ntp -c ... -p ...` | daemon化、UIDは起動者、1000秒panic上限 | 前景で限定RAM logへ出力、専用UIDへ降格。`-g`は認証後の初回大補正だけを許可し、初期TLSの証明書時刻を緩めない |

## 一次資料

- [NTPsec 1.2.6 source](https://gitlab.com/NTPsec/ntpsec/-/tree/NTPsec_1_2_6)
- [Buildroot NTPsec recipe](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/package/ntpsec/ntpsec.mk)
- [Buildroot libseccomp recipe](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/package/libseccomp/libseccomp.mk)
- [libseccomp 2.6.2と全変更](https://github.com/seccomp/libseccomp/releases/tag/v2.6.2)
- [設定とtime trust](../../design/time-sync.md)
