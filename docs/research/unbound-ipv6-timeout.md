# R47: UnboundのIPv6上流timeout

## 調査の範囲

固定版はUnbound 1.26.2。製品全体のIPv6、DNSSEC、DoT、CAとhostname照合、
RAM上の状態と通常動作の書き込み0は変更しない。
[従来の記録](../experiments/2026-12-15-dual-network-services.md)の
約46秒はlocalのUDP clientが応答を待って打ち切るまでの時間である。
Unboundのconnect timeoutそのものが46秒という意味ではない。

一次資料は固定tagの
[manの原稿](https://github.com/NLnetLabs/unbound/blob/release-1.26.2/doc/unbound.conf.rst)、
[既定値](https://github.com/NLnetLabs/unbound/blob/release-1.26.2/util/config_file.c)、
[上流TCP処理](https://github.com/NLnetLabs/unbound/blob/release-1.26.2/services/outside_network.c)、
[選択処理](https://github.com/NLnetLabs/unbound/blob/release-1.26.2/iterator/iter_utils.c)、
[infra cache](https://github.com/NLnetLabs/unbound/blob/release-1.26.2/services/cache/infra.c)、
[下流応答処理](https://github.com/NLnetLabs/unbound/blob/release-1.26.2/services/mesh.c)。
Buildrootが展開した同じ版のsourceと、生成man・原稿を照合する。
現行設定は[製品設定](../../board/cardputerzero/rootfs-overlay/etc/unbound/unbound.conf)、
provider切替は[controller](../../package/msd-dns/launch.c)と
[policy](../../package/msd-dns/policy.h)を正本とする。

## manとsourceの照合

表の既定値は上流の値。製品で明記しない項目は、この値が適用される。
単位のない回数・件数とms・秒を分ける。

| 項目 | 既定値 | sourceの作用点と、R47への効果・限界 |
|---|---:|---|
| `infra-host-ttl` | 900秒 | `infra_create()`、host情報初期化。RTT・EDNS・lameの保持期間。1 queryの期限ではなく、短くすると不通上流の履歴も早く失う |
| `infra-keep-probing` | no | `infra_host()`、`infra_get_lame_rtt()`。不通hostを1 probeずつ継続調査する。cold startを短縮する設定ではない |
| `outbound-msg-retry` | 5 | `iter_server_selection()`。各delegationのaddressを選んだ回数を増やし、上限で候補から除く。forward-zoneにも適用。timeoutも消費するが時間の上限ではない |
| `unknown-server-time-limit` | 376ms | `rtt_init()`と`iter_filter_unsuitable()`。未知hostの初期RTO・選択時の評価値。DoTでは下記TCP設定が待ち時間を引き上げるため、この値だけを短縮してもconnect上限にならない |
| `max-sent-count` | 32 | `iterator.c`の送信数検査。超過でSERVFAIL。CNAME restartやreferralでresetし、DNSSECの各subqueryを含む全体のwall clock上限ではない |
| `do-ip6` | yes | iteratorのIPv6候補とIPv6 listenerを有効にする。noはR47で不採用。AAAA内容の削除とは別 |
| `prefer-ip6` | no | `iter_filter_order()`。RTT帯の候補をfamilyと試行数で選び直す。IPv6固定・到達保証ではない |
| `prefer-ip4` | no | 同じ関数のIPv4側。IPv6を禁止しないが、正常なIPv6も使わなくなる可能性がある。正常IPv6の利用維持を設定だけでは証明できない |
| `tcp-upstream` | no | 上流をTCPにする。製品はDoTを明記しており、平文TCPへ変える案は不採用 |
| `tls-upstream` | no | 製品はyes、forward-zoneもTLSを明記。暗号化は維持し、CA束とauthnameを別途必須にする |
| `tcp-auth-query-timeout` | 3000ms | `serviced_tcp_send()`。TCP/DoTではRTOが376ms以上かつこの値未満なら、この値へ引き上げる。RTOがこの値を超えるとRTOを使うため、厳密なconnect上限ではない |
| `infra-cache-min-rtt` | 50ms | 動的RTOの下限。低下だけでは未知DoTの3000ms待ちを除けない |
| `infra-cache-max-rtt` | 120000ms | 動的RTOの上限。不通判定の境界も変わる。単独queryの期限ではなく、短縮は遅い正常上流を除外するおそれがある |
| `discard-timeout` | 1900ms | `mesh_send_reply()`など。UDPへの応答がこの年齢を超えると、解決済みでも捨てる。recursion自体は継続。streamの応答は捨てない。0でこの破棄を無効にする |
| `wait-limit` | 1000件/IP | 待機応答の件数制限。msではない。0で無効。不通IPv6への待ち時間は制御しない |
| `serve-expired` | no | 古いcacheを返す機能。cold startには使えず、今回もnoを維持する |

### TCP/TLSのconnectとquery

`serviced_tcp_send()`で選んだtimeoutは`pending_tcp_query()`の`waiting_tcp`へ渡る。
`outnet_tcp_take_query_setup()`は接続を開始し、書込み待ちtimerを設定する。
TLS handshakeも同じ非同期通信経路に乗る。
送信後の読取り待ちにもtimerがあり、TCP再利用のidle時間とは別である。
したがって3000msは全queryの絶対期限でも、接続だけの独立した固定期限でもない。
TCP/DoTの失敗では`serviced_tcp_callback()`が`infra_rtt_update(..., -1, ...)`を呼び、
RTTのbackoffが次の選択へ反映される。
UDPの未知host待ちだけを調整しても、この経路は残る。

### IPv4とIPv6を混在させたforward-zone

`iter_filter_unsuitable()`が禁止address・使えないfamily・lame・不応答などを除外し、
infra cacheのRTTを得る。未知hostは376ms相当として扱う。
`iter_filter_order()`は最小RTT付近の帯域へ候補を絞る。
familyのprefer設定があれば、その帯域と試行数に対して追加の選別を行う。
`iter_server_selection()`が残った候補から乱択する。
`forward-addr`の記載順をprimary/backupには使えない。
providerの優先順位と、同じprovider内のfamily選択は別である。

## 製品controllerとの関係

現行controllerは各profileの4 endpointを並列に認証付きDoTでprobeし、
結果を`dns_combine()`で一つにまとめる。少なくとも一つの正常応答はHEALTHYとなるが、
証明書異常があればそちらを優先する。
`format_profile()`はprobeに通ったaddressだけでなく、常に4個全てを発行する。
そのためavailable=1でも、Unboundが選ぶ全IPv6 endpointの疎通は保証しない。

集合選択を実装するなら、既存のprovider優先順位を変えずに、profileごとの結果へ
familyまたはaddressの集合を加える必要がある。
除外したIPv6も再probeして復帰させ、集合変更時のUnbound再起動・cache破棄を扱う。
単にIPv6 default routeやaddressがあるだけで正常とは判定できない。
また、profile全体の証明書異常・連続REFUSED・回復の判定を弱めてはならない。
設定だけで問題を解消できるなら、この追加状態と再起動窓は避ける方が単純である。

## 既存文書との差分と、未確定の点

[既存のoption調査](component-options/unbound.md)の
「profile内のfamilyはUnboundへ任せる」「forward-addr順序は優先順位でない」
という説明はsourceと一致する。
一方、TLSの初期待ちがUDP応答破棄の1900msを超えること、
clientの45秒待ちとresolverの処理時間が異なることは説明していなかった。
この二つをR47で追記した。

[比較記録](../experiments/2026-12-16-r47-unbound-ipv6-timeout.md)で
既定値、再試行短縮、破棄無効、組合せ、IPv4 endpoint集合を分ける。

## 実測で追加した因果関係

`r47-dns-matrix-03`のbaseline、cold 5回目で、次を同じprocessのlogから確認した。

1. IPv6 DoTへ送信し、TCP error、timeout扱い、再選択を繰り返した。
2. IPv4でroot、`org.`、`debian.org.`、`www.debian.org.`の鍵を取り、
   `validation success www.debian.org. A IN`へ到達した。
3. その直後に`drop reply, it is older than discard-timeout`となった。
4. resolver内のこの処理はlog上で約2秒。一方、1回送信するlocal UDP試験は46200msで失敗した。

このrunでは約46秒の全てを上流IPv6の待ち時間とは説明できない。
既定1900msを超えた正常応答の破棄が、local clientの待ち期限まで返答をなくした。
`services/mesh.c`の`mesh_send_reply()`と`mesh_serve_expired_callback()`が、
UDPで経過時間が閾値を超えた場合だけこのlogを出してreplyを破棄する。
製品は`serve-expired: no`なので、当該正常応答の経路は前者である。
source上の条件だけでなく、当該queryのDNSSEC成功と破棄logまでつながった。
以前の#384の失敗すべてが同じ破棄であったかは、当時の後半log欠落のため未確認。

SIGHUPもcold startの代用にはならない。
`daemon/daemon.c`の`daemon_apply_cfg()`は`infra_adjust()`を呼び、
`services/cache/infra.c`はsize条件が変わらなければ既存cacheを保持する。
比較ではprocessを停止して起動し直す。

## 採用する設定

設定だけのcombinedを採用する。`discard-timeout: 0`で検証済みUDP応答の破棄をなくし、
`tcp-auth-query-timeout: 1000`、`infra-cache-max-rtt: 2000`、
`outbound-msg-retry: 2`で到達不能な上流への待ちと再試行を短くする。
破棄無効だけではWi-Fi側が11.32〜14.76秒で、事前に決めた10秒以内を満たさない。
組合せはcold 2.04〜3.01秒、USB切断後6.03〜6.73秒で各5回成功した。
IPv4集合への固定だけでは切断後2回のUDP timeoutが残った。

IPv6、validator、TLS1.3、CA・hostname検証、provider優先順位を変えない。
新たなfamily判定・復帰の状態やdaemon再起動は加えない。
`discard-timeout`は再帰queryの上限ではなく応答破棄の設定である。
loopback限定、同時query 128、送受信TCP各16、既定wait-limitの件数制限は維持する。
cache、infra、profile、statusは従来どおりRAMだけに置く。

これは全queryが1秒または2秒で終わる保証ではない。
動的RTT・再試行・DNSSEC chain全体でquery時間は伸びる。
遅いが正常な上流を早めに見切る可能性はあり、fixtureの数値を全Internetへ一般化しない。
実機と遅延・lossの大きいnetworkは残る受入れとする。

現行mainの時刻binaryに揃えて再生成した製品では、
正常なIPv6 fixtureのcoldが630/640/660ms（最小/中央値/最大）、5回とも成功した。
実IPv6 DoT、CA・hostname違いとTLS1.2の拒否、bogusのSERVFAIL、書込み差分0を確認した。
一方、full試験ではgateway遮断後にproviderがunavailableとなる窓のDNS失敗も観測した。
これはlistener停止中で、DNSSECの上流再試行とは区別する。
gateway到達性の検知やprovider復旧の設計は変更していない。
詳しい失敗と追加受入れは[実験記録](../experiments/2026-12-16-r47-unbound-ipv6-timeout.md)に残す。
