# task 72: DNS停止中の通知と再検査

- 状態: 実装・host/QEMU受入れ済み。実機は未確認
- 日付: 2026-12-16
- 関連: [先行調査](2026-12-16-t72-dns-gateway-recovery.md)、[network設計](../design/network.md)

## 目的と採否の基準

利用者が選んだ、link/address/routeの通知による前倒しとDNS_OFFの10秒周期を実装する。
平文DNSへのfallback、gatewayの定期疎通監視、新たな権限は加えない。
稼働中の5秒tick、上位providerの30秒周期・連続3回の条件は変えない。

結果を見る前の基準は次のとおり。

- hostで10秒周期、通知の集約、検査完了後2秒の最小間隔、socket失敗時の周期継続を確かめる。
- 製品buildのgateway障害・回復・USB切断・Wi-Fi DNSの順序で、自動復帰を確認する。
- 同じ測定器で変更前後を各1 boot測る。性能分布の比較ではなく、経路と自動復帰の確認とする。
- DNS QEMU A/Bと製品dual DNSのWPA2/SAEを実行する。
- 通常操作のblock write増分は0 sectorsとする。DNSSEC・DoT・CA/hostname検証を維持する。

## 変更と権限

controllerのNETLINK_ROUTE socketはlink、IPv4/IPv6 address、IPv4/IPv6 routeを購読する。
socketはnonblockingかつclose-on-execとし、probe子processは既存のclose_rangeで閉じる。
kernelからの通知だけを読み、最大64 datagramずつ処理して1件の保留へまとめる。
検査中の通知も次回にまとめる。検査完了から2秒以内にはeventによる次の検査を始めない。
socketの作成・bind・読取り・overflow等に失敗したら閉じ、10秒周期だけを続ける。
状態はprocessのRAMだけに持ち、新たなfile・永続書込み・logは加えない。

host試験環境はDockerの`--cap-drop ALL`と`no-new-privileges`である。
最初の試験は、製品用accountがhostにないため失敗した。
次のUID変更による試験も、hostにSETUID/SETGID capabilityがないため失敗した。
最終の試験はcapabilityを空にしたprocessで実際のgroup購読と空queueを確かめる。
製品のUID・capability・sandboxの設定は変更しない。

## 条件と手順

基準はorigin/mainの`c5ab49b`。先行調査の11ファイルを同じbranchへ持ち込んだ。
変更前の製品imageは先行調査と同じR47 imageを使う。
両側で同じ測定器を使い、kernel buffer解除後とUSB操作の前後にguest uptimeを追加する。
USB操作は前後の時刻で挟み、available=1の1秒samplingとの差を測る。
既にavailable=1なら、USB切断後に新たな復帰待ちがあったとは数えない。
gatewayのbuffer解除から最初のguest markerまでのhost側遅延は測定に含められない。

```sh
docker/msd-dev python3 tests/msd-dns/run.py
docker/msd-dev python3 tests/msd-network/dual_test.py
docker/msd-dev python3 tests/msd-network/dual_qemu.py --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim --seed output/wpa-2.12.2-hwsim/disk.img --mode product --auth wpa2 --scenario dns-gateway --out output/t72-off-baseline-01
docker/msd-dev make -C output-kernel-hardening-product msd-dns-dirclean
docker/msd-dev make -C output-kernel-hardening-product
```

生成後は`output/t72-off-after-01`へ同じscenarioを実行した。
測定器は同一で、変更前は単独実行、変更後はDNS QEMUと一部並行した。
host負荷とprobeの位相は統一していない。boot時間や性能分布の比較には使わない。
QEMUの測定は実機のSD/FTL書込み、Internet全体、RF、消費電力の保証ではない。

## 結果

### gateway回復とUSB切断

[変更前の84観測](2026-12-16-t72-dns-off-recheck-baseline.csv)、
[変更後の86観測](2026-12-16-t72-dns-off-recheck-after.csv)、
[時間とqueryの集計](2026-12-16-t72-dns-off-recheck-summary.csv)を残す。
CSVのlineはCRを除いた生logの行に対応する。

| 項目 | 変更前 | 変更後 |
|---|---:|---:|
| gateway回復後markerのuptime秒 | 300.33 | 259.34 |
| 最初のavailable=1観測のuptime秒 | 332.85 | 260.89 |
| markerからの秒数 | 32.52 | 1.55 |
| buffer解除から最初のavailable=1観測までの区間、秒 | 32.52〜41.34 | 1.55〜11.72 |
| USB操作を挟むuptime秒 | 314.26〜319.59 | 273.80〜279.06 |
| USB操作から最初のavailable=1観測までの区間、秒 | 13.26〜18.59 | 操作前からavailable=1 |
| 両接続でのquery、ms・終了値 | 1660・0 | 1470・0 |
| 回復後のquery、ms・終了値 | 420・1 | 1920・0 |
| USB切断後Wi-Fiのquery、ms・終了値 | 300・1 | 340・0 |
| 最後のWi-Fi query、ms・終了値 | 5910・0 | 300・0 |
| mmcblk0 sectorsの全観測 | 1344 | 1344 |
| 通常操作の増分、sectors | 0 | 0 |

buffer解除時刻は、解除前の`gateway-later` snapshotと解除後markerで挟んだ。
USB操作も前後markerで挟んだ。区間は操作時刻の不確かさを含む。
availableの実際の遷移はsamplingの間にあり、表は最初の観測までの時間である。
変更後のUSB切断では、新たな復帰待ちは観測されず、全snapshotと照会が正常だった。
snapshot間の瞬断が全くなかったことの証明ではない。

両runとも一度OFF・PID 0・listener 0となり、再起動操作なしでCloudflareへ戻った。
gatewayのbuffer解除自体はkernelのlink/address/route通知ではない。
したがって今回の1.55秒だけを、通知による前倒しの実測値とは扱わない。
10秒周期と通知の処理はhostで分けて確認する。
通知128件を一つの保留へまとめ、2秒未満では再検査しないこと、
通知を受けても稼働中の5秒tickを前倒ししないこと、
poll/recvmsgの異常では10秒周期まで待つことを、時計と通知を差し替えた実際のwait関数で確かめた。

### hostと製品build

```text
Ran 34 tests in 3.192s
OK
Ran 28 tests in 0.119s
OK
DUAL_QEMU status=0 seconds=358
DUAL_QEMU status=0 seconds=305
```

hostの追加wait試験は初回compile時に`_GNU_SOURCE`の位置が遅く、
`pipe2`の宣言が見つからず失敗した。試験側のinclude前へ移して再実行した。
製品sourceの再修正はしていない。失敗logも残した。
製品buildはmsd-dnsをdircleanして完了した。
既存のsortlistにないkernel moduleのwarningは先行R47 buildにもあり、今回も残った。

### DNS A/Bと製品dual DNS

```text
DNS_QEMU slot=A fresh=1 status=0 seconds=845
DNS_QEMU slot=B fresh=1 status=0 seconds=992
DNS_IPV6_DOT_QUERIES=69
DNS_CREDS_AND_ZERO_SD_WRITES=1
DNS_TLS_SCENARIO=wrong-ca:passed
DNS_TLS_SCENARIO=fixture-valid:passed
DNS_TLS_SCENARIO=wrong-authname:passed
DNS_TLS_SCENARIO=tls12:passed
DUAL_QEMU status=0 seconds=244
DUAL_QEMU status=0 seconds=234
```

DNS A/Bは両方でcredentialと通常write 0、CA/hostname/TLSの負条件を確認した。
pcapの平文53はA/Bとも0 packetsだった。
Bは正常なIPv6のDoTを69件観測し、cold 5回は1130、1130、980、1360、1040 msで全て成功した。
[IPv6の生値](2026-12-16-t72-dns-off-recheck-dns.csv)を残す。

製品dualのquery時間は次のとおり。全6窓でAD付き正常応答、bogusのSERVFAIL、
窓内のPID維持、通常書込み増分0 sectorsを確認した。
[全18行](2026-12-16-t72-dns-off-recheck-dual.csv)にはquery、write、PIDの各結果を残す。

| 認証 | 両接続、ms | USB off後、ms | USB on後、ms |
|---|---:|---:|---:|
| WPA2 | 990 | 2440 | 220 |
| SAE | 1320 | 1450 | 1020 |

再実行は次の引数で行う。既存の出力先は使わない。

```sh
docker/msd-dev python3 tests/msd-dns/qemu.py --build output-kernel-hardening-product --slot A --fixture --out output/t72-dns-qemu-a-next
docker/msd-dev python3 tests/msd-dns/qemu.py --build output-kernel-hardening-product --slot B --fixture --ipv6-fixture --out output/t72-dns-qemu-b-next
docker/msd-dev python3 tests/msd-network/dual_qemu.py --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim --seed output/wpa-2.12.2-hwsim/disk.img --mode product --auth wpa2 --scenario dns-product --out output/t72-dual-dns-wpa2-next
docker/msd-dev python3 tests/msd-network/dual_qemu.py --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim --seed output/wpa-2.12.2-hwsim/disk.img --mode product --auth sae --scenario dns-product --out output/t72-dual-dns-sae-next
```

## 入力とlog

[入力・結果・hash一覧](2026-12-16-t72-dns-off-recheck-inputs.json)に各runを対応付ける。
QEMU 11.1.3、Buildroot 2026.11、GCC 15.3.0、kernel 6.18.64-v8、
host Linux 7.0.0-48-genericを使った。build treeはwarmで、msd-dnsだけdircleanした。
旧rootfsのSHA-256は`e216d95ec505eafeea0710bfd21648c754cad6e73a36d8fbad47ad73fbed4562`、
新rootfsは`938288acbeaf0cf3e6a266db039e647c661c28b13a74250cb8f16da5e7db0720`である。
変更した作業treeの製品sourceとbinaryのhashを残し、試験後も不変であることを照合した。
CSVの全170行は、生logの指定行と値が一致した。

生logとpcapは`output/t72-off-evidence-02.tar.gz`へ保存する。
SHA-256は`9855d0b80d0976c4df19f65c134fc69d6a95b9487a0787f92d185e60209533dc`。
disk imageは含めず、同じseedと製品buildから再生成する。

## 追加修正: ENOBUFSの扱い

上記のQEMU結果・image・sourceのhashは`c130b1a`時点の記録である。
その後のreviewで、recvmsgのENOBUFSは通知を取りこぼした状態として扱うよう修正した。
fdを閉じずに変化ありを返し、OFF中の再検査を前倒しする。
検査完了後2秒の最小間隔と、稼働中は前倒ししない条件を維持した。
他の異常の扱いは変えていない。

host試験でENOBUFSを与え、fdの維持、変化あり、2秒の最小間隔、
後続通知の受信継続、稼働中の待機維持を確認した。
この追加修正ではQEMUと製品imageの再生成は行わない。

```text
Ran 34 tests in 2.819s
OK
```

### POLLERR経由の追加確認

PR #387のreviewで、wait_untilがPOLLERRを受けるとdrain前にfdを閉じることが分かった。
POLLHUPとPOLLNVALがないPOLLERRはdrainへ渡し、ENOBUFSならfdと通知の監視を維持する。
実際のkernel queueをあふれさせる代わりに、host試験でpollがPOLLERRだけを返し、
続くrecvmsgがENOBUFSを返す状態を再現した。
OFF中のpending、2秒の最小間隔、後続通知の受信、稼働中の待機維持を確認した。
EAGAINならfdを維持し、読取り失敗とPOLLHUP/POLLNVALでは周期検査へ戻ることも確認した。
QEMUは再実行せず、次のhost試験だけで確認した。

```text
docker/msd-dev python3 tests/msd-dns/run.py
Ran 34 tests in 2.786s
OK
```

## 限界

周期は検査完了から数える。probe時間とUnbound再起動・active probeが加わるので、
回線回復後10秒以内のavailable=1を保証する設計ではない。
eventによるoffline時の通信と電力は増え得る。通知storm時の実機電力は未測定である。
既存のTLS・DNSSECの負条件はDNS A/Bで確認し、実機RF・Internet全体・SD/FTLとは区別する。
