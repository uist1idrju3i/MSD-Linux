# SDKのPython・Linux headers・builder最終監査

[SDK監査](buildroot-202611-sdk.md) / [実験記録](../../experiments/2026-12-07-buildroot-202611.md)

## Python 3.13.5 → 3.14.7

固定sourceの`Doc/whatsnew/3.14.rst`の新機能・非互換・削除・build・porting説明と、
`Misc/NEWS`の3.14.0 finalから3.14.7までの各安定版節を対象にした。
3.14.5のRC累積節も含む。3.14より前の無関係なNEWSや個別issueの全件調査は行わない。
SDK内のhost用Pythonであり、製品rootfsへのPython追加ではない。
Buildroot本体のhost Pythonとも版・用途を分ける。

| 分類 | 変更と判断 |
|---|---|
| security・修正 | tarfileの既定data filterとlink target検査、symlink経由の回避・path正規化・stream処理、ZIPの境界・ZIP64、HTML/XML/XPath/Unicode/configparserの二次時間、HTTP trailer/interim responseの上限・header注入、IMAP制御文字、BZ2/LZMA/zlibのbuffer寿命、pickle/JSON/ElementTree等のUAF・競合修正を含む版を採用。SDKにあるだけで製品の全経路に到達するとはしない |
| 互換性 | Unixのmultiprocessing既定がforkserverへ変更。annotation遅延評価、typing.Unionの同一性、pickle protocol 5既定、asyncio.get_event_loopの暗黙生成廃止、deprecated child watcher・pkgutil loader・AST alias・sqlite3属性・urllib opener等の削除を受け入れる。既存buildを完走し、新APIへの移植を必要とする新consumerは追加しない |
| 既定値の再修正 | 3.14.0〜3.14.4のincremental GCは3.14.5で旧来の世代別GCへ戻った。3.14.7採用をincremental GCの採用と記録しない。FTPLibのPASV応答、Base64のpadding後処理、email/HTTPの不正入力拒否、例外型の変更も旧動作へ戻さない |
| 新機能 | t-string、annotationlib、compression.zstd、concurrent.interpreters、InterpreterPoolExecutor、UUID 6/7/8、asyncio introspection、JSON CLI、HTTPS server等は製品機能に使わない。必要なconsumerがないためであり、SDK内の機能をすべて無効化したとの意味ではない |
| option・build | `--with-tail-call-interp`、free-threaded、experimental JIT、remote debugger、`--enable-slower-safety`を新しく選ばない。`--disable-safety`による既定の安全flag回避もしない。Autoconf 2.72要求、削除C API、Py_Finalize後のinterned string寿命変更はSDK更新の互換性事項として扱う |
| license・release | Python-2.0と同梱物の条件を維持。LICENSEのPSF表示差はSDK監査表に記載済み。上流のPGP署名配布終了・Sigstore移行を、BuildrootのSHA-256固定の代替にしない。NEWS記載のbundled Expat更新を、SDKの外部Expatや製品OpenSSLの版と混同しない |

追加API、並列処理、remote debugや圧縮方式を製品で必要とした時に再評価する。
PKI suite初回の`_ssl`欠落は別のBuildroot host Pythonで発生し、開発imageの
`/usr/bin/python3`で再実行した記録を維持する。SDK Python全moduleの実行試験とはしない。

## Linux headers 5.4.296 → 5.10.269

[Linux 5.5](https://kernelnewbies.org/Linux_5.5)から
[5.10](https://kernelnewbies.org/Linux_5.10)までの各release説明のUAPI・core・arm64関連節を確認した。
これは版間の機能分類であり、全driverやstable修正の個別commit監査ではない。
5.10.269の[stable changelog](https://cdn.kernel.org/pub/linux/kernel/v5.x/ChangeLog-5.10.269)も補助資料として保存した。

| 分類 | 変更と判断 |
|---|---|
| UAPI・互換性 | 5.5の旧sysctl syscall削除、5.6のopenat2・pidfd_getfd・time namespace、5.7のclone3 cgroup・userfaultfd write protection、5.8のCAP_BPF/CAP_PERFMON・faccessat2・pidfd setns、5.9のclose_range・seccomp notifier addfd、5.10のprocess_madvise・GPIO chardev v2・arm64 MTE等を区別する。追加宣言の存在だけで対象kernelの実装・設定・権限を保証しない |
| security | openat2のpath解決制約やcapability分離等の宣言を含むが、呼出側を追加せず権限も増やさない。stable changelogにあるUSB UAF等のkernel実装修正はheaders更新で製品kernelに導入される修正ではない |
| 新機能・既定値 | SDKの5.10系UAPIを採用し、glibcの既存kernel互換設定を維持。新namespace、BPF、io_uring、GPIO API、MTEや別driverを新たに有効化しない。MTEをA53の機能としない |
| license | GPL-2.0のCOPYING、LICENSES/preferred/GPL-2.0、LICENSES/exceptions/Linux-syscall-noteの3 fileを収集・hash照合。旧SDKではlicense fileが欠測のため、旧新本文一致とは主張しない。user programとの境界に関するsyscall例外を保持する |

製品kernelは別に固定したRaspberry Pi Linux 6.18.64である。
SDKの生成config差分ではheaders選択だけが5.4から5.10へ変わり、
`BR2_PACKAGE_GLIBC_KERNEL_COMPAT=y`を維持した。
full build・正規化kernel config・QEMU A/Bは互換性の比較材料だが、
kernel/UAPIの全実行経路、実機GPIO、MTE、周辺機器の監査にはならない。
新しいsyscallやGPIO v2等を製品で呼び出す時に、kernel設定とerror fallbackを別途試験する。

## Bootlin builderのtag差分

旧commitは`83947c7bb6158072bc2f52b58e90891cd3dc04a2`、
新commitは`48bfc2c656979dbbb24277ffc6746ea7a6af4a50`。
GitHub compareの3-dot結果はdiverged・5,058 commitで、file一覧は300件だった。
この一覧だけを両端の完全な差分とせず、両commitの非省略recursive treeを直接照合した。
変更pathは6,218件。SDK関連recipe、Makefile、README、toolchain設定・helperを抽出し、
21 fileの本文差分とCHANGESを読んだ。5,058 commitの個別調査はしていない。

| 分類 | 変更と判断 |
|---|---|
| 互換性 | GCC 15、binutils 2.45、glibc 2.44等のrecipe更新と、旧ARC専用版廃止を確認。AArch64/glibcを維持し、ARC・s390・OpenRISC等の条件分岐を製品へ適用しない。headersの新しい既定系列も明示した5.10選択を上書きしない |
| security | CHANGESのglibc/expat/python等のsecurity更新をSDK各部品の記録と対応付けた。recipeのCVE除外注記を無条件に製品VEXへ転記しない。各修正のruntime到達性は別途である |
| recipe・option | binutilsのsystem-readline指定、GDBのhost-readline依存とLZMA/xxhashの明示分岐、Pythonのzstd分岐、libtoolのHELP2MAN抑止、glibcの取得先・license宣言拡張を確認。取得済みSDKを採用し、製品rootfsにGDB/Python/readlineを追加しない |
| infrastructure | SDKのtext relocation一覧、merged-binを考慮したsysroot copy、show-info-all、check-package-external、再現性向けrelease archive処理を確認。新機能を独自SDK再buildや別の公開artifactの採用とはしない。uutils install拒否やno-MMU修正は固定開発環境・A53の設定変更を要求しない |
| license | builderのCOPYINGは両treeで同じblob。GPL-2.0+宣言を維持する。glibc・binutilsの宣言とlicense収集の拡張はSDK本表で別記済み。builder treeとpatchの完全収集はなお未完了であり、配布義務の充足とはしない |

採用根拠は取得済みSDKの固定hash、生成configの比較、独立出力のfull build、
host暗号suiteとQEMU A/Bである。独自SDK再build、全patchの意味の個別監査や
全architectureの回帰試験は行っていない。SDKを再buildする場合に再確認する。

## 原文と証拠

上記の原文、builder両端recipe差分・tree比較索引、host license比較は
実験記録に記載したsdk-final-06 archiveへ保存する。
archive内の索引に出典・repository相対path・SHA-256を保持する。
