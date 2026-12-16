# 有線とWi-Fiの製品併用方式の受入れ

- 状態: 指定した併用機能とpersistを確認。追加試行3件の失敗原因は未確定として残す。
- 決定日は2026-12-15、実行日は2026-12-16 UTC。file名は決定日に合わせる。
- 基準: origin/mainの`d4fd23a89923a640cf7a329d64f85a4fdf1fdae4`と、このbranchの製品変更。
- 関連: [事前検証](2026-12-15-dual-network-qemu.md)、[DNS・NTSの切り分け](2026-12-15-dual-network-services.md)。

## 目的と採否の基準

有線readyを理由にWi-Fiを停止しない製品実装を検証する。
有線100、Wi-Fi 600のmetricで新規通信を選び、gatewayだけの不通は検知しない。
既存TCP接続の維持は要求しない。PS・roaming・Bluetooth・画面の設定は変えない。

実行前に、次の採否の基準を固定する。

1. hostで有線ready中のconnect・retry・保存復元と、双方の状態の英日表示を確認する。
2. 製品のmsd-networkをdircleanし、patchの適用を検査してimageを再生成する。
3. `dual_qemu.py --mode product`で、製品rootfsをA/B両slotへそのまま配置する。
   製品monitor・managerの再compileやbindによる差替えは行わない。
4. WPA2とSAEで同時接続・実TCP・有線down/up各5回、USB authorized切替、
   firewall・monitor故障、disconnect/forget抑止を確認する。
5. 保存した設定を新bootで復元する。有線readyでのbootも対象にする。
   persistの保存・復元・ordinaryと故障の受入れを再実行する。
6. 既知の書込みでcounterを校正し、校正後のidle・通常動作・切断復帰の増分0を要求する。
   明示保存・削除のprogress窓の書込みは区別する。

機能の可否は各1回、link切替は各5回とする。性能比較・統計的同等性は主張しない。
失敗したrunとlogは消さず、再試験に別の出力名を使う。

## 条件と手順

`output-kernel-hardening-product`をwarm buildとして使う。
msd-networkだけdircleanし、その他の依存を再利用する。
固定tool環境は`docker/msd-dev`、対向は既存のhwsim fixtureと試験用account seed。
PS、roaming、Bluetooth、画面、製品DNS・NTS設定は変更しない。
公開IPv6が使えない環境のDNSSEC timeoutとNTSのholdoverは別件として扱う。

```sh
docker/msd-dev make -C output-kernel-hardening-product msd-network-dirclean
docker/msd-dev make -C output-kernel-hardening-product msd-network-patch
docker/msd-dev make -C output-kernel-hardening-product
docker/msd-dev python3 tests/msd-network/run.py
docker/msd-dev python3 tests/msd-network/dual_test.py
```

### 製品と試験用変更の境界

`monitor.c`は有線readyでもWi-Fiを起動し、link変化で停止・flush・再起動しない。
`WIRED_STOP`と停止log、policy世代の通知を削除した。
`wifi.c`は待機のfailure・表示と有線による拒否・復元保留を削除し、
statusだけが表示用IPCで有線状態を読む。操作・firewall要求のgeneration照合は維持する。
有線状態が変わってもcontrol socketやRAM profileを消さない。
disconnect/forgetのnetwork削除と同一起動中の復元抑止は、有線ready中も実行する。

full/timingのproduct modeは、製品squashfsをslot 5と6へそのまま配置する。
既存fixtureのhostapd・udhcpd・hwsim moduleと対向TCP serverは試験専用である。
restore/persistはAPの早期起動やcounter採取のinit hookを加えた試験imageを使うが、
monitor・managerのbinaryは差し替えない。guest内で製品targetとのSHA-256一致も検査する。
QEMU用DTBではBluetoothを無効にする既存fixtureを使う。製品のBluetooth設定は変えない。

### 固定した入力

- Buildroot 2026.11、kernel 6.18.64-v8 PREEMPT_RT、GCC 15.3.0
  （Bootlin 2026.08-1）。hostはx86_64 Linux 7.0.0-48-generic。
- QEMU 11.1.3、raspi3ap、512 MiB、icount off。
- OCI image: `sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
- wpa_supplicant 2.12.2。更新commitは`27d6919a22d41d9be96d251caa0da569c764ad7e`。
  再利用するfixtureのAPはhostapd 2.12で、製品STAとは分ける。
- buildはwarmで、msd-networkだけdirclean。ccacheによる所要時間比較はしない。
  変更前msd-networkのsource/buildは`output/dual-product-prebuild-msd-network.tar.gz`へ保存した。
  SHA-256は`cc30c4ad4de308ec7c0162d542557aeb1fe19571cb96fc71b7500ddf3e7a118d`。
- local patch検査は`output/dual-product-patch-preflight-01.log`の
  `LOCAL_PATCH_PREFLIGHT=PASS`。製品buildは`output/dual-product-build-01.log`。

| 入力・生成物 | SHA-256 |
| --- | --- |
| QEMU binary | `d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36` |
| 製品Image | `be2d8fd7114324de416afa30391b75321fff5dcc0ed2722e6d67875c23797e19` |
| 製品rootfs.squashfs | `1c299b42cb513173f760d46846abbb97c0283be195f07e6f8185af6d71c988ab` |
| 製品msd-wifi | `41d664c7abd619018d73328b44e3222a52ab23a51122f3492bccd0d50f599597` |
| 製品monitor | `3d4cf9b17dfd189baa16c7dccf31ac51724f5cc982bf49e35e3c810dc1537a18` |
| patch検査log | `87b56315ea5d51f3371740e93ddf941b1e58c218f6a4b29c5940e7f0f82e1616` |
| build log | `a91ab00611f9c808583e287525095f9afed286d8763a94ab66c1bdd95eeafaeb` |
| 88件host log | `0941ab25753b6e7cbe9c482cb0a03112b739ca427167ff14559f1b831b677fb4` |
| 24件fixture log | `20ddb70b5f6e3eef886c3895a30080fa9fcd7f46c0dac98016ff7020799e6149` |

### 再実行

出力先は毎回新しい名前にする。下の`AUTH`は`wpa2`又は`sae`に置き換える。

```sh
docker/msd-dev python3 tests/msd-network/dual_qemu.py \
  --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim \
  --seed output/wpa-2.12.2-hwsim/disk.img --mode product --auth AUTH \
  --out output/dual-product-AUTH-NEW
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot \
  python3 tests/msd-network/dual_restore_qemu.py \
  --build output-kernel-hardening-product --fixture output/wpa-2.12.2-hwsim \
  --seed output/dual-product-AUTH-NEW/disk.img --mode product --auth AUTH \
  --out output/dual-product-restore-AUTH-NEW
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot \
  python3 tests/msd-network/persist_qemu.py --build output-kernel-hardening-product \
  --prepared output/wpa-2.12.2-hwsim --seed output/wpa-2.12.2-hwsim/disk.img \
  --out output/dual-product-persist-NEW
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot \
  python3 tests/msd-network/persist_accept_qemu.py --build output-kernel-hardening-product \
  --prepared output/wpa-2.12.2-hwsim --seed output/wpa-2.12.2-hwsim/disk.img \
  --out output/dual-product-runtime-NEW --suite runtime
```

restoreのseedには成功したfull runを使う。300秒の対照には`--scenario deadline`を加える。
追加のUSB所要時間の試行には、full runnerへ`--scenario timing`を加える。
集計は`python3 tests/msd-network/dual_report.py --out NEW.csv RUN_DIRECTORY ...`で再生成する。
既存CSVを上書きせず、失敗runを含めて終了状態・counter・network・RA・実TCPを保存する。

## 結果

### host・patch・製品build

```text
LOCAL_PATCH_PREFLIGHT=PASS

Ran 88 tests in 49.262s
OK

Ran 24 tests in 0.021s
OK
```

88件は有線ready中のconnect/retry/restore、disconnect/forget抑止、世代、
firewall拒否、3試行、300秒に相当する短縮時計を含む。
24件は製品sourceのgate維持、両slotへのrootfs配置、空・欠損・過大imageの拒否、
失敗・不完全runとpersist counterを集計で成功に変えないことを含む。

### 同時接続と制御

```text
DUAL_QEMU status=0 seconds=974
DUAL_QEMU status=0 seconds=1151
DUAL_RESTORE_QEMU auth=wpa2 status=0 seconds=158
DUAL_RESTORE_QEMU auth=sae status=0 seconds=172
DUAL_RESTORE_QEMU auth=sae status=0 seconds=417
```

順に`dual-product-wpa2-02`、`dual-product-sae-01`、`dual-product-restore-wpa2-01`、
`dual-product-restore-sae-01`、
`dual-product-deadline-sae-01`。最後のrunは通常復元ではなく、control socket不在の期限試験である。
管理commandの終了0を、DNS・NTSや未実施の項目の合格へ広げない。

WPA2/SAEとも有線IPv4は`10.0.2.15/24`、Wi-Fi IPv4は`10.77.0.2/24`。
IPv6は有線`2001:db8:88::/64`、Wi-Fi`2001:db8:77::/64`で、
default metricは有線100・Wi-Fi 600だった。address・route・RAはCSVへ残す。
新規TCPの`getsockname()`と`getifaddrs()`で送信元とinterfaceを採取し、
対向の受信・返信も確認した。IPv6も選んだ経路側のprefixからtemporary sourceを使った。
固定source socketやInternet全般のsource policy routing不要までは主張しない。

切替時間はguestの単調時計によるms。正常終了したfullだけを使い、各5回の最小／中央値／最大を示す。

| 方式 | 有線down→Wi-Fi | 有線up→有線 |
| --- | ---: | ---: |
| WPA2 | 470／830／1010 | 7080／9760／10740 |
| SAE | 830／970／1120 | 7720／10200／10620 |

追加のaddress削除・復帰は各1回で、WPA2が590／7460 ms、SAEが1420／9910 msだった。
USB authorizedのoff/onは各3往復し、最初は実TCPをWi-Fiへ切り替え、
有線復帰後も双方がReadyであることを確認した。
残る2往復ではdisconnectとforgetの同一起動中の抑止を確認した。
USBの独立した所要時間は、下の追加timing試行が起動時に失敗したため欠測である。

両認証でfirewall flushとmonitor killの後はdaemonが全停止し、新規IPv4/IPv6 TCPを拒否した。
誤passwordはWPA2 34秒、SAE 19秒で3試行後に拒否した。
保存後の同一bootでの再起動では再読込みせず、新bootの復元と区別した。
WPA2/SAEは有線readyで起動して保存設定を復元し、Wi-Fi Readyを確認した。
SAEでは有線の実TCPも確認した。
その後のdisconnectでも再接続しなかった。
control socketを隠したSAEの復元は302010 msで失敗を観測した。
これは300秒の期限に設定読込みと観測間隔を含む値で、socketを戻しても自動再開しなかった。

gatewayだけを遮断すると有線routeが残り、35秒後も新規IPv4/IPv6 TCPが失敗した。
利用者の決定どおり検知・除外は加えない。
DNSは両側接続時とWi-Fi単独でtimeoutし、有線復帰後に成功した。
今回のfull fixtureにはlocal NTS serverを加えておらず、時刻の連続同期も合格にしない。
これらはR47/R48の別件であり、製品networkの併用機能と区別する。
PS readbackは両認証とも`DUAL_PS state=0`。実機brcmfmacの省電力の証拠ではない。

### persistの再受入れ

`dual-product-persist-01`の4 bootは全て終了0だった。

```text
PERSIST_QEMU mode=wpa2 phase=save status=0 seconds=212
PERSIST_QEMU mode=wpa2 phase=restore status=0 seconds=222
PERSIST_QEMU mode=sae phase=save status=0 seconds=208
PERSIST_QEMU mode=sae phase=restore status=0 seconds=263
```

`dual-product-runtime-01`の5 bootも全て終了0だった。

```text
PERSIST_ACCEPT_QEMU name=seed status=0 seconds=211
PERSIST_ACCEPT_QEMU name=wired status=0 seconds=218
PERSIST_ACCEPT_QEMU name=firewall status=0 seconds=204
PERSIST_ACCEPT_QEMU name=monitor status=0 seconds=205
PERSIST_ACCEPT_QEMU name=ordinary status=0 seconds=273
```

wiredでは、有線readyとWi-Fi Ready、Wi-Fi childの存在を同時に確認した。
disconnect後のUSB往復でも再接続しなかった。firewallの拒否とmonitor強制終了は全停止した。
ordinaryはstatus、retry、disconnect、connect、保存拒否、削除拒否、
再connect、forgetの各操作とidleでwrite増分0だった。

### 書き込み

単位はguest親block counterの512-byte sectors。SD/FTL内の物理書込み量ではない。

| 明示操作 | 窓の前後 | progress窓の増分 | 終了後40秒 |
| --- | --- | ---: | ---: |
| WPA2保存 | 1480→2360 | 880 | 0 |
| SAE保存 | 872→1480 | 608 | 0 |
| WPA2削除 | 872→1344 | 472 | 0 |
| SAE削除 | 872→1344 | 472 | 0 |

保存・削除の確認拒否、保存済み設定を読み自動接続するboot、復元後のidleは増分0だった。
runtimeの有線切替・firewall/monitor故障・通常操作も増分0だった。
正常終了したfullは、両認証それぞれ35 snapshotの増分が全て0だった。
full内の明示保存は両認証とも880 sectorsで、その後の40秒と通常snapshotは0だった。
既知の試験用書込みでcounterが増えることを確認し、その校正の前後を通常動作に混ぜない。

古いaccount seedへ新rootfsを配置した初回bootには、既存S99の
`Recovering version floor`というprogressが含まれた。
full初回のcounterは336、追加timing初回は672だった。
このboot全体を通常bootのwrite 0の証拠には使わない。
既存のpersistはこの準備の次のbootを測り、`PERSIST_BOOT_LOAD_AUTO_WRITES=0`を確認した。
下限回復の契約や製品のwrite policyは変更しない。

## 失敗した試行と未確認

- `dual-product-host-01`は、停止経路削除後の未使用static関数と、
  削除したmanager fieldを参照するunit testでcompileに失敗した。不要includeとtestを修正した。
- `dual-product-host-02`は、有線状態を取得できないstatusの終了値を非0と期待して1件失敗した。
  既存のstatus終了値は変えず、取得不能の英日表示を検査する試験へ直した。
- `dual-product-wpa2-01`は907秒で終了1。wrong passwordの3試行による拒否までは成功したが、
  次の正しい資格情報で`Control unavailable`と`control timeout: Connection timed out`になった。
  失敗時のdaemon状態を全て採取できず、原因は確定していない。
  製品・fixtureを変更せず別runの`wpa2-02`で全手順を完了したが、初回失敗の原因確定ではない。
- `dual-product-timing-wpa2-01`と`dual-product-timing-sae-01`は各234秒で終了1。
  `dual-setup`内のS45 startが非0になり、USB所要時間の測定前に停止した。
  この追加試行を合格又は所要時間の標本に数えない。同時実行負荷との因果関係も未確認である。
- DNSSEC約46秒timeoutとNTS約130秒時点のpeer喪失は、既存の追加切り分けの残件である。
  pending-workのR47とR48へ別々に登録し、今回の製品DNS・NTS設定では修正しない。

QEMU/hwsimは実機RF、brcmfmac、roaming、Bluetooth、画面、消費電力、
SD/FTL、物理電源断の証拠ではない。LCD上の英日表示も未確認である。

## 生値と照合用manifest

合計17 boot、7157行。CSVのrun行は終了状態を保存し、
観測行はrun・phase・interface・source・family・metric・値・単位・状態を持つ。
DNSの失敗や故障注入時の通信拒否も、そのまま保存する。
JSONは条件、source・image・log・pcapのSHA-256と根拠のpathを持つ。
大きなdisk image、秘密を含み得るRAM profile、account seed、鍵はcommitしない。
全logの保管先は`output/dual-product-*`で、失敗runも上書きしていない。

| 区分 | CSV | manifest |
| --- | --- | --- |
| 製品full 2 boot・4620行 | [生値](2026-12-15-dual-network-product.csv) | [JSON](2026-12-15-dual-network-product.json) |
| 新boot復元と期限 3 boot・399行 | [生値](2026-12-15-dual-network-product-restore.csv) | [JSON](2026-12-15-dual-network-product-restore.json) |
| persist/runtime 9 boot・304行 | [生値](2026-12-15-dual-network-product-persist.csv) | [JSON](2026-12-15-dual-network-product-persist.json) |
| 失敗 3 boot・1834行 | [生値](2026-12-15-dual-network-product-failures.csv) | [JSON](2026-12-15-dual-network-product-failures.json) |

受入れの結論は、通常の新規通信をmetricで切り替える範囲では製品実装を確認できたことである。
gateway不通への対処、DNS/NTSの改善、実機の省電力・roamingはこの結論に含めない。
