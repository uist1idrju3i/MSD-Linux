# Buildroot 2026.11のhost package最終監査

[Buildroot監査](buildroot.md) / [SDK監査](buildroot-202611-sdk.md) / [採否の設定表](../component-options/buildroot-202611.md)

baselineと更新後のhost-manifestを全件照合した。追加・削除はなく、
Buildroot自身と下記16 packageの版が変わった。
SDK内包物とは別の母集団である。例えばSDK Python 3.14.7とBuildrootの
host Pythonを同じcomponentと数えない。版不変のjson-c等に新しい版間隔はない。

取得済み`review-host-*.txt`、Meson/lzipの更新資料、OpenSSLの保守記録の
旧版より後から採用版までを対象に確認した。
全sourceの内包依存・著作権行や全commitを監査したとの意味ではない。

| package・旧版 → 新版 | security・修正と互換性 | 新機能・option・既定値の採否 |
|---|---|---|
| ccache 4.13.6 → 4.14.3 | assembler incbin macro、GCC PCH fallback、manifest照合、closed stderr、Windows応答file等を修正 | C23 embed検出を含む安全側のcache判定を採用。remote helper・新layout・dry-run・SARIFは要求せず既存local cacheを維持 |
| xxhash 0.8.3 → 0.8.4 | 非整列pointer・platform/compiler互換性とhash実装を修正。既存形式を別algorithmへ置換しない | 新しいCPU最適化や計測を独自指定しない |
| zstd 1.5.7 → 1.6.0 | OOB・UAF・不正stream・multithread・未初期化data等の修正とAPI整理を採用。legacy format既定無効を記録 | 過去形式の入力を追加せずrecipeを維持。pzstd等の新用途や別圧縮方式を製品に導入しない |
| Meson 1.11.1 → 1.12.1 | compiler/linker検出、cross build、dependency探索と生成処理を修正 | 新language・backend・診断optionを指定せず既存のBuildroot Meson backendを使用 |
| installer 1.0.0 → 1.1.0 | wheel配置・metadata・script生成の互換性修正を採用 | 新しい環境変数や別のinstall schemeを指定せずBuildrootのhost prefixを維持 |
| packaging 26.2 → 26.3 | specifier・marker・metadata検証の変更と互換性修正を採用 | VersionRange、metadata 2.6、parse_tagのlimit、sdist preferenceは製品consumerへ追加しない |
| pypa-build 1.3.0 → 1.6.1 | Python最低要件、backend/metadata・error path修正。隔離しないPEP 517 buildを維持 | machine-readable report、sdist、quiet/metadata/build constraintsを新たに指定しない。network installerを導入しない |
| pyproject-hooks 1.2.0 → 1.3.3 | backend path検査・例外・警告を修正。1.3.3はcode変更でなく版同期。runnerをthread-safeと仮定しない | 別backendや並列hook呼出を導入しない |
| setuptools 80.9.0 → 84.2.1 | pkg_resources等の廃止、dry-run削除、metadata/marker、free-threaded wheel tag・stable ABIの処理を確認 | Python 3.14と既存backendを維持しfull buildで確認。旧APIを戻すpatch、新しい配布形式は追加しない |
| wheel 0.47.0 → 0.48.0 | archive path traversal防止、ZIP64変換、metadataの修正を採用 | local-versionを使わず既存の版とwheel構築方式を維持 |
| OpenSSL 3.5.9 → 3.5.10 | 保守記録のsecurity/互換性分類に従う。Configureはbyte一致。ML-DSA-87とhybrid groupをprobeしhost署名suiteを実行 | SHA-512と既存providerを維持。override/hash撤去はbuild・試験を根拠とするagent判断。利用者承認とは記載しない |
| expat 2.10.0 → 2.11.0 | unknown encoding decoder overread、xmlwfのsymlink攻撃、孤立UTF-16 surrogateを修正。strict-aliasing回避を復活。XML 1.0r5の名前文字集合、InputContextのhandler内制限、xmlwf出力0600を受け入れる。NEWS冒頭の未修正security問題の警告も残る | size_tベースのParse64/GetBuffer64等を独自に使わず既存consumerを維持。buffer上限拡張・xmlwfの新しい入力を製品機能にしない。SDKの2.8.4と混同しない |
| libconfuse 3.3 → 3.4 | cfg_tilde_expandのheap overflow等の修正を採用。既存genimage構文でbuildを確認 | raw section/include関数/整数・JSON list等を使わずimage layoutを維持 |
| GLib 2.88.4 → 2.90.1 | buffer境界・不正variant処理等のsecurity/通常修正、C11要件を確認 | 新しいtimeout・GKeyFile masking/drop-in・文字列/FD APIを独自採用せずRAUCの既存consumerを維持。D-Busを製品に追加しない |
| kmod 34.2 → 34.3 | module依存解析・decompression・error pathの修正を採用。Mesonへの移行とautotools存続、git内prebuilt module削除を確認 | Buildroot recipeのbuild方式と既存module処理を維持。on-demand library loadingを独自の配送変更に使わない |
| lzip 1.25 → 1.26 | 展開・末尾data/size表示、数値表現の修正を確認 | 数値separatorやhelp/list出力を新たにparseせずsource展開用途を維持 |

## licenseの実物照合

16 packageともhost-manifestのlicense宣言は不変である。
宣言はccacheがGPL-3.0+とその他、xxhashがBSD-2-ClauseとCLIのGPL-2.0+、
zstdがBSD-3-ClauseまたはGPL-2.0、Meson/OpenSSLがApache-2.0、
packagingがApache-2.0またはBSD-2-Clause、GLib/kmod libraryがLGPL-2.1+、
libconfuseがISC、lzipがGPL-2.0+、残るPython build関連とexpatがMITである。
legal-infoが収集した原文を相対file名で比較すると、変更は次の2件だった。

- ccacheのLICENSE.adoc：同梱BLAKE3の表示が1.8.2から1.8.7へ変更。
  その一行以外のlicense本文は同じである。全内包依存の個別release監査完了とはしない。
- GLib：COPYINGからLICENSES/LGPL-2.1-or-later.txtへ変更。移動前後のbyteは一致した。

残る14 packageは収集済みlicense fileの追加・削除・本文hash変更がない。
これは収集対象の比較であり、全sourceの許諾条件や配布義務の確認とは別である。
SDKのglibc/binutils/readline/header license差分は別のSDK表に保持する。

## 採用根拠と再確認条件

両構成のfull build・legal-info、host crypto suite、QEMU A/B、manifest・target一覧・
kernel設定・artifact予算、同一NVDのSBOM/VEX比較を実験記録に保存した。
四つの失敗試行と任意の比較skip、network実binary未指定のskipを成功へ書き換えない。
host toolの更新成功を実機周辺機器や全runtime pathの検証とはしない。

新しいbuild backend、remote cache、parser構文や製品consumerを必要とした時に、
上表の見送りoptionを再確認する。全内包依存の監視・実ELFとの対応は
pending-workのR24に残す。今回の16 packageの版間分類と、将来の網羅監視を混ぜない。
