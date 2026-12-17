# 通信開始前のnftables

[索引](README.md) / [通信契約](../security/network.md) / [実験](../../experiments/2026-12-08-r07-firewall.md)

## 採用する構成

Buildroot 2026.11のnftables 1.1.7を使い、IPv4/IPv6を1つのinet tableで制御する。
受信・転送drop、送信accept、IPv6維持は利用者の決定である。
kernel機能はbuilt-inとし、S35より後のmodule autoloadに依存しない。
設定とinitはRO、状態はRAMに置く。接続managerやNTS clientの追加とは分ける。

| 候補 | 保守・機能・license | 採否と理由 |
|---|---|---|
| nftables 1.1.7 | netfilterの現行native API。inet family、1 transactionで交換。recipeのlicenseはGPL-2.0 | 採用。IPv4/IPv6の同時反映と検証を1系統にできる |
| iptables-nft（固定recipe 1.8.13） | iptables互換CLIからnf_tablesへ変換。iptablesのrecipeはGPL-2.0。IPv4/IPv6の別CLIと互換式・拡張を保守する | 不採用。既存iptables資産がなく、xtables互換のparserと依存を追加する理由がない |
| iptables legacy | 旧API・family別制御。既存構成との互換に用途がある | 不採用。2つのpolicyを別々に反映する構成は本件に不要 |
| libnftnl直結の自前loader | 小さい専用APIにできる可能性はあるが、netlink transaction・診断・kernel版差の保守が必要 | 不採用。sourceを増やすよりupstream nftの一括loadを使う |

固定版のsource hashはBuildrootの[nftables.hash](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/package/nftables/nftables.hash)と一致する。
[上流download一覧](https://netfilter.org/projects/nftables/downloads.html)は2026-09-01公開の1.1.7を掲載し、今回の固定版と同じである。
固定された1.1.7を新しく選択する変更で、既存のpackageを別バージョンへ更新する変更ではない。将来の更新では全release noteとoption差分を再確認する。
網羅表は`configure.ac`の全AC_ARG tokenを対象とし、汎用Autoconf/Libtoolのhelpは次節で別にまとめる。

## upstream固有のbuild option

| option | upstreamの既定・意味 | 製品の採否・固定recipeとの関係 |
|---|---|---|
| `debug` | yes、debug機能 | `--disable-debug`。製品で不要 |
| `man-doc` | yes、man生成 | `--disable-man-doc`。製品へ文書toolchainを持ち込まない |
| `extended_parser_errors` | Bison 3.6検出時に有効 | recipeの既定を維持。構文エラーの診断に使う。helpでは`--disable-extended-parser-errors` |
| `mini-gmp` | no、外部GMPを使う | GMP未選択時はrecipeの`--with-mini-gmp`で内蔵の最小実装を使う。共有GMPをこのためだけに追加しない |
| `cli` | editline | `--without-cli`。batchの`nft -f`とlistだけで足り、interactive編集・readline等を追加しない |
| `fuzzer` | no | 不採用。開発専用で、upstream自身が製品向けに使わないよう警告 |
| `xtables` | no | offを維持。recipeに明示flagはないが、upstream既定・build結果・link依存を照合する |
| `json` | no | `--without-json`。Janssonをこのためだけに追加しない。固定版のtext出力のtable/policyを検証する |
| `unitdir` | 空、systemd unitをinstallしない | 既定のまま。製品はBusyBox init。Buildrootがinstallする同名のS35nftablesとS40networkをoverlayで置き換え、vendorは編集しない |
| `stable-release` | 0 | 既定のまま。版表示を偽装しない |
| `distcheck` | 無効 | 不採用。upstreamの配布検査用 |
| `profiling` | no | 不採用。gcov/gprofは今回の機能に不要 |

共通helpの`--disable-option-checking`、`--disable-FEATURE`、`--enable-FEATURE`、
`--with-PACKAGE`、`--without-PACKAGE`は総称であり、上表の具体tokenの外に新機能を加えない。
silent-rules、dependency-tracking、static/shared、pic、fast-install、aix-soname、libtool-lock、
gnu-ld、sysroot、prefix・directory、host/build/targetとCC/CFLAGS/LDFLAGS等はBuildroot共通policyを維持する。
configureだけでなく、実際のlinkと生成物を実験記録で確認する。容量・RSSの比較実測は今回行わない。
新しい依存は既存のBuildroot submodule・CPE監視の対象である。CVEの未解決一覧を今回の試験だけで監査したとはしない。kernel nf_tablesのCVEとnft userspaceの不具合も区別する。

## Buildrootの公開面とrecipe

| 面 | 採否・区別 |
|---|---|
| `BR2_PACKAGE_NFTABLES` | y。nftとlibnftablesを追加 |
| `BR2_PACKAGE_NFTABLES_JSON` | n。JanssonのJSON APIを追加しない |
| `BR2_PACKAGE_NFTABLES_PYTHON` | n。Python bindingsは別subpackage。Python選択時にlegacy default yなので明示して無効化 |
| libmnl 1.0.5 | 必須netlink library。LGPL-2.1+。exampleは不要 |
| libnftnl 1.3.2 | 必須nf_tables netlink library。GPL-2.0+ |
| host-pkgconf、NLS | recipeのbuild/target依存に従う。新たなTLS libraryは追加しない |
| GMP、libedit/readline/linenoise、Jansson | recipeは選択済みpackageに応じて切り替える。今回の製品ではmini-gmp、CLIなし、JSONなし |
| Python/PDFのlegacy flag | recipeは`--disable-python --disable-pdf-doc`も渡すが、1.1.7のAC_ARGには存在しない。独立Python packageのnとman無効を実効値の根拠にし、flagだけで機能無効を証明したとはしない |
| 非公開optionの上書き | 今回は不要。外部treeのmake変数でoverrideする余地と、保守可能な製品interfaceは同義ではない。vendorを変更せず既定値を使う |

### libmnl 1.0.5

[上流の配布一覧](https://netfilter.org/projects/libmnl/downloads.html)の最新版と固定版は1.0.5。
固定tarballはBuildrootの`libmnl.hash`と照合した。固定版の`configure.ac`と
`configure --help`で、固有のoptionはDoxygenと確認した。

| option・呼出し | 固定版の既定とMSD/Linuxでの扱い | 理由 |
|---|---|---|
| `--with-doxygen` / `--without-doxygen` | 上流はDoxygenを探索し、なければ無効。recipeは指定しない。build時の検出値は未採取 | 製品で文書は使わない。host検出を明示無効にする案は生成物の照合後に判断 |
| `--enable-shared` / `--disable-shared`、`--enable-static` / `--disable-static` | 上流はshared有効、static無効。MSD/LinuxはBuildroot共通のsharedを選択 | nftablesとlibnftnlが使う共有ABIを維持 |
| `BR2_PACKAGE_LIBMNL_EXAMPLES` | n。recipeのexample buildとtarget installを行わない | 製品のfirewallはexampleを呼ばない |
| `mnl_socket_open` / `mnl_socket_open2` / `mnl_socket_fdopen`、`mnl_socket_bind` / `mnl_socket_setsockopt` / `mnl_socket_getsockopt` | AF_NETLINKのbus、flags、group、optionは呼出し側が指定。nftablesの設定とkernel policyから利用 | libmnl独自のdaemonやCLI設定を追加しない。libnl置換や生netlinkへの移植は既存APIを失うため見送り |

共通Autotools optionは固定Buildrootの`pkg-autotools.mk`で渡す。
recipeはCAN exampleのpatch適用後にautoreconfするため、
上流tarballのhelpを生成後の実効configure結果とは扱わない。

## 実行時とkernel

`nft -f /etc/nftables.conf`はflushと再定義を1 transactionで反映する。
事前の`nft -c`はhostの構文検査用で、稼働確認には使わない。
R52以後のloadと検査は同じlibnftablesを使うC入口から行う。
loadは`nft_run_cmd_from_filename()`、検査は毎回`nft_run_cmd_from_buffer()`で
`list ruleset`を取得し、STATELESSで状態値を除く。
表・3つのbase chainのhook・priority・policyを旧AWKと同じ条件で確認する。
`-j`、`-i`、include path・defineの注入、debug/echo/monitorは製品の自動起動では使わない。
C入口はlocaleを変更せず初期値のCを使い、boot中の既存の英語表示を維持する。
rulesetやmarkerの場所を変える環境変数や製品向け試験hookは追加しない。

### R52のlibrary API採用

固定版は引き続き1.1.7。[上流一覧](https://netfilter.org/projects/nftables/downloads.html)を
2026-12-17に再確認し、掲載最新版も1.1.7だった。版の更新やbuild optionの追加はない。
既存のnft packageはlibraryをtargetとstagingへinstallする。
msd-networkにnftablesの明示的な依存と`-lnftables`を追加する。
library headerはGPL-2.0、msd-networkはGPL-2.0-onlyであり、外部実装の転記はない。
既存のBuildroot submodule・CPE監視を継続する。

| 候補 | 採否と理由 |
|---|---|
| shellとnft/AWK | 不採用。旧構造条件のままでも6並行で原本最大4.333秒 |
| 毎回取得するlibnftablesとC判定 | 採用。既存libraryだけで、取得・parser・kernel差への対応を上流と共有できる |
| libnftnlによる直接netlink | 見送り。transaction・dump整形・版差の保守範囲が増え、今回の2秒維持には不要 |
| generation IDでcacheを再利用 | 見送り。通知欠損・再試行・整合性を追加設計するより、毎回取得を維持する |

以下は固定headerの全flagと全APIである。
検査時のbuffer・contextは呼出しごとに作成・破棄し、古いrulesetを信用しない。
JSON・debug・monitor、追加include path・変数は使わない。
全tokenの機械照合は受入れ記録に保存する。

| flag | C入口の採否・理由 |
|---|---|
| `NFT_CTX_DEFAULT` | 採用。新しいcontextを毎回作る |
| `NFT_CTX_OUTPUT_STATELESS` | 採用。旧CLIの-sと同じ |
| `NFT_CTX_INPUT_NO_DNS`, `NFT_CTX_INPUT_JSON` | 指定しない。旧loadの入力条件を維持しJSONは追加しない |
| `NFT_CTX_OUTPUT_REVERSEDNS`, `NFT_CTX_OUTPUT_SERVICE`, `NFT_CTX_OUTPUT_GUID` | 指定しない。名前・service・userの逆引きを追加しない |
| `NFT_CTX_OUTPUT_HANDLE`, `NFT_CTX_OUTPUT_JSON`, `NFT_CTX_OUTPUT_ECHO`, `NFT_CTX_OUTPUT_TERSE` | 指定しない。旧検査の整形と取得範囲を維持 |
| `NFT_CTX_OUTPUT_NUMERIC_PROTO`, `NFT_CTX_OUTPUT_NUMERIC_PRIO`, `NFT_CTX_OUTPUT_NUMERIC_SYMBOL`, `NFT_CTX_OUTPUT_NUMERIC_TIME`, `NFT_CTX_OUTPUT_NUMERIC_ALL` | 指定しない。0/filterの両表記は述語側で扱う |
| `NFT_DEBUG_SCANNER`, `NFT_DEBUG_PARSER`, `NFT_DEBUG_EVALUATION`, `NFT_DEBUG_NETLINK`, `NFT_DEBUG_MNL`, `NFT_DEBUG_PROTO_CTX`, `NFT_DEBUG_SEGTREE` | 指定しない。debug出力や負荷を増やさない |
| `NFT_OPTIMIZE_ENABLED` | 指定しない。規則を再編成しない |

| API | 採否・既定との関係 |
|---|---|
| `nft_ctx_new`, `nft_ctx_free` | 毎回作成し、正常・失敗とも破棄。watchdogは初期化から破棄までを囲む |
| `nft_ctx_output_set_flags`, `nft_ctx_output_get_flags` | setでSTATELESSだけを指定。getは不要 |
| `nft_ctx_buffer_output`, `nft_ctx_get_output_buffer`, `nft_ctx_unbuffer_output` | bufferとgetで検査し、context破棄で解放。unbufferは不要 |
| `nft_ctx_buffer_error`, `nft_ctx_get_error_buffer`, `nft_ctx_unbuffer_error` | error buffer設定失敗も拒否。errorの公開・再利用はしない。get/unbufferは不要 |
| `nft_run_cmd_from_filename`, `nft_run_cmd_from_buffer` | 固定fileのloadと固定文字列の毎回取得。引数から任意commandを受け取らない |
| `nft_ctx_set_output`, `nft_ctx_set_error` | FILEの差替えは不要。永続出力先は作らない |
| `nft_ctx_get_dry_run`, `nft_ctx_set_dry_run` | 使用しない。実際の反映と検査を構文検査で代用しない |
| `nft_ctx_get_optimize`, `nft_ctx_set_optimize` | 使用しない。既定の最適化なし |
| `nft_ctx_input_get_flags`, `nft_ctx_input_set_flags` | 使用しない。既定のtext入力 |
| `nft_ctx_output_get_debug`, `nft_ctx_output_set_debug` | 使用しない。既定のdebugなし |
| `nft_ctx_add_include_path`, `nft_ctx_clear_include_paths`, `nft_ctx_add_var`, `nft_ctx_clear_vars` | 使用しない。既定のinclude条件は変えず、可変の入口を追加しない |

C入口のCLIは`load`と`check`だけである。未知・不足・余分な引数は拒否する。
marker、設定、10秒のwatchdogは固定で、環境変数による製品用の上書きはない。
試験時だけのcompile定数の差替えはhost stubに限り、製品の10秒そのものもhostで測定する。
CAP_NET_ADMIN等の追加付与、setuid、常駐processは追加しない。
[製品化記録](../../experiments/2026-12-17-r52-product-firewall.md)に測定と未確認を分ける。

`src/main.c`の全long optionも次のように分ける。版の異なるhost helpを製品の網羅表の代わりにしない。

| option | 製品での扱い |
|---|---|
| `file`, `stateless` | loadと実効policyの検証で使用 |
| `check` | host検査で使用。実load成功の代替にはしない |
| `help`, `version` | 診断用。版の証拠を取得 |
| `define`, `interactive`, `includepath` | 自動起動では使わない。可変設定の読込み口を増やさない |
| `handle`, `terse`, `numeric`, `numeric-priority`, `numeric-protocol`, `numeric-time` | 自動起動では使わない。固定出力とpriorityの0/filter表記に対応した検証を使う |
| `service`, `reversedns`, `guid` | 自動起動では使わない。名前解決や可変user表に検証結果を依存させない |
| `echo`, `json`, `debug`, `optimize` | 自動起動では使わない。JSON/開発用debugはbuildでも無効。最適化によるルール再編成を今回は行わない |

versionの短縮形`-V`はlong nameを持たず、拡張版表示である。
ruleset言語の全機能を採用する意味ではない。今回使うtable、base chain、hook、priority、policy、
interface、ct state、protocol、payload型・address・port以外のNAT、bridge、flowtable、map等は設定しない。
conntrack等のsysctlやkernel cmdlineのnetwork autoconfigurationは新設しない。

IPv6、NETFILTER、NF_CONNTRACK、NF_DEFRAG_IPV4/6、NF_TABLES/INET/IPV4/IPV6、NFT_CT、
NFT_REJECT/INET/IPV4/IPV6、NF_REJECT_IPV4/6をfragmentでyにする。
ICMPv6・ND/MLDはIPv6 coreとnftのpayload/meta式で扱い、専用のiptables ICMP moduleには依存しない。
reject式は今回のdrop policyに使わないが、要求されたinet/IPv4/IPv6 reject機能は起動時から利用可能にする。
fragmentの記述だけでなく、生成されたkernel .configとQEMUの実loadを受入条件にする。
全symbolの旧棚卸しCSVをこの変更で再生成したとはしない。今回の実効値は添付する生成configで確認する。

既存kernelはIP_PNP/ROOT_NFSを有効にしているが、製品のA/B cmdlineに`ip=`・`nfsaddrs=`はない。
固定kernelの`net/ipv4/ipconfig.c`は`ic_enable`の初期値0で早期returnし、これらの引数を解釈した場合だけ有効化する。
将来この起動引数や、S35より前にlinkを上げる経路を追加する場合も、通信前gateの再検証が必要である。
IPv6のND/MLDは同kernelのconntrackでUNTRACKEDとなり、invalidのdropより後のND/MLD許可へ進める。
これはsource照合であり、packet-levelの成功を代替する証拠ではない。

上流資料: [atomic replacement](https://wiki.nftables.org/wiki-nftables/index.php/Atomic_rule_replacement)、
[nft manpage](https://netfilter.org/projects/nftables/manpage.html)、
[1.1.7 source](https://www.netfilter.org/projects/nftables/files/nftables-1.1.7.tar.xz)。
packet-levelのDHCP/IPv6/PMTU、実Wi-Fi・実機の試験は別に残す。nftablesの採用だけでR04/R08を完了にはしない。
