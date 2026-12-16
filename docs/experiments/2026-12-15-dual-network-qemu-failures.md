# 併用方式のQEMU治具の失敗と訂正

[実験の本記録](2026-12-15-dual-network-qemu.md)へ戻る。
製品を修正した記録ではない。失敗した治具と部分的な観測を区別する。
元の出力は削除せず、同じrun IDを再使用していない。

## 初期の試行

| run IDの`dual-`以降 | 終了状態 | 秒 | 原因と扱い |
|---|---:|---:|---|
| control-wpa2-01 | 1 | 300 | 有線のaddress取得を待つ段階で失敗。初期のネットワーク設定とlog採取方法が不十分だった。有効な対照の結果には数えない |
| control-wpa2-02 | 1 | 293 | setup、有線up、5回のdown/up後、BusyBoxの`ip`が`replace`を拒否した。gateway障害を注入できていない |
| candidate-wpa2-01 | 1 | 7 | QEMUの`ipv6-prefix`にprefix長も渡していたため、起動前にparseが失敗した。`ipv6-prefixlen`へ分けた |
| candidate-wpa2-02 | 1 | 545 | 有線のrelease後、control経由のrebindが`Operation not permitted`で失敗した。address喪失の試験をnetlinkのaddress削除とlink復帰へ変更した |
| candidate-sae-01 | 1 | 796 | 保存後に同一bootでserviceを再起動し、自動復元を期待した。boot内のloaded markerによる抑止を無視した期待だった |
| candidate-wpa2-03 | 1 | 751 | 同じ復元試験の誤り。SAEと並行して実行していた。抑止を消して成功扱いにせず、新しいbootによる復元を別の治具にした |

最初の候補では、`sync_policy()`の有線制御を広く取り除きすぎ、
保存設定のresume処理も失っていた。最終候補は2つの条件だけを変え、
resume、generation、3試行、300秒の処理をそのまま残す。
回帰試験はresume処理とdeadlineが残ることも検査する。
初期候補の切替数値は、最終候補の中央値に混ぜない。

`control-wpa2-03`は終了0、391秒だった。ただし、この段階の有線IPv6 prefixは
`fec0::/64`で、IPv6のTCP宛先も同じon-linkのhost addressだった。
最終試行では有線を`2001:db8:88::/64`、Wi-Fiを`2001:db8:77::/64`へ分ける。
通常のon-link通信とは別に、試験時だけ有線のprefix routeを外し、
IPv6 default routeを使う実通信も採取する。

## gateway障害の負荷が効いていなかった

初期のARP固定では、誤ったMACを設定してもTCP応答が返った。
したがって、この試行をgateway不通の証拠には使わない。
最終治具ではQEMUの`filter-buffer`で有線backendの送受信を1000秒保留する。
その間、guestのcarrier、address、default routeを残したまま新規TCPを試す。
保留時間の満了前にfilterを取り除いて復旧する。
これは物理gatewayの故障ではなく、backend全体の到達不能を模擬する。

## DNSとNTSの判定

admin commandが終了0でも、DNSの応答やNTSの認証が成功したとは扱わない。
CSVはcommandの終了、DNS queryの結果、NTSの同期値、run全体の終了を別々に残す。
初期候補ではDNS timeoutと`nts_ke_probes_good=0`を観測した。
復帰した有線ではDNSの`rcode=0 ad=1`も観測した。
これだけでは、切断前からNTSが正常だったことも、切断後の継続も証明できない。
最終結果と外向きIPv6の条件は本記録に示す。

## 追加時間計測の初回

`dual-timing-wpa2-01`は171秒、`dual-timing-sae-01`は172秒、終了1だった。
いずれも`dual-setup`のservice startが終了1となった。
この時は保存復元用のrootfs再生成と合わせて4試行を並行実行していた。
成功した本試行と候補monitorのELF hashが一致し、変更した時間計測関数は
setup中には呼ばれないことを確認した。負荷や起動状態の競合は未確定である。
この失敗を除外せずCSVへ残し、追加試行は別ID、低い並列数で行う。

復元治具の最初の起動commandは、DockerのPATHに`fakeroot`がなく終了127だった。
VMは起動していない。環境を確認し、build済みの
`output-kernel-hardening-product/host/bin/fakeroot`を指定して実行した。

初期のhost診断はDocker wrapperへ標準入力でPythonを渡したため、
本文が実行されず空のlogになった。終了0を診断の成功とは扱わず、
`python3 -c`で実行した別logと区別した。
