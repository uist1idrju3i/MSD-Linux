# Unbound 1.26.3の全optionとDoT専用resolver案

[索引](README.md) / [build全表](unbound-build-options.csv) /
[runtime全表](unbound-runtime-options.csv) / [時刻の契約](../../design/time-sync.md)

## 範囲と代替品

利用者がUnbound、自前のDNSSEC検証、DoTだけの転送を選んだ。
本稿はstage 1の調査・設計で、製品のpackage・設定・DHCP/RA DNS採用はまだ変えない。

| 候補 | 判断 |
|---|---|
| Unbound 1.26.2 | 採用予定。validator、RAM cache、認証付きDoT転送を同じdaemonで扱える |
| Stubby | DoT stub向け。今回必要なcache・検証resolverまで含む構成を別途組むより、Unboundへ集約する |
| dnsmasq | DHCP/DNS cache一体型は不要。DoTには別のTLS proxyが必要になり、今回の単一resolver案に合わない |
| Knot Resolver | DNSSEC・暗号DNSの代替。Lua等の設定・実行系とcacheの保存先を別途管理する必要があり、利用者が選んだUnboundを使う |

## 現行版の照合

製品の固定版は1.26.3。更新時の採否は[実験記録](../../experiments/2026-12-23-buildroot-unbound-refresh.md)を参照する。
build表の出典と引用は1.26.3に合わせた。runtime表の設定項目と既定値に差分はなく、
既存行の採否・版差の列には1.26.2の調査時の判断を残す。
1.26.3の配布物の生成済みconfigureには、2038年以降の時刻を扱う
`--enable-year2038` と逆形が現れた。既定は無効。製品のAArch64では既に64 bitの
`time_t` を使うため、いずれも指定しない。32 bitの製品を追加する場合に再検討する。

## 1.26.2調査時の一次資料と版間の変更

基準はmain `1e69364`のBuildroot recipe（1.26.1）。
[1.26.2 releaseの全文](https://github.com/NLnetLabs/unbound/releases/tag/release-1.26.2)と、
公式の[旧tarball](https://nlnetlabs.nl/downloads/unbound/unbound-1.26.1.tar.gz)・
[新tarball](https://nlnetlabs.nl/downloads/unbound/unbound-1.26.2.tar.gz)の全差分を照合した。
tarballの`doc/Changelog`は7月で止まっており、これだけでは10月のsecurity更新を拾えない。
1.26.1から1.26.2の間に別のreleaseはない。

| 分類 | 変更と今回の扱い |
|---|---|
| security | CVE-2026-35501：insecureな親の下に置いたisland trust anchorをNSECで迂回。root anchorだけの案では追加islandは使わないが、修正版を採用する |
| security | CVE-2026-50106：同じisland配下の不存在応答をinsecureと扱う問題。validatorの親の否定証明を厳格化する修正を採用する |
| security | CVE-2026-96405：DNS圧縮pointer展開の総仕事量によるDoS。通常応答のparseにも到達するため、DoTだけでも修正版が必要 |
| security | CVE-2026-109125：unwanted-reply-thresholdによるcache side-channelとpoisoning。修正版に加え、DoT専用案では閾値0を維持する |
| security | CVE-2026-97206：multi-thread DoQのpath migrationでuse-after-free。DoQをbuildせず1 threadとするが、版は全修正を含む1.26.2に固定する |
| 互換性 | libunbound revisionが9:40:1から9:41:1へ変わる。署名や圧縮名の不正応答が拒否される。公開APIの破壊的変更は差分にない |
| 新機能・option・既定値 | configure help、example、man原稿、lexer、config初期値に新option・削除・既定値変更なし。新版で使う追加機能はない |
| license | BSD-3-Clauseを維持。両版のLICENSEは同一。更新時のlegal-info・SBOM・CVE比較はstage 2で行う |

到達性はsource上の評価で、攻撃再現ではない。
archiveのSHA-256は次のとおり。新archiveは上流の
[checksum](https://nlnetlabs.nl/downloads/unbound/unbound-1.26.2.tar.gz.sha256)とも一致した。
署名の独立検証は未実施で、製品へ導入する段階で確認する。

```text
1.26.1  35a6dc0e425a9282c3426d9a3043144011bf0534aed4b73ab62c52aee0af1503
1.26.2  d8ee7aa6bbb3ff1be7d9e57637d0d0ec2f18273a8efff1a0afe2c665858b96f7
LICENSE 8eb9a16cbfb8703090bbfa3a2028fd46bb351509a2f90dc1001e51fbe6fd45db
```

## 全option台帳の読み方と再照合

CSVの`meaning_upstream`はhelp/man原稿の引用、`source`は出典。既定値・MSD案・理由を別列にする。
runtimeは`doc/unbound.conf.rst`の376項目を節名込みで扱う。
lexerの旧名・節・includeも補い、man・exampleと照合する。`fake-dsa`・`fake-sha1`は指定禁止。

buildはhelp、configure受付表の両形とcaseの別名、環境変数、Buildroot項目を分ける。
`--enable-FEATURE`等4つの構文見本も別枠に記録。不完全な説明断片`--enable/--with`だけを除く。
`--help=short`等の固定値付きtokenは残す。逆形の全組合せを架空のoptionとして追加はしない。

公式tarballを`output/unbound-options`へ展開後、token・引用・出典・必須列・重複を照合する。

```sh
python3 docs/research/component-options/check-unbound-options.py \
  --source output/unbound-options/unbound-1.26.3
python3 -m unittest discover -s docs/research/component-options -p test_unbound_options.py -v
```

対象はbuild 525行、runtime 408行。missing=0は意味や強化成立の証明ではない。
製品build・checkconf・実DoT接続は本段階の対象外である。

## vendorを変えないbuild案

前例は`483cc33`の親の`board/cardputerzero/package-overrides.mk`。
OpenSSL・cryptsetupへ`override ..._VERSION`を指定していた。
現Buildrootも`BR2_PACKAGE_OVERRIDE_FILE`をrecipeより先にincludeする。
この入口を製品側で復活させ、`override UNBOUND_VERSION = 1.26.2`を渡す案とする。
`UNBOUND_OVERRIDE_SRCDIR`は開発用source差替えであり、releaseのdownload/hash固定には使わない。

`BR2_GLOBAL_PATCH_DIR`は既存の製品patch directoryを使い、そこへ
`unbound/unbound.hash`を追加する。archiveとLICENSEの上記hashを両方記載する。
pkg-generic.mkの`UNBOUND_HASH_FILES`はこの外部hashを参照できる。
hash検査は無効化しない。この指定方法での実buildは未確認。

標準recipeには2つの選択肢（UNBOUNDとDNSCRYPT）があり、libevent・expat・OpenSSLをselectする。
OpenSSL enginesもselectするが現製品でも既にyである。`--disable-gost`だけで
Kconfigのengines選択まで消えるとは扱わない。NPTLとLTOによる条件付き引数も全表に含めた。

提案する`UNBOUND_CONF_OPTS`の全置換は次のとおり。逆形もAutoconfの同じbooleanに作用する。
Buildrootの共通prefix・host/build・sysroot・動的link引数は維持する。

```make
override UNBOUND_CONF_OPTS = \
  --disable-rpath --disable-debug --enable-pie --enable-relro-now \
  --with-conf-file=/etc/unbound/unbound.conf \
  --with-run-dir=/run/msd-dns --with-chroot-dir= \
  --with-pidfile=/run/msd-dns/unbound.pid \
  --with-rootkey-file=/etc/unbound/root.key --with-username=msd-dns \
  --with-libevent=$(STAGING_DIR)/usr --with-libexpat=$(STAGING_DIR)/usr \
  --with-ssl=$(STAGING_DIR)/usr --with-pthreads \
  --disable-tfo-client --disable-tfo-server --disable-dsa --disable-gost \
  --disable-subnet --disable-dnscrypt --disable-dnstap --disable-cachedb \
  --disable-ipsecmod --disable-ipset --disable-systemd --disable-event-api \
  --without-pyunbound --without-pythonmodule --without-dynlibmodule \
  --without-libnghttp2 --without-libngtcp2 --without-libhiredis \
  $(if $(filter y,$(BR2_ENABLE_LTO)),--enable-flto,--disable-flto)
```

Kconfigは`BR2_PACKAGE_UNBOUND=y`、DNSCRYPTはn。UIDを固定するため`UNBOUND_USERS`も置換し、
users.txtの`msd-dns` UID/GID 205・locked・homeなし・`/bin/false`・補助groupなしへ揃える案。
現users.txtの201〜204・1000とは衝突しない。全packageの生成passwdとの最終照合はbuild時に行う。
標準S70は使わず、製品側hookでfirewall/time gate付きのS48へ置換する。
`unbound-control`・setup・anchor・hostのtarget配送はhookで省き、checkconfとdaemonを残す案。
expatはanchor用にbuildされるので、配送の削減を依存除去とは扱わない。

## TLSの実装上の注意

根拠は1.26.2の`util/net_help.c`の`connect_sslctx_create()`・
`set_auth_name_on_ssl()`、`daemon/daemon.c`のOpenSSL初期化である。

- `forward-addr: IP@port#authname`を使う。`@`が`#`より先。
  `forward-host`はbootstrapの名前解決を必要とするので使わない。
- `tls-cert-bundle`で製品CAを読み、`#dns.quad9.net`又は
  `#security.cloudflare-dns.com`でhostnameを照合する。
  CAだけで`#`を省くと、名前を限定しない証明書検証になるため禁止する。
- **`tls-protocols`は送信DoTの最低版指定ではない。** 呼出先は`listen_sslctx_setup()`で、
  送信側の`connect_sslctx_create()`へは渡らない。`tls-ciphers`・`tls-ciphersuites`も受信用である。
- 送信側のgroups専用optionや`SSL_CTX_set1_groups_list()`呼出しはない。
  Linux版はOpenSSL設定の読み込みを禁じていないので、process専用の`OPENSSL_CONF`で指定する案。
  system全体やRAUC・NTPsecのTLS条件は変えない。

専用`/etc/unbound/openssl.cnf`の案を示す。C1のdefault providerとSECLEVEL=2を保つ。
launcherは環境を消去してから、この固定pathだけを渡す。読取り・所有権・構文を起動前に検査し、
OpenSSL初期化の失敗時に既定のTLS 1.2で続行しないことを負対照で確かめる。

```ini
openssl_conf = openssl_init
config_diagnostics = 1
[openssl_init]
providers = provider_sect
ssl_conf = msd_dns_tls
[provider_sect]
default = default_sect
[default_sect]
activate = 1
[msd_dns_tls]
system_default = msd_dns_defaults
[msd_dns_defaults]
MinProtocol = TLSv1.3
CipherString = DEFAULT:@SECLEVEL=2
Groups = SecP384r1MLKEM1024:X25519MLKEM768:secp384r1:X25519:secp256r1
```

製品OpenSSL 3.5.10はこのhybrid group名を扱う。指定は優先の提案であり、
Quad9/CloudflareとのPQC成立を保証しない。serverが古典groupを選ぶこともある。
config適用・TLS 1.2拒否・group交渉はstage 2で試験する。

## forwarderの優先順位は外側で管理する

**forward-addrを順番に並べてもprimary/backupにはならない。**
`iterator/iter_utils.c`の`iter_filter_order()`はRTT帯域で候補を選び、近い候補を乱択する。
853と8853やCloudflareを同じ節へ並べる案は、利用者指定の順位を満たさないため採用しない。

段2は1つのUnboundと切替controllerを使う。各profileのIPv4/IPv6選択はUnboundへ任せる。

| 順位 | authname | 全address | port |
|---|---|---|---|
| 1 | dns.quad9.net | 9.9.9.9、149.112.112.112、2620:fe::fe、2620:fe::9 | 853 |
| 2 | dns.quad9.net | 同じ4 IP | 8853 |
| 3 | security.cloudflare-dns.com | 1.1.1.2、1.0.0.2、2606:4700:4700::1112、2606:4700:4700::1002 | 853 |

controllerが固定3 profileから選び、root所有の`/run/msd-dns/forward.conf`をatomic置換して再起動する。
remote-controlは使わない。切替時はcacheを捨て、provider間でfiltering結果を混ぜない。
上位への復帰は30秒以上の間隔で連続3回の正常応答を条件にする。
probeはUID 205・caps空で同じTLS/CA/hostname条件を使い、平文DNSを送らない。
全IPのTCP/TLS失敗が約10秒続くと次へ移る。
1 queryのNXDOMAIN・SERVFAIL・DNSSEC bogusを理由にbackupへ移さない。
証明書・hostname失敗と既知名への連続2回のREFUSEDも切替条件とする。
Cloudflareへ切り替わった状態は、filtering主体が変わるため利用者に示す。

## 不通IPv6と応答待ちの追加調査

R47では[Unbound 1.26.2のsourceとman](../unbound-ipv6-timeout.md)を再照合した。
TLSの初期待ちと、local UDPへの`discard-timeout`は別の期限である。
約46秒というclientの待ち時間を、そのままTCP connect timeoutとは扱わない。
providerの順位と、profile内のfamily選択を分けた
[比較記録](../../experiments/2026-12-16-r47-unbound-ipv6-timeout.md)を残す。
製品では`discard-timeout: 0`、`tcp-auth-query-timeout: 1000`、
`infra-cache-max-rtt: 2000`、`outbound-msg-retry: 2`を採用する。
後述のstage 1の設定案とは区別し、現行値は製品設定とruntime CSVを正本とする。

## DNSSEC、privacy、可用性の背反

段階1では、IANAの現用・次期KSKを静的anchorとしてrootfsへ収録し、`trust-anchor-file`で読む構成とした。
`auto-trust-anchor-file`、anchor toolの自動実行、RFC 5011の状態fileは使わない。
RAUCで次のKSKを事前配送する必要がある。anchorが古すぎる場合は復旧用のlocal bundleも必要になる。

[Quad9のforwarder推奨](https://docs.quad9.net/Quad9_For_Organizations/DNS_Forwarder_Best_Practices/)は
二重DNSSEC検証によるfalse BOGUSの可能性を挙げ、forwarder側の検証を無効にするよう勧める。
今回は利用者指定を優先し、`validator iterator`と静的anchorを維持する。
署名zoneに対するfilterの合成NXDOMAINは、正当な否定証明がなければlocal検証でSERVFAILになり得る。
unsigned zoneを含め、個々のblocked応答がどうなるかは実接続で未確認である。
不都合を`domain-insecure`やCD許可で隠さず、filter応答を理由にCloudflareへ逃がさない。

| 項目 | 案と理由 |
|---|---|
| harden-* | glue・署名欠落・不正追加情報・below-nxdomain等の防御を有効。algo-downgradeはRFC 6840に反する全署名要求なのでno、referral-pathも実験的な追加照会のためno |
| qname-minimisation | yesを維持、strictはno。ただしroot forwardingはRD付きの全QNAMEを渡すため、forwarderから名前を隠す効果はない。Quad9自身の再帰処理とは別 |
| aggressive-nsec | yes。検証済み否定証明をRAMで再利用し照会を減らす |
| use-caps-for-id | no。0x20の互換性問題を避け、外向きは認証済みDoTで守る |
| val-* | permissive・日付overrideは無効。clean-additional有効。skew min/maxを0にする強化案は概算時刻との背反がある |
| CD bit | ignore-cd-flag:yes。local clientから検証を迂回させない |
| serve-expired/prefetch | ともにno。期限切れ応答と先読み通信を避ける代わりに、障害時の応答率や初回latencyは悪化する |
| rate limit | loopback専用なのでQPS制限0。全applicationの合算dropを避け、同時query・接続・bufferでRAMを制限する |
| ECS・識別情報 | ECS moduleをbuildせず指定2 serviceだけを使う。query/reply log・NSID・anchor signalingを無効。SNIと通信先IP・時刻・長さは隠れない |
| private-address | 追加しない。DNS rebinding対策は有益だが、private addressを返す正当なdomainを壊すため別判断 |

## 起動・権限・書込みの設計

S48案はS45 network、S47 timeの後に置き、待機はbackgroundで行う。
開始前とdaemon起動直前に`msd-firewall check`を通す。
S47側の`/run/msd-time/time-known`はRTC読取成功又は明示的な時刻変更の後、
NTS開始前に作られる。root controllerが型・所有権・mode・親directory・tmpfsを検査して共有する案。
印がなければDoTを開始しない。**NTSのsync-stateを待ってはいけない。**
NTS server名の解決にもUnboundが必要であり、そこで待つと循環する。
時計の大きな後退・再設定時は待機・cache破棄を含めてstage 2で試験する。

daemonはlauncherで先にUID/GID 205・groups空へ降格し、NNPとbounding setを制限する。
loopbackの53 bind/rebindに必要なNET_BIND_SERVICEだけをambient/effectiveに残す案で、
NET_ADMIN・NET_RAW・SYS_TIMEは渡さない。Unbound自身のusername/chrootを空にするのはこのためである。
chrootを使わない代わりに不変rootfsとDACに依存する。完全なpath隔離の成立とは扱わない。
upstream自体にseccomp build optionはない。contribのsystemd unitにはSystemCallFilterがあるが、
SysV製品では自動適用されない。製品launcherのallowlistはTLS・reload・IPv6を含む実行traceから作り、
その検証が済むまでseccomp導入済みとは記さない。

`/run/msd-dns`はroot所有0755、設定0644でdaemonのfile作成を禁止する。
stderrはlauncherが開く64 KiB上限のRAM log、SIGXFSZはignore、core dumpは0とする案。
cacheはprocess内だけで、停止・再起動時にdumpしない。SD swap・外部cacheは使わない。
cache量は下の設定案。512 MiB機のRSS目標32 MiB以内をstage 2で評価する。cache合計はRSS上限でない。

`/etc/resolv.conf`の実体は引き続きRAMに置き、内容は次の2行だけとする。
DHCP/RA hookはDNSを更新しなくし、lease/address取得だけを続ける。
S03のRO-bind対象へUnbound設定・anchor・専用OpenSSL設定を加える段階も別実装である。

```text
nameserver 127.0.0.1
nameserver ::1
```

全DoT経路が失敗したら、状態表示は`DNS unavailable / DNSを利用できません`とする。
有効期限内のcacheは使えるが、新規解決はSERVFAIL、平文やDHCP DNSへのfallbackはしない。
1 domainのbogusやfilteringを全DNS障害と誤認しない。待機・再試行の進捗と電源断可否も表示する案。

## 最終unbound.conf案

まだ製品に入れない。launcherがUID降格・FD・専用OPENSSL_CONFを設定し、
root controllerがactive profileを置くことを前提とする。

```yaml
server:
  interface: 127.0.0.1
  interface: ::1
  port: 53
  access-control: 127.0.0.0/8 allow
  access-control: ::1/128 allow
  interface-automatic: no
  so-reuseport: no
  do-ip4: yes
  do-ip6: yes
  do-udp: yes
  do-tcp: yes
  num-threads: 1
  do-daemonize: no
  username: ""
  chroot: ""
  directory: "/run/msd-dns"
  pidfile: ""
  use-syslog: no
  logfile: ""
  verbosity: 1
  log-queries: no
  log-replies: no
  log-servfail: no
  statistics-interval: 0
  extended-statistics: no
  hide-identity: yes
  hide-version: yes
  hide-trustanchor: yes
  hide-http-user-agent: yes
  tls-upstream: yes
  tls-cert-bundle: "/etc/ssl/certs/ca-certificates.crt"
  tls-use-sni: yes
  tls-protocols: "TLSv1.3"
  module-config: "validator iterator"
  trust-anchor-file: "/etc/unbound/root.key"
  trust-anchor-signaling: no
  root-key-sentinel: no
  harden-short-bufsize: yes
  harden-large-queries: no
  harden-glue: yes
  harden-unverified-glue: yes
  harden-dnssec-stripped: yes
  harden-below-nxdomain: yes
  harden-unknown-additional: yes
  harden-algo-downgrade: no
  harden-referral-path: no
  qname-minimisation: yes
  qname-minimisation-strict: no
  aggressive-nsec: yes
  use-caps-for-id: no
  ignore-cd-flag: yes
  val-permissive-mode: no
  val-override-date: 0
  val-sig-skew-min: 0
  val-sig-skew-max: 0
  val-clean-additional: yes
  val-log-level: 0
  serve-expired: no
  prefetch: no
  prefetch-key: no
  msg-cache-size: 2m
  rrset-cache-size: 4m
  key-cache-size: 1m
  neg-cache-size: 256k
  msg-cache-slabs: 1
  rrset-cache-slabs: 1
  key-cache-slabs: 1
  infra-cache-slabs: 1
  infra-cache-numhosts: 128
  outgoing-range: 128
  num-queries-per-thread: 128
  outgoing-num-tcp: 16
  incoming-num-tcp: 16
  stream-wait-size: 1m
  ratelimit: 0
  ip-ratelimit: 0
  ratelimit-size: 64k
  ip-ratelimit-size: 64k
  ratelimit-slabs: 1
  ip-ratelimit-slabs: 1
  unwanted-reply-threshold: 0
remote-control:
  control-enable: no
include-toplevel: "/run/msd-dns/forward.conf"
```

active profile 1の全内容。2はportを8853へ、3は上表のCloudflare 4 IPとauthnameへ置換する。
**3 profileを同時に設定しない。**

```yaml
forward-zone:
  name: "."
  forward-first: no
  forward-tls-upstream: yes
  forward-addr: 9.9.9.9@853#dns.quad9.net
  forward-addr: 149.112.112.112@853#dns.quad9.net
  forward-addr: 2620:fe::fe@853#dns.quad9.net
  forward-addr: 2620:fe::9@853#dns.quad9.net
```

## 次段階の判断と受入れ

段1・段2の現行採否は[DNS設計](../../design/network.md)を優先する。
署名skewは既定値を使う。[段3](../../design/network.md#段3のrfc-5011)ではRFC 5011のRAM追跡と更新操作中のcheckpointを実装した。`auto-trust-anchor-file`はRAMの`/run/msd-dns/anchor/root.key`を指し、`unbound-anchor`を自動実行しない。長期rolloverは未確認。

stage 2はcheckconf・製品build・legal-info、DNSSEC/filtered/CD付き応答、
誤CA・誤hostname・TLS 1.2拒否、port/provider切替、両IP系の断線、OOM・log上限を試す。
A/B fresh/restartでは時刻待機→DNS→NTS、時計後退、profile偽造・firewall不正、
資格情報・loopback限定・平文53なし・SD write増分0を確認する。
本段階では全て未実施で、RAM、実機表示、PQC成立の測定値はない。
