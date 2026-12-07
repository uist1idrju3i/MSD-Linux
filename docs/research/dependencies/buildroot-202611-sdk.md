# Bootlin 2026.08-1のSDK監査

[Buildroot監査](buildroot.md) / [設定の採否](../component-options/buildroot-202611.md)

## 対象と読了範囲

2025.08-1から2026.08-1への変更を、固定した
[旧manifest](../../../board/cardputerzero/legal-info/bootlin-2025.08-1.json)と
[新manifest](../../../board/cardputerzero/legal-info/bootlin-2026.08-1.json)で照合する。
版変更の監査は26 componentを対象に完了した。対応sourceの完全収集や配布許諾の判定とは分ける。
GCCは公式の[GCC 15 release changes](https://gcc.gnu.org/gcc-15/changes.html)の全項目、
それ以外は取得済み新source archive内のNEWS・Changes・READMEの更新範囲を読んだ。
GCCのBugzilla各ticketを個別に全件読んだとはしない。

| 部品・範囲 | 破壊的変更・互換性 | securityと通常修正 | 新機能・option・既定値の採否 |
|---|---|---|---|
| GCC initial/final 14.3.0 → 15.3.0 | Cの既定がgnu17からgnu23。自動変数unionの`{0}`は全領域のzero化を保証しない。ILP32非推奨、Concepts TS削除、Fortran module/coarray ABI変更 | code生成・診断・最適化の修正を採用。release pageを全CVEの網羅表とはしない | AArch64 LP64/Cortex-A53と既存の各packageの標準指定を維持。A53以外のCPU・SME/SVE/GCS、新言語、offloadを要求しない。O2のvector costとAArch64のschedule-insns既定変更を受け入れ、旧objectを混ぜずfull buildした |
| binutils 2.43.1 → 2.45.1 | libsframe.so.2とsymbol/encoding変更、Nios II削除、RISC-V mapping symbolの再build要求。AArch64 system registerの制約が緩和 | link・relocation・SFrame修正を採用。NEWSは全CVE一覧ではない | binutils/gas/ldの2.44・2.45節を読了。新ISA、`--gsframe`、`--build-id=xx`、`--image-base`、statsを指定しない。A53のISAと既存build-idを維持 |
| glibc 2.41系 → 2.44系の固定commit | termio.h廃止、speed_tのbaud表現変更、C23のconst保持macroとfromfp型変更。malloc_set_stateは常に-1、static-nssとmemory-taggingのconfigure廃止 | assert、regcomp、memalign、DNS、wordexp、iconv等の修正を採用。旧SDKのbackport有無と製品の実到達性は未判定 | 2.42・2.43・2.44とsource中の2.44.1節を読了。openat2、mseal、C23 math、allocator・thread修正を含むSDKを使うが呼出側は新設しない。tunables・profile・debug設定を追加しない。sourceの2.44.1節を正式releaseや別SDKの採用と扱わない |
| GDB 15.2 → 16.3 | Nios II/Intel MPX/QNX削除、Python APIのbool引数厳格化、空白を含むfilenameのquote必須化 | breakpoint・ARM jmp_buf・thread/record修正を採用。NEWSのGDB 16節を読了 | gstack、DAP、missing-objfile handler、binary remote packet、trace・style commandを新しい製品機能にしない。SDKのhost debuggerでありrootfsに追加しない |
| readline 新規8.3 | SDKのlicense一覧へ新規登場。M-x、色prefix、historyの空行処理等の既定変更 | signal・multibyte・undo UAF・NULL・再帰・off-by-one修正を採用 | 8.3のCHANGES全項目を読了。search-ignore-case、force-meta-prefix、export-completions、quoting/rewrite hookは独自設定しない。SDK debuggerの既定を保持し、製品UIとは分ける |
| m4 1.4.20 → 1.4.21 | 不正な`eval(0x)`を拒否。builtinのdefn連結で常に警告 | glibc 2.43のC23 macroとのbuild互換修正を採用。NEWSに個別CVE記載なし | macroを回避する互換指定は追加しない |
| gawk 5.3.1 → 5.4.0 | MinRXが既定、persistent memory形式変更、UDP非推奨、非標準変数のPOSIX/traditional扱い変更 | 未初期化array、extension API、shift幅等の修正を採用。NEWSに個別CVE記載なし | 5.3.2・5.3.x・5.4.0節を読了。`@nsinclude`、hex float、wide ordchr、`--enable-O3`は新しく使わず、persistent memoryも運用しない。targetへSDKのawkを追加しない |
| autoconf 2.72 → 2.73 | C23優先、C++標準を自動切替しない、AC_OUTPUTの過剰引数はerror、手書きtemplateを保護 | quoting・宣言検出・gettext/gtk-doc起動・missing awk診断等を修正。NEWSに個別CVE記載なし | beta 2.72.90と2.73節を読了。`--exclude`、`--replace-handwritten`、Algol 68を独自指定せず、生成file保護と標準選択を受け入れる |
| libtool 2.4.6 → 2.5.4 | ARFLAGSがcruからcr、env sh、test_compile削除、Autoconf最低2.64。pic/aix-sonameのenable名へ変更するが旧名も互換 | rpath・sysroot・flag伝播・uninitialized variable・platform修正を採用。NEWSに個別CVE記載なし | 2.4.7と2.5.0〜2.5.4のbeta/alphaを含め読了。`--no-finish`、OpenBSDの`--reorder-cache`を独自指定しない |
| MPFR 4.1.1 → 4.2.2 | binary128の型macro、書式出力とcustom macroの挙動修正。ABI互換の宣言あり | `%c`に値0を渡す際の出力修正はsecurityへの影響可能性を明示。その他bug fixも採用 | 4.2.0・4.2.1・4.2.2節を読了。新しい三角・指数・冪APIを製品consumerへ追加しない。compiler構築用依存として維持 |
| expat 2.7.1 → 2.8.4 | callbackからの再入を制限。libbsd、expat.m4、旧CMake/MSVC対応を削除。symbol versioning追加は既定off | 2.7.2〜2.7.5、2.8.0〜2.8.4のメモリ増幅・overflow・DoS・entropy・再入保護修正を採用。2.8.4のNEWS冒頭には未修正問題への警告も残る | 16-byte hash saltは上流のentropy導出を維持。allocator amplificationの64 MiB/100倍既定を緩めず、debug出力や独自callbackは追加しない。SDK内の版をBuildroot host expat 2.11.0と混同しない |
| libffi 3.4.8 → 3.8.0 | ABI・closureのplatform別修正、int128・call plan・SIMD追加 | AArch64のlarge struct破損、他CPUのpointer漏えい、dlmalloc NULL/data race等を修正 | 3.5.0〜3.5.2・3.6.0・3.7.0・3.7.1・3.8.0のREADME節を読了。A53のbuild修正を含め採用。reusable plan・vector API・GCSを独自に要求しない |
| zlib 1.3.1 → 1.3.2 | insecure関数は明示要求が必要。untgzとVisual Studio project削除 | 負数length・NULL・未初期化copy・inflate初期化等を修正 | ChangeLogの1.3.2全項目を読了。large sizeの`_z` API、UBSanの`--undefined`、`ZLIB_INSECURE`を新しく指定せず既存consumerをbuild |
| autoconf-archive 2023.02.20 → 2024.10.16 | compile flag検出の`-Werror`追加、macro引数の早期検証、lcovの既定除外patternから`/tmp/*`削除 | LTO時のfloat word order、FORTIFY第2probe、Boost不検出時の不正flag、Python変数参照、strict-prototypes対応を修正。対象ChangeLogにCVE記載なし | 2023.02.20より後から2024.10.16までのChangeLog全項目を読了。C++23・LuaJIT/Lua 5.4・FlexiBLAS・readline最低版の検出機能を追加利用せず、既存consumerのconfigureを維持。Python開発環境の欠測を許すoptionも使わない |
| ncurses 6.5-20250720 → 6.6-20251231 | `--enable-exp-win32`を`--enable-named-pipes`へ置換。chtype/mmask_tの型指定とlp64の競合を警告 | ticのNULL・infocmpのlimit・alloc_pairの境界、mouse queueとwgetchのloop、文字変換、C23・cross-build修正を採用。対象NEWSにCVE記載なし | 20250726から20251231の各NEWS節を読了。SDKのLinux用GDB依存を維持し、Windows port、named pipe、型上書き、install-prefix環境上書き、新しいmouse処理の独自指定は導入しない |
| MPC 1.3.1 → 1.4.1 | mpc_powの実数入力時の虚部符号を規定。mpc_fr_div/mpc_ui_divの虚部を+0でなく厳密な0として扱い、結果のzero符号が変わる | 大きい虚部のtan/tanhの誤値・遅延と、1.4.0で混入したfr_divのmemory leakを修正。release記録に個別CVE記載なし | source NEWSに欠ける1.4.0節を[公式siteのNews](https://www.multiprecision.org/mpc/)で補完した。exp10/exp2/log2、mpc.pc、Windowsの非標準complex型を独自利用せず、GCCの計算用依存として上流の修正を採用 |

glibcの修正範囲にはCVE-2025-0395/5702/5745/8058、
CVE-2026-0861/0915/4437/4438/4046とCVE-2025-15281を含む。
Power10固有の修正をA53の実到達性と扱わない。
Expatの警告は[upstream #1160](https://github.com/libexpat/libexpat/issues/1160)への参照である。
この監査ではSDK debuggerから各問題への呼出経路を検証しておらず、
製品targetに到達する、または修正済みという結論にはしない。
外部SDK内部は製品SBOMの一行なので、PR gateの新規0件だけで安全と判断しない。

## license宣言と原文の差

新SDKの48 license fileをcollectorで照合した。旧41 fileとの比較は、
pathのversion部分だけの変更と、本文・宣言の変更を分けた。
「hashが変わったがlicenseは同じ」という一文で省略しない。

| 部品 | 差と判断 |
|---|---|
| glibc | libraryのBSD-2/3、BSL-1.0、FSFAP、ISC、public domain等と、Hurd限定LGPL-3.0+、scriptのGPL-3.0+、Texinfo例外、manualのGFDLを宣言へ追加。LICENSES本文のhashは不変。GPLv2/LGPLv2.1のfile名・FSF URL・説明例名変更を照合した。AArch64 libc全体をGPLv3へ変更した意味ではなく、source/SDKに含む別用途の条件も残す |
| binutils | GPL-2.0+宣言とCOPYINGが追加。既存COPYING3とCOPYING.LIBの本文hashは不変。GPL-3.0+・LGPL-2.1+だけで全sourceを説明しない |
| readline | 新しいGPL-3.0+ componentとCOPYINGを収集。SDKへの同梱をrootfsへの追加と数えない |
| Linux headers | 旧manifestのlicense file欠測からCOPYING・GPL-2.0・Linux-syscall-noteの3 file収集へ変更。syscall-noteを保持し、user program全体へGPLを波及させる読み方をしない |
| libtool | GPLv2/LGPLv2.1のFSF住所がURLへ、説明例の人名が変更。glibcの同文licenseと新hashが一致。許諾条項そのものの変更はこの差分にない |
| Python | PSF著作権表示が2001-2024から2001へ変更。保持義務を含む残りの条項は同じ |
| libffi / zlib | 著作権年の更新。MIT / Zlibの宣言を維持 |
| その他 | file名のversion部分を除いたlicense名とhashは不変。GCC runtime exception、Autoconfの例外等を省かない |

これは取得した宣言とlicense原文の比較である。patch・builder treeの完全収集、
全sourceの著作権行監査、配布義務の充足とは別であり、SDK全体のlicense監査完了とはしない。

## 最終照合と範囲の限界

version・source hashが同一のbison、tar、GMP、automake、pkgconf、patchelfの6件は
新しいrelease間隔がない。上表の17 componentに、
[Python・Linux headers・builderの最終監査](buildroot-202611-sdk-final.md)の3件を加え、
26件中26件の版変更範囲を整理した。

- Pythonは版間の安定版NEWSと3.14の変更説明、headersは5.5〜5.10のrelease説明のUAPI・core・arm64関連節を対象とした。
- builderは両commitのtree・recipe差分とCHANGESを照合した。全commitの個別監査ではない。
- Buildroot本体の[host package最終監査](buildroot-202611-host.md)はSDK内包物と別に記録した。
- patch・builder treeの完全収集、全sourceの著作権行、kernel/UAPIの全実行経路は未監査である。
