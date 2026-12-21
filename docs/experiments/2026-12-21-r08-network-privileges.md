# Task 53 / R08のネットワーク監視子の権限削減

## 目的と判定条件

firewall監視親と上流デーモンの間で、停止と後始末を担当する二つの
`msd-network-launch` を先に分ける。firewallの規則検査、管理コンソール、
資格情報の回復は維持する。比較はQEMUのA/B各初回起動・通常再起動を
基準・候補それぞれ1回ずつ行う。経路の確認であり、性能の比較ではない。
基準で成立するネットワーク機能、同一UIDの禁止操作と正の対照、
Landlock無効時の起動拒否と回復、A/Bのアイドル書き込み0と正の対照、
カーネル強化ゲートの追加失敗0を受入条件とする。

## 基準と変更範囲

作業の基準はmainの `244bcc1532c7d82c7dbc6d0dc59a898ad09d3e55`。
[R08の実行時基準](2026-12-21-r08-privilege-baseline.md)のA初回起動では、
二つの監視子はUID 0、実効集合とbounding setが `0x1ffffffffff`、
NNPが0だった。標準FDは `/dev/null`、FD 3は親との生存確認用ソケット、
FD 4はRAM上のロックだった。wpa_supplicantはUID 202、実効集合
`0x3000`、dhcpcdのroot代理は `0x434c0`。どちらもNNPが1、seccomp mode 2だった。

| プロセス | 候補の境界 |
|---|---|
| Wi-Fi監視子 | `KILL` のみ。同じプロセスグループのUID 202のデーモンを停止する。標準FDと生存確認用ソケットを維持し、PIDファイルの操作をRAMに限る |
| DHCP監視子 | `KILL` と `NET_ADMIN`。停止後も従来どおり `/sbin/ip` でリンク、IPv4/IPv6のアドレスと経路を消去する。その実行ファイルとローダー、ライブラリの読み取りを許可する |
| firewall監視親と検査子 | 変更しない。監視親は上流の管理に加え、規則の再検査と遮断時のネットワーク消去を担う |
| `msd-wifi` | 変更しない。既存のRAM通信に加え、明示保存・削除時は永続profileを操作するため、監視子の規則は適用しない |
| wpa_supplicant・dhcpcd | 変更しない。既存のUID切替とdhcpcdのchroot・上流privsepを維持する。監視子とは必要な実行ファイル、設定、ログが異なる |

監視子はLandlock ABI 5以上を必須とする。ロックを取った後、上流を起動する
子は許可信号を待つ。監視子の隔離に失敗すると許可を送らず、上流を起動しない。
子には生存確認用ソケットと監視子のロックを渡さない。
永続領域への書き込みは追加しない。Wi-Fi実機の無線動作は未確認。

## 試験手順

Buildrootは `fdd5941e9753447802dc5fdcd67da3fc31f86659`、開発用イメージは
`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。
QEMUは11.1.3。候補はダウンロード・コンパイラーキャッシュを共有し、
空の出力から `msd_cardputerzero_defconfig` で製品を構築する。
基準には時刻サービス実験の全体ビルドを使う。基準の製品ソースには
mainとの差分がなく、SDイメージのSHA-256は
`b54414a31515e76250a8265e8f68236bad65da8e393c66e15819b4b193bf8026`。

```sh
tests/msd-network/run.sh
for slot in A B; do
    python3 tests/msd-network/qemu.py --build "$build" --out "$out/$slot" --slot "$slot"
done
```

## 結果と未確認

[結果CSV](2026-12-21-r08-network-privileges.csv)に試行の終了値と測定値を記す。
基準・候補ともA/Bの初回起動・通常再起動は全4回が終了値0。
DHCPv4、IPv6 RA/SLAAC、上流デーモンの資格情報、rootfs/data区画の
30秒間の書き込みカウンター差分0を確認した。DHCPv6のアドレス割当は未確認。
候補の監視子はUID/GID 0、追加グループなし、NNP 1だった。
permitted・effective・bounding setはWi-Fiが `0x20`、DHCPが `0x1020`。
inheritableとambientはともに0。FDは標準FD、生存確認用ソケット3、RAMのロック4だった。
監視子に新しいseccomp規則は導入していない。

候補の全体ビルドは終了値0。SquashFSから取り出したランチャーと
Buildrootのtarget内のランチャーはバイト単位で一致した。QEMUで
ランチャーを差し替えていない。カーネル強化ゲートはA/Bとも
`OK: 186`、`FAIL: 85`（既知の失敗のみ）で終了値0だった。

| 生成物 | SHA-256 |
|---|---|
| SDイメージ | `6bbbd7b3f78867416a33c45426129a93f7600381e2f7b9a138c0b0c3b3f552f9` |
| SquashFS | `6894005fd9e2e17b3adfd22740b063dccec2f4c09110796453f927561b5cfdfe` |
| kernel8.img | `915c22abbda3f0fa1f9c211c7b3ddd9b04dc584b9214d0abdb356603d01c980a` |
| 試験用署名付きbundle | `f70821924a9e65c84c2c763489bf31686b98b61dea7accec26a958abb88cfc76` |
| ランチャー | `a65d8263693a436fc3f18648f06c0f81d7b577657c8a52f232c233878a0d260b` |

Landlockを外した起動では、A/Bとも管理コンソールからfirewallの規則検査が
成功し、監視子、wpa_supplicant、dhcpcd、Wi-Fi制御ソケットがないことを確認した。
回復試験のカーネルログでは、初期化したLSMはcapabilityとyamaだった。
A/Bとも回復PINによる解錠とパスワード再設定が成功し、再起動後に旧パスワードの
拒否、新パスワードでのログイン、sudoを確認した。

別のSDイメージの写しで、同期後の60秒間にゲストの
`/sys/class/block/mmcblk0/stat` の第7列はA/Bとも増加しなかった。
`/data` にテストファイルを作成・削除して同期する正の対照では、
A/Bとも904セクター（462,848バイト）増えた。物理SD内部の書き込みは未測定。

ホストの隔離対照はWi-Fi監視子と同じファイル規則を使う。UID 0の隔離側では
一覧、読み取り、切り詰め、rename、linkが `EACCES`、継承FD 20は `EBADF`。
同じUIDの制限なし側では全操作が成功した。
QEMU上の製品プロセスで拒否操作を試した結果ではない。

## 失敗した試行と未確認

最初の3回のビルド試行は、出力ディレクトリー未作成、コンテナーのUIDの割当、
Gitの作業ツリーと参照先のマウントの不一致で、それぞれ製品の構築前に停止した。
hwsimは出力ディレクトリーの権限、Gitの参照先、試験用hostapdの構築の順に停止した。
最後の試行は `Package 'libnl-3.0' not found` で停止し、無線動作に到達していない。
コンテナー内でBuildrootのstagingへの絶対リンクが解決できなかった。
仮想無線・実機無線、ブロックデバイスを開く同一UID対照、壊れたfirewallを使う
QEMU対照は未確認。
