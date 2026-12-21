# Task 53 / R08のネットワーク常駐プロセスの権限確認

## 目的と判定条件

[監視子の変更](2026-12-21-r08-network-privileges.md)に続き、firewall監視親と検査子、
Wi-Fi管理、wpa_supplicant、dhcpcdを調べる。基準で動作する有線通信、
firewall異常時の停止、管理コンソールと資格情報回復を維持する。
機能を確かめるため、A/Bで初回起動と通常再起動を各1回行う。
アイドル書き込み0と正の対照を確認し、カーネル強化ゲートの失敗を増やさない。

## 基準と判断

測定時の積み重ね元は `9aceb1f3a9ee36852eedf87573270bdb18c23628`。
取り込み後のmain `c09edb5501345f428bfa6984e85be86a3e09b3b9` と
この積み重ね元のツリーは一致する。
表の資格情報は[R08の実行時基準](2026-12-21-r08-privilege-baseline.md)による。
権限値は実効集合とbounding setの順。検査子の実行時採取とは区別する。

| 対象 | 現行の権限と担当 | 判断 |
|---|---|---|
| firewall監視親 | UID 0、`0x1ffffffffff / 0x1ffffffffff`。RAM上のロック、UNIX制御ソケット、netfilterとrouteのnetlink、生存確認用ソケットを保持 | 再検査と上流の起動・停止を兼ねる。上流の起動前に親のbounding setを削ると子も削られたcapabilityを使えない。起動経路を分けず、親のcapabilityとLandlockを変更しない |
| firewall検査子 | rootで`msd-firewall check`を実行し、RAM上の`ready`と`blocked`、カーネルの規則を確認 | `exec`前に標準FD以外を閉じる。閉鎖に失敗した場合も検査を許可しない。不正な規則を検出した際は既存の停止経路を通る。capabilityとLandlockの変更は未検証のため見送る |
| `msd-wifi` | UID 0、`0x1ffffffffff / 0x1ffffffffff`。RAM上の管理・supplicant・firewallソケットとアドレス監視 | 自動復元時は`/data/etc/msd-network/profile`を読み取る。明示保存・削除時にはサーバーから分岐した子が一時ファイル、rename、削除、同期を担当する。親にRAM専用のLandlock規則を掛けると保存子にも継承されるため、今は変更しない |
| wpa_supplicant | UID/GID 202、`0x3000 / 0x3000`、NNP 1、seccomp mode 2。nl80211、認証用L2、RAM上の設定と制御ソケット | `NET_ADMIN`と`NET_RAW`を維持する。実機無線を含むパスの許可一覧は未確定。追加のLandlockは入れない |
| dhcpcd | 非特権側はUID/GID 203、`0 / 0x434c0`。root代理は`0x434c0 / 0x434c0`。RAM上の状態とログ、親子IPC、route、DHCP、RAを担当 | 上流`ps_dropprivs`のchroot、補助グループ・GID・UID切替と上流seccompを維持する。起動時の`SYS_CHROOT`、`SETGID`、`SETUID`を削らない。代理ごとの起動後の上限削減は未検証 |

永続領域の書き込み箇所と実行条件は変更しない。製品に試験用の入口を追加しない。

mainの比較には `244bcc1532c7d82c7dbc6d0dc59a898ad09d3e55` の既存ビルドを使った。
SDイメージのSHA-256は `b54414a31515e76250a8265e8f68236bad65da8e393c66e15819b4b193bf8026`。
A/B初回起動と再起動は全4回でDHCPv4、IPv6 RA/SLAAC、
30秒間のrootfs/data区画の書き込み差分0を確認した。
初回に採取した監視親とWi-Fi管理には追加グループ
`0 10`があった。R08の実行時基準と異なり、この採取は管理コマンドから
ネットワークサービスを停止・再起動した後の値である。監視親は標準FDのほか
ソケット5本とRAMのロック1本、待機中のWi-Fi管理は標準FDのほか管理用
ソケットとロック各1本を保持した。wpa_supplicantの標準出力と標準エラーは
RAMログ、FD 3はWi-Fiのロックだった。

dhcpcdではroot代理、UID/GID 203のmanager・network代理・control代理・ARP用
BPFプロセスを採取した。非特権4本は上流のseccompも加わりフィルターが2本、
root代理はランチャーが適用した1本だった。非特権側を含む全5本で
`/proc/PID/root`は`/`、製品のdhcpcdアカウントのホームも`/`だった。
上流ソースはホームをchroot先に使うが、この構成で別ディレクトリーへの
隔離は確認できない。chrootシステムコールの成否は直接採取していない。

候補Aの初回起動でも、サービス再起動後に同じ8プロセスを採取した。
監視親とWi-Fi管理はUID/GID 0、追加グループ `0 10`、NNP 0、seccompなし。
wpa_supplicantは追加グループなし、capabilityの5集合が `0x3000`。
dhcpcdの非特権側はグループ203、root代理は追加グループなしで、
両方とも継承・ambient集合は0だった。短命な検査子のFD閉鎖は、実機相当の
プロセス採取ではなくホスト試験で確認した。

dhcpcdは標準出力・標準エラーをRAM上のログに向けていた。managerとroot代理は
複数のソケットを、network代理はeventpollとソケットを保持した。
候補で採取したWi-Fi管理は `msd-wifi restore` で、RAM上の管理ロックとソケットを
保持していた。明示保存・削除を行う短命な子の権限とFDは今回採取していない。

ホスト試験では、UID 0で同じ監視子用隔離処理を使った対照で一覧・読取り・
切り詰め・rename・linkが `EACCES`（13）、継承FDの試験が `EBADF`（9）。
同じUIDで制限しない対照はすべて終了値0だった。

候補もA/Bの初回起動・再起動の全4回でDHCPv4、IPv6 RA/SLAAC、
30秒間のrootfs/data区画の書き込み差分0を確認した。mainは既存イメージ、
候補は新規ビルドのため、所要時間を性能差として扱わない。

候補A/BではLandlock無効時に監視子と上流デーモンが起動せず、
管理コンソールからfirewallの規則検査を実行できた。
同じカーネル引数の別試行ではA/Bとも資格情報を回復できた。再起動後に
旧パスワードを拒否し、新パスワードでのログインとsudoを確認した。
不正なfirewall規則の対照でもA/Bとも上流デーモンが起動しなかった。
A/Bの60秒間のアイドル書き込みは各0セクター、正の対照は各904セクターだった。
ゲストのブロックデバイスの計数であり、物理SD内部の書き込みは未測定。

## 再現方法

Buildrootは `fdd5941e9753447802dc5fdcd67da3fc31f86659`、開発用イメージは
`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
ホストカーネルは `7.0.0-48-generic`。候補はダウンロードとccacheを共有し、
空の出力から `msd_cardputerzero_defconfig` で構築する。
比較のQEMUは11.1.3で、SHA-256は
`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。

候補 `9bf02cd9fd70524eee0e9c975a36de45dfc558b2` の構築は終了値0。
カーネル、パッケージ、rootfs、SDイメージ、試験用署名済みbundleを生成した。
SquashFSから取り出したfirewall監視親はBuildrootのtargetと一致した。
試験に使う製品バイナリーは差し替えていない。

| 候補の生成物 | SHA-256 |
|---|---|
| SDイメージ | `fedaef45608000946281716194bbc31c0af571eb8e7f399c2c674e5649d9b9e9` |
| SquashFS | `5e0f24fa940631948795c7fd89729bf527e91f6b954a4392aa38289bd2874f40` |
| `kernel8.img` | `bf7a86e3e9905c30f5f7e381df0f3de714b016a4663726271bcf5b9973ec5856` |
| bundle | `b7c6dfc0ad367e4181b023fbf519e6e9a0c6a4ce999a4c65c0844e6166a0c1a3` |
| firewall監視親 | `66da5d27f71a97d807b4f71ae16b886df5e184722361648b337bffc0ddfa5173` |

カーネル強化検査はA/Bとも成功186、固定基準の失敗85、追加失敗0だった。

```sh
tests/msd-network/run.sh
python3 tests/msd-network/hwsim_test.py
export PATH="$build/host/bin:$PATH"
for slot in A B; do
    python3 tests/msd-network/qemu.py --build "$build" --out "$out/$slot" --slot "$slot"
    python3 tests/msd-network/qemu.py --build "$build" --out "$out/no-landlock-$slot" --slot "$slot" --no-landlock --fresh-only
    python3 tests/msd-network/qemu.py --build "$build" --out "$out/broken-$slot" --slot "$slot" --broken --fresh-only
    part=/dev/mmcblk0p5
    test "$slot" = A || part=/dev/mmcblk0p6
    OUTPUT_DIR="$build" ROOT_DEVICE="$part" QEMU_LOG_DIR="$out/recovery-$slot" \
        QEMU_BOOT_TIMEOUT=2100 QEMU_EXTRA_APPEND='lsm=capability,yama,bpf' \
        python3 board/cardputerzero/qemu/boot-test.py --recovery-reset
done
python3 tests/msd-network/hwsim_qemu.py --build "$build" --out "$out/hwsim"
```

アイドル対照は各スロットで管理コンソールから `sync` を実行し、5秒待つ。
`/sys/class/block/mmcblk0/stat` の第7列を60秒間隔で読む。正の対照では
`dd if=/dev/zero of=/data/.r08-idle-control bs=4096 count=16 oflag=direct conv=fsync`
を実行し、ファイルを削除して `sync` 後に再び同じ列を読む。

同一UIDの拒否対照は監視子用の隔離ヘルパーで行った。常駐プロセスに
直接禁止操作をさせる試験とブロックデバイス操作の対照は未実施。

## 試験器の修正と制約

不正なfirewall規則を入れる対照は、最初はコンテナーのPATHに
`fakeroot`がなく、A/Bともイメージの加工前に終了値1だった。
再試行ではBuildrootのホストツールをPATHに加え、試験用イメージを
tmpfsに置いた。製品イメージの写しに不正な規則を入れるのはこの対照だけである。
一連の試験は空き54,142,377,984バイトで停止した。残りの試験用に
50 GiBを超えて別途512 MiBの余裕を要求したためで、Bのアイドル対照は
試験用イメージをtmpfsに置く別の試行に分けた。

移設したBuildroot出力の `staging` は元の絶対パスを指していた。
旧試行は `Package 'libnl-3.0' not found` と `netlink/genl/genl.h` の不足で
試験用hostapdの構築に失敗した。クロスコンパイラーの `-print-sysroot` は
移設先のsysrootを返すため、そのパスを使う。構築後にリポジトリ外の成果物を
`Path.relative_to` で記録できなかったため、リポジトリからの相対パスで記録する。
修正後はhostapd、補助バイナリー、試験媒体を生成し、QEMUを起動した。
積み重ね元の製品イメージでは、1080秒で試験が終了値0となった。
WPA2・SAEの接続、誤ったパスワード・AP不在・PMFなし・アドレスなしの各対照、
firewall規則の消去と監視親の停止、アイドル時と通常操作の書き込み0を確認した。
試験中の削除はRAM上の接続設定が対象で、永続profileの明示保存・削除とは区別する。
試験用hostapdのSHA-256は `54369a0aa8ce583469d8cb3451d37a77f3f489ebea18f1524e359761661d3ada`。
候補の1回目はコンテナーから作業ツリーのGit管理領域が見えず、
試験器の `git rev-parse HEAD` が終了値128で失敗した。
Git管理領域を読み取り専用で渡した2回目は、候補の製品イメージで937秒、
終了値0だった。積み重ね元と同じ6条件とfirewall停止の対照を通過した。
アイドル時と通常操作の書き込みは0で、正の書き込み対照も通過した。

既存の有線試験ではRAにM/Oフラグがなく、候補とmainのA/B初回・再起動を
合わせた8件のpcapにUDP 546/547は0件だった。仮想無線側のRAも
M/Oフラグを設定せず、アドレスを配るDHCPv6サーバーがない。
この条件ではDHCPv6アドレス割当を判定できない。IPv6 RA/SLAACや
dhcpcdのIPv6ソケットの観察をDHCPv6成功とは扱わない。実機Wi-Fiも未確認。

[結果CSV](2026-12-22-r08-network-daemons.csv)に試行と未確認の項目を記す。
