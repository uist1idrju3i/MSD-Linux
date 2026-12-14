# 必須ICMPの受信方針

状態: host規則検査済み。QEMUのPMTUと負条件は実施待ち。
製品の`/etc/nftables.conf`だけを変更し、forwardの既定拒否とoutputの既定許可を維持する。
DHCP・RAの利用optionを制限する変更とは別commitにする。

## 既存規則と変更点

既存規則にはIPv4の3・11・12、IPv6の1・2・3・4、hop limit 255のNDPが既にある。
型を追加する必要はない。ただし、先行する`ct state established,related accept`では
型だけを見てredirect等を確実に拒否する契約にならない。
旧規則でのredirect通過はQEMU未測定であり、通過を実測済みとはしない。
また、MLD queryは今回の利用者の明示許可集合に含まれないので削除する。

許可するICMPを先に判定し、それ以外のICMPはconntrackの一括許可より前で捨てる。
許可したエラーはrelatedに限定せず、invalidの一括dropよりも前に置く。
引用されたflowがconntrackから消えた後の通知まで失わないためである。
ICMP自身のchecksum・引用packet・PMTU値の検証はkernelに委ね、独自parserを製品に追加しない。
loopbackは従来どおり許可する。ここでの型制限は外部からの入力に適用する。

## RFC別の採否

| 一次資料 | 対象 | 採否 | 理由と範囲 |
|---|---|---|---|
| [RFC 1191](https://www.rfc-editor.org/rfc/rfc1191) §3・§4 | IPv4 type 3 code 4 | 許可 | Fragmentation Neededから経路MTUを下げるために必要 |
| [RFC 4884](https://www.rfc-editor.org/rfc/rfc4884) §4.1〜§4.3 | IPv4 type 3・11・12 | 許可 | 引用された通信の到達不能・時間超過・parameter異常を通知する。拡張形式があることは他の型を開く根拠にしない |
| [RFC 4890](https://www.rfc-editor.org/rfc/rfc4890) §4.3.1・§4.4.1・付録A.2 | IPv6 type 1・2・3・4 | 許可 | PTBを含む通信のエラー。RFCのcode別最小推奨よりも、利用者が承認した型単位の集合を優先する |
| RFC 4890 §4.4.1、[RFC 4861](https://www.rfc-editor.org/rfc/rfc4861) §6・§7 | NDP 133〜136 | hop limit 255で許可 | RAはlink-local、RSはlink-local又は未指定source。NS/NAはDADを妨げない |
| RFC 4890 §4.3.1・§4.4.1 | echo request・reply | 許可しない | RFCは疎通確認も推奨するが、今回の利用者の型一覧にはない。外向きpingのreplyも明示許可しない |
| RFC 4890 §4.4.4 | redirect・router renumbering | 許可しない | 利用者の方針に従う。既存flowに関連していても型制限を先に適用する |
| RFC 4890 §4.4.1のmulticast制御 | MLD等の他の型 | 許可しない | 利用者の明示集合を優先する。MLD snoopingを使う実networkでの影響は未確認 |

RFC 4884はメッセージ拡張の仕様であり、firewallの必須許可集合そのものを定義する文書ではない。
この表はRFC全体への適合宣言ではなく、利用者の採否を記録する。

## relatedへ限定しない根拠と試験

固定kernel `a40f735325391b1705161b07f36ed45e1bf04521`の
[IPv4実装](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/net/netfilter/nf_conntrack_proto_icmp.c)と
[IPv6実装](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/net/netfilter/nf_conntrack_proto_icmpv6.c)は、
引用されたtupleと既存conntrackを結び付けてRELATEDにする。
tupleを読めない場合や対応するentryがない場合はRELATEDにならない。
従って、relatedはICMPがPMTUDに必要かどうかの完全な判定ではない。

試験では追跡中のUDPと、試験用にUDP conntrack timeoutを短くしてから遅延通知する条件を分ける。
IPv4では後者の非related counterが1となり、そのsocketのPMTUも1000から800へ下がった。
追跡中のIPv4も1000から800、IPv6のPTBも1400から1280へ下がった。
同じ送信元からechoとredirectも送った。入口counterは各型で増え、受信側raw socketでは全て0だった。
PMTU通知の受信を正の対照にし、「何も届かなかった」だけを拒否の証拠にはしない。

`msd-firewall check`と監視processの再検査も同じ3 chainの構造で成功した。
raw logと失敗した初回は[実験記録](../../experiments/2026-12-14-p1-icmp.md)へ残した。
IPv6の期限後通知、実機のrouter・NIC・multicast運用は別に残す。
