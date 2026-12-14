# DHCPの利用optionとIPv6 privacy address

- 状態: QEMU 1回の採用runで成立を確認。実機等は未確認
- 基準commit: `8d204e76a73699e07c2e7401cd22ddf76a0f7db1`
- 関連: [network設計](../design/network.md)

## 計画と採否の基準

試験専用APのDHCPからDNS・domain・hostname・NTP・未知の224を配る。
製品設定で処理せず、resolverとhostnameを変更しないことを確かめる。
RAからはprefix・MTU・RDNSS・DNSSL・未知の253を配り、temporary addressが付くことを確かめる。
DHCPのMTU 1000は拒否せず、上流どおり適用される値を記録する。
MTUの範囲による合否判定は廃止する。

機能の成立を調べる1回の試験であり、性能の結論には転用しない。
既知のwriteでblock counterを校正し、idleと試験全体で永続writeが0であることを要求する。
既存のhwsim接続6条件とfirewall監視の故障注入も維持する。
公開試験accountのA再起動で行い、fresh A/Bや実機の受入れとは分ける。

## 条件と手順

既存のwarmな`output-kernel-hardening-product`を使い、msd-networkをrebuildした。
固定kernelのfragmentと現行overlayを反映してimageを再生成する。
製品にはDHCP・RA serverを入れない。AP namespace内の試験fixtureだけで送信する。
可変状態とprivacyのsecretは`/run/msd-network/dhcpcd`内に限る。
実行した入力・binaryのhashはrunnerのmetadataに記録する。

ホストはUbuntu 26.04.1 LTS、Linux 7.0.0-48-generic。
Buildroot 2026.11、cross GCC 15.3.0、製品kernel 6.18.64-v8を使った。
QEMUは開発用OCIの11.1.3で、binary SHA-256は
`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。
OCI image IDは`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
warmな既存出力の機能試験であり、build時間の比較はしない。

```sh
docker/msd-dev python3 tests/msd-network/run.py
docker/msd-dev python3 tests/msd-network/hwsim_test.py
docker/msd-dev python3 tests/msd-network/hwsim_qemu.py --build output-kernel-hardening-product --out output/p1-dhcp-fixture-01 --prepare-only
docker/msd-dev python3 tests/msd-network/hwsim_qemu.py --build output-kernel-hardening-product --out output/p1-dhcp-qemu-01 --prepared output/p1-dhcp-fixture-01 --seed output/p1-monitor-qemu-02/disk.img
```

## 結果

採用runは`p1-dhcp-qemu-06`で、576秒、status 0。
hostは49 tests、25.573秒、OK。wire表は249行でmissing=0・extra=0。
build option表は301行でmissing=0・extra=0、最終設定のpolicy検査は1。
失敗した試行も、この記録と同名のCSVへ残す。

初回QEMU（241秒、status 1）はprivacy待ちで終了した。
DHCPv4・監視故障2条件・再接続は成功したが、dhcpcd logに
`reject RA (option rdnss)`が繰り返し記録された。
固定版`ipv6nd.c`の受信検査は、nooption対象を含むRA全体を拒否していた。
NDのallow/nooptionを撤去し、固定hookでDNS等を反映しない方式へ直した。
この失敗をMTUやRA checksumの問題と断定しない。
Linuxで一時addressを生成し送信元にも優先するため、起動時にuse_tempaddrを2とする。

2回目（135秒）と診断付き3回目（143秒）はnetwork起動で失敗した。
3回目のtraceは最初のprintfが成功した後のreadで終了1となることを示した。
診断用catでall/use_tempaddrは2、defaultは0と確認し、全interfaceへの設定前に止まったことを確認した。
procfsに対するread builtinの失敗理由は未確定。読み戻しをcatへ変更して再検証する。

4回目（243秒）はnetwork起動・RA prefix・監視故障と再接続まで成功したが、privacyの表示待ちで止まった。
固定BusyBoxの`ipaddress.c`はIPv6でもIFA_F_TEMPORARYと同じbitをsecondaryと表示し、temporaryとは表示しない。
従って従来のgrepはtemporary addressがあっても必ず失敗する。
このrunだけでは一時addressの有無を断定せず、secondaryかつtentative等でないaddressを待つ検査へ直す。
選ばれた送信元も`ip -6 route get`で確認する。

5回目（207秒）はtemporary addressと、その送信元としての選択を確認した。
一方、BusyBoxのroute表示にはRTAX_MTUの表示処理がなく、mtuという文字列のgrepで停止した。
MTUが適用されていない証拠とはせず、UDP socketのIP_MTUを読む検査へ変更する。
このrunの製品のtcp_mtu_probingは0だった。

6回目は全条件を完了した。temporary addressはIFA_F_TEMPORARYのbitと、
送信元選択の一致で確認した。UDP socketのIP_MTUは1000だった。
DNS・domain・hostname・NTPと未知のDHCP optionはlease出力へ反映されず、
resolverはloopback 2行のままで、hostnameも変更されなかった。
RDNSS・DNSSL・未知optionを含むRAからSLAACを継続した。
RA optionの解析自体を禁止するのではなく、固定hookがDNS等を使わないことの確認である。

```text
TCP_MTU_PROBING=0
DHCP_LIMITS_PRIVACY=PASS
DHCP_LIMITS_UPSTREAM_MTU=1000
DHCP_LIMITS_UNUSED_OPTIONS=PASS
HWSIM_WRITE_CALIBRATION=PASS
HWSIM_IDLE_WRITES=0
HWSIM_PRODUCT_WRITES=0
HWSIM_ALL_PASS=1
HWSIM_GUEST_EXIT=0
HWSIM_QEMU status=0 seconds=576
```

WPA2 16秒、SAE 16秒、誤password 33秒、不在SSID 70秒、PMFなし21秒、
DHCPなし159秒。監視のflushは1秒、killは初回検査で停止済みだった。
試験用fixtureは同じprepare commandの出力先を`p1-dhcp-fixture-02`へ、
実行先を`p1-dhcp-qemu-06`へ変えて作った。
no patch・no inspection processの方針を維持し、tcp_mtu_probingの製品設定は変更していない。
これは本記録の実施時点の値0を示す。後日の利用者決定では1を採用した。
現在の方針と0/1の比較は[別の実験記録](2026-12-14-p1-tcp-mtu-probing.md)へ分ける。

ShellCheckは旧guardの単独の`! grep`ではerrexitが働かないことを指摘した。
6回目のlease出力を独立に抜き出して照合し、不要optionがないことを再確認した。
guardは明示的なifとexit 1へ直し、正常・空・不要option入りのunitを追加した。
後続のICMP試験でも新しいguardを使う。

生logと実行時のsource写し・hashは
[証拠archive](2026-12-14-p1-dhcp-limits-evidence.tar.gz)に127 filesを保存した。
SHA-256は`06ebb0883afd957a85186b720b3c8993e5f1610e7d8e86594505d7b20a598b80`。
archive内の各fileと元のSHA-256を照合した。
失敗runの古いoverlay本文は保存しておらず、hashとtraceで分かる範囲に限って原因を述べる。

## PR #378のDHCPv6再送option修正

基準commitは`d281777`。reviewで、取得手順に必要な82と83までnooptionに入れた誤りが見つかった。
固定版10.5.2の定義表662・663行は、ともにrequest印を持つ。
`dhcp6.c`のORO構築は`dho_policy_opt_requested()`を使い、remove集合のoptionを外す。
設定からdhcp6_82・dhcp6_83を外し、既定の要求を復元する。
[RFC 8415 §21.24・21.25](https://www.rfc-editor.org/rfc/rfc8415#section-21.24)と
[RFC 9915 §21.24・21.25](https://www.rfc-editor.org/rfc/rfc9915#section-21.24)に従う。
要求はSolicitのOROに82、Information-requestのOROに83を含めるMUSTである。

値の扱いは上流に任せる。ただし、sourceの処理は「丸め」ではない。
`dhcp6_adjust_max_rt()`は60〜86400秒だけを採り、範囲外を無視する。
同関数はnooptionのremove集合を参照しないため、今回直すのはまずOROの要求欠落である。
独自のvalidator、上流patch、永続writeは追加しない。

既存fixtureはDHCPv4とRAだけで、DHCPv6の応答・ORO捕捉は備えていない。
hostのconfig試験で82・83の数値名とsymbol名がnooptionにないことを確認し、
表のrequest印と採否、固定sourceの249件を照合する。wire捕捉は未実施として残す。
性能測定ではないため、各検査を1回実行した。
`docker/msd-dev python3 tests/msd-network/run.py`は52 tests、26.032秒、OK。
`docker/msd-dev tests/msd-firewall/run.sh`は14 tests、0.448秒、OK。
`dhcp-options.py --source output-kernel-hardening-product/build/dhcpcd-10.5.2 --record`は、
`DHCP_WIRE_OPTION_COVERAGE rows=249 missing=0 extra=0`を出力した。
表の変更は82・83の採否2行だけで、母集団は変えていない。
これらはsource・設定・hostの結果であり、旧QEMUの結果をDHCPv6修正のwire検証には使わない。

## 未確認

実機のNIC・SD・LCD・keyboard、fresh A/B、DHCPv6 serverからの配布は未確認。
address・gateway・prefixの独自検査は追加しない。上流とkernelの検査が全ての異常値を拒否するとは主張しない。
