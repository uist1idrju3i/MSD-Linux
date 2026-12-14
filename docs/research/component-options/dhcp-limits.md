# dhcpcd 10.5.2の利用option

固定版は10.5.2。部品と版は更新せず、patchも新しい検査processも追加しない。
2026-12-14に公式release APIで確認した最新版は10.5.3。
両版の`dhcpcd-definitions.conf`と`dhcpcd.conf.5.in`は同一で、今回のwire定義と設定項目に差はない。
これは版更新の承認ではない。製品は依頼どおり10.5.2を維持する。
[部品の比較と全build option](network-stage1.md)を維持する。
設定は`board/cardputerzero/rootfs-overlay/etc/msd-network/dhcpcd.conf`。

## 母集団と一次資料

[配布source](https://github.com/NetworkConfiguration/dhcpcd/releases/tag/v10.5.2)の
`src/dhcpcd-definitions.conf`にあるdefine・define6・definendを全て抽出した。
[全wire option表](dhcp-wire-options.csv)のdefault列は定義表のrequest印であり、
protocol手順が必須で送るoptionの一覧ではない。取得手順に必要なID・lease・時刻情報は維持する。
表の利用対象は検証済みの安全値という意味ではない。上流の処理対象として残すという意味である。
未知のDHCPv4 optionもcode 1〜254の不要値を数値で除外する。
DHCPv6は固定版で定義された不要optionを除外する。未定義の値の意味を自作しない。
SOL_MAX_RT（82）とINF_MAX_RT（83）は取得手順の制御情報であり、除外しない。

```sh
python3 tests/msd-network/dhcp-options.py --source output/p1-dhcp-options/dhcpcd-10.5.2
```

## 関係する実行時設定

既定値と動作は固定版の`src/dhcpcd.conf.5.in`と`src/if-options.c`による。
以下は全runtime設定の一覧ではなく、今回の制限に関係する設定の採否である。
全wire optionの機械照合とは母集団を分ける。

| option | 意味・上流既定 | 製品での扱いと理由 |
|---|---|---|
| allowinterfaces / denyinterfaces | 対象interfaceのpattern。既定は除外なし | eth*・en*・usb*・wlan*だけ許可 |
| duid ll | DUID-LL。通常は既存DUIDを再利用又は生成 | RAM内だけで再利用。SDへ保存しない |
| slaac hwaddr / private / temporary | 通常はMAC由来。privateはRFC 7217、temporaryは一時addressを追加 | private temporaryを採用。secretもDBDIRのRAM内 |
| net.ipv6.conf.*.use_tempaddr | Linux既定0。1は一時addressを有効化、2は送信元にも優先 | 既存interfaceとdefaultを2にする。起動時に読み戻す |
| noipv4ll | 既定で利用可能なIPv4LLを停止 | 利用可能なaddressとして数えないため停止 |
| option | 要求optionを追加。定義表のrequest印も要求に使う | subnet・router・broadcast・classless route・MTUを明示 |
| nooption | v4/v6はoptionを処理対象から除外。NDはそのoptionを含むRA全体を拒否 | 不要なv4 code全体と既知の不要v6を除外。NDには指定しない |
| require | 指定optionの存在を要求。値域を検査しない | DHCP message typeとserver identifierを要求。BOOTPだけの応答は採らない |
| reject | optionがあるmessage全体を拒否。既定は指定なし | DNS併送だけでlease全体を失わないよう不採用 |
| allow | 許可集合。v4/v6では初回に上流の既定許可集合も入る | 指定しない。NDで未知optionを拒むとRA全体を失う。v4/v6はnooptionを使う |
| anonymous | 既定無効。最小許可集合と識別情報の削減 | 既定集合にDNSが残るため制限の代用にしない |
| static interface_mtu / mtu | 既定は強制値なし。配布値を固定値で置換 | 不採用。利用者判断により上流の動作を維持 |
| whitelist / blacklist | DHCP serverの送信元を選別。既定は指定なし | 信頼済みserverの固定値がないため設定しない。gatewayの安全性検査ではない |
| ipv6 / ipv6rs / ipv6ra_autoconf | 既定有効。IPv6・RA・SLAACを使用 | 維持。IPv6無効化で未確認を隠さない |
| ipv6ra_own / ipv6ra_own_default | RA経路をdhcpcd側で扱う設定。Linuxの上流動作に従う | 手動の追加指定なし |
| nodhcp6 | 既定はDHCPv6利用可能 | 指定せず取得手順は維持。DNS・NTP等の設定は除外 |
| script / nohook | 通常はdhcpcd-run-hooksを呼ぶ | 固定のmsd-network-resolvのみ。DNS・hostname・NTPを変更する汎用hookは呼ばない |
| persistent / lastlease / fallback | 既存leaseや代替設定の利用 | 手動指定しない。保存先自体をRAMに限定 |
| env / define / define6 / definend / vendopt | hook変数や独自optionを定義できる | 製品設定では追加しない。未知の値に副作用を与えない |

異なるprotocolの名前を同じnooption行へ混ぜない。最初のtokenでoption空間が選ばれるためである。
NDは例外である。`ipv6nd.c`の受信時検査は不許可optionがあればRA全体を捨てる。
RDNSS・DNSSL・未知optionを含むRAからもSLAACを維持するため、NDに許可集合を作らない。
DNS等は一時的に解析・保持され得るが、固定の`msd-network-resolv`はその値を使わない。
汎用hookを呼ばず、resolver・domain・hostname・NTPへの反映を防ぐ。未知optionから新しい処理を起動しない。

## DHCPv6の再送上限とORO

PR #378のreviewで、82と83を除外していた誤りを修正した。
[RFC 8415 §21.24](https://www.rfc-editor.org/rfc/rfc8415#section-21.24)・
[§21.25](https://www.rfc-editor.org/rfc/rfc8415#section-21.25)と、
[RFC 9915 §21.24](https://www.rfc-editor.org/rfc/rfc9915#section-21.24)・
[§21.25](https://www.rfc-editor.org/rfc/rfc9915#section-21.25)は、
SolicitのOROに82、Information-requestのOROに83を含めることをMUSTとする。

| option | 固定版10.5.2の既定 | 製品の採否と値の扱い |
|---|---|---|
| SOL_MAX_RT（82） | `dhcpcd-definitions.conf:662`にrequest印あり | nooptionから外し、既定の要求を復元。60〜86400秒の有効値を上流が採る |
| INF_MAX_RT（83） | 同fileの663行にrequest印あり | 同様に復元。範囲外は上流が無視する。独自の検査や丸めは加えない |

`if-options.c:1286–1298`はnooptionをremove集合へ入れる。
`dhcp-common.c:251–264`の`dho_policy_opt_requested()`がそれをOROから除外し、
`dhcp6.c:1115–1157`が要求対象だけを送信option 6へ入れる。
一方、受信の`dhcp6_adjust_max_rt()`（3376〜3410行）はremove集合を見ずに値を探す。
nooptionが受信時の再送上限処理も止める、とは扱わない。
有効値は60〜86400秒、範囲外は無視であり、上流も範囲の端へ丸めない。
wire定義249件の照合とconfigの回帰試験を行う。DHCPv6 server・ORO捕捉の既存fixtureはなく、
実際に送信したSolicitとInformation-requestのOROは未確認である。

## addressと経路の検査の境界

利用者の判断により、設定で制限できる範囲だけを使う。独自の正当性検査は追加しない。

| 項目 | 上流で確認した処理 | 製品で追加しないもの |
|---|---|---|
| classless route | `dhcp.c`のRFC 3442 decodeはprefix長32超とpayload不足を拒否する。/0は既定経路として有効 | /0の一律拒否、loopback・multicast等の独自表 |
| 旧static route | 長さが8の倍数の組を処理する。gateway 0等の扱いは上流に従う | 独自のgateway分類 |
| gateway | 上流が経路を構築してkernelへ渡す | 自分と同じsubnetであることの独自強制。到達性・正当性は保証しない |
| IPv6 prefix | RA/SLAACとDHCPv6の固定版処理を維持 | 追加processによるprefixの選別 |
| DHCPv4 MTU | `dhcp_get_mtu()`は68未満を68へ丸め、経路のRTAX_MTUに渡す | 1280〜1500の範囲検査 |
| IPv6 MTU | RA処理は1280未満を無視し、link MTU超ならlink MTUへ制限する | 独自の上限・下限 |

RFC 2131・RFC 2132・RFC 3442・RFC 4861・RFC 4862を上流処理の根拠とする。
偽のDHCPやRAによる通信妨害を防げるとはしない。

## TCPのMTU probing（後日の利用者決定で1を採用）

固定Raspberry Pi kernelの`Documentation/networking/ip-sysctl.rst`を読んだ。
`net.ipv4.tcp_mtu_probing`はTCPのPacketization-Layer PMTUDであり、DHCP MTUの検査ではない。

| 値 | 動作 | 利点 | 危険・制限 | 採否 |
|---|---|---|---|---|
| 0 | 探索しない | 追加探索とMSS変更を避ける | ICMP black holeで大きいTCP packetが止まり得る | 導入前のQEMUで0を観測。後日の決定で1へ置換 |
| 1 | 通常は無効。ICMP black holeを検出した時だけ探索 | ICMPが届かない経路でもTCPを回復できる場合がある | 検出までの再送・遅延がある。輻輳や攻撃による損失でMSSが下がり得る。UDPを救済しない | 採用。S45からRAMのsysctlへ1を書き、読戻す |
| 2 | 常時有効。初期MSSはtcp_base_mss | 初めから小さいpacketで探索 | 正常経路でも追加探索と初期性能低下 | 不採用 |

一次資料: [固定kernelの参照先](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/Documentation/networking/ip-sysctl.rst)、
[RFC 4821](https://www.rfc-editor.org/rfc/rfc4821)。正確なkernel版と実測値は実験に分ける。

同じ固定版の
[`tcp_timer.c`](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/net/ipv4/tcp_timer.c)も確認した。
`tcp_write_timeout()`から再送の経過に応じて`tcp_mtu_probing()`を呼び、
値0なら直ちに戻る。値1は再送を手掛かりに探索を有効にするため、
ICMP遮断以外の損失と完全に区別する仕組みではない。
Wi-Fiのpacket損失を誤検出する危険もある。小さいsizeが最長10分ほど続く目安になる。
`tcp_probe_interval`の既定600秒が根拠だが、厳密な回復上限ではない。
固定版の[`tcp_output.c`](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/net/ipv4/tcp_output.c)は、
再探索に送信状態などの条件も要求する。
[QEMUの0/1比較](../../experiments/2026-12-14-p1-tcp-mtu-probing.md)と、
実際のWi-Fi損失による誤検出の未確認を分ける。
