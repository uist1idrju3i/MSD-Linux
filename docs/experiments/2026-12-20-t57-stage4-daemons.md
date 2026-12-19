# task 57: DNS・時刻サービスの実行時権限

- 状態: 採用保留。製品設定は変更しない
- 関連: [基準イメージの初回DNS応答](2026-12-19-t57-stage4-dns-baseline.md)

## 条件

試験器のコミットは `84ae7d744e9905779e0aaf23b115e5fe992e78e7`。
試験したスタック探査候補の製品イメージの `BUILD_ID` は
`696c8a846535e1872455b7e2398cf0c255a0edb3-dirty` であり、最新mainのビルドではない。
開発OCIは `sha256:df5a1a652cc43d68ac91d7632c59e83baf1155d3c694c89b46a9b6d365670ea2`。
QEMUは11.1.3、機種はraspi3ap。各試験に別々のディスクの複製を使った。
task 53/R08のサンドボックスは参考資料にとどめ、実装していない。

~~~sh
tests/msd-dns/run.sh
python3 tests/msd-time/run.py
for slot in A B; do
    python3 tests/msd-dns/qemu.py --build output/stage4-stack-clash \
        --out "output/daemon-dns-$slot" --slot "$slot" --checkpoint-reboot
    python3 tests/msd-time/qemu.py --build output/stage4-stack-clash \
        --out "output/daemon-time-$slot" --slot "$slot"
done
~~~

## 実効権限と動作

DNSのホスト試験は34件と10件、時刻は17件が成功した。QEMUの各終了値と時間は
[CSV](2026-12-20-t57-stage4-daemons.csv) に示す。DNSは両スロットとも失敗し、
checkpoint再起動には進まなかった。NTSはAの初回と再起動が成功し、Bの初回は
`failure_phase=measurement` で2,000秒の制限に達した。試験全体のSD書き込み条件は未判定。

次の値はDNS Aの失敗後に採取した。UnboundはBでも同じ権限だった。

| プロセス | UID/GID | 補助グループ | CapPrm / CapEff | CapBnd | CapAmb | NoNewPrivs | Seccomp |
|---|---|---|---|---|---|---:|---:|
| Unbound | 205/205 | なし | `0000000000000400` | `0000000000000400` | `0000000000000400` | 1 | 0 |
| DNS起動・監視 | 0/0 | なし | `000001ffffffffff` | `000001ffffffffff` | `0000000000000000` | 0 | 0 |
| ntpd | 204/204 | 204 | `0000000002000400` | `00000000020004c0` | `0000000000000000` | 1 | 2 |

`package/msd-dns/launch.c` では、監視側は設定の公開・検査とデーモンの再起動を担い、
Unboundの子プロセスだけがUID/GIDを変更し、`CAP_NET_BIND_SERVICE` に絞る。
ntpdの実効権限は `CAP_SYS_TIME` と `CAP_NET_BIND_SERVICE`。
DNSの監視プロセスをさらに制限できるかは未検証であり、設定変更は見送る。

DNS A/BとNTS Aの起動ログに `Running sysctl: OK` があった。
試験したSquashFSには、`S02sysctl` が探索する `sysctl.conf` と `sysctl.d` がなかった。
このスクリプトは設定ファイルがなくても成功を返す。起動時の成功表示だけでは、
書き込みや実行時の値を確認したことにならない。値の読み戻しと変更候補の評価は未実施。

## DNS失敗の切り分け

今回の失敗は `--fixture` を付けていない。試験時の実行経路ではローカルDoTの
設定を使わず、製品の転送先へ接続する。このため、前回のfixture内のDoH待ちでは
今回の失敗を説明できない。

両スロットでファイル転送とハッシュ照合、`unbound-checkconf`、`id msd-dns` の出力を
確認した。その直後に `DNS_FAILURE phase=acceptance status=1` が出た。
旧試験器では、次に `/proc/[0-9]*/status` からUnboundを探し、見つけた場合は
権限の判定より前に `Name:` を含む状態を出力する。A/Bとも失敗の表示より前には
この出力がなく、問い合わせの応答行やタイムアウト行もなかった。
失敗後に採取したUnboundの状態を旧試験器の権限判定に通すと、両方とも成功した。

プロファイル切り替え時には監視側がUnboundを停止してから起動し直す。
A/Bの事後ログには停止と再起動の両方がある。ただし、状態を探した瞬間と
停止区間が重なったことは確認できていない。パケットにはDoTの接続終了もあったが、
対象の問い合わせまで実行された証拠ではない。旧ログからは状態取得の失敗箇所も断定できず、
DNSSECの拒否や前回のSERVFAILの再現とは判定しない。

試験器は、読み取り専用設定、プロセス確認、IPv4・IPv6・不正署名の各問い合わせを
別々の段階名で記録するようにした。問い合わせプログラムが失敗した場合は、
`tee` の終了値ではなく、問い合わせ自体の終了値と出力を残す。
変更後のホスト試験では成功、SERVFAIL、問い合わせの非ゼロ終了を確認した。
再試験では段階名を見て、プロセス確認で止まる場合はその時点のPIDと起動・停止時刻を、
問い合わせまで進む場合は応答とDoT・DNSSECのログを照合する。変更後のQEMU結果は未取得。

## 証拠

4件の入力は全試験後もSHA-256が一致した。

| 入力またはログ | SHA-256 |
|---|---|
| `sdcard.img` | `857f1c6569dddb2322aa58fe933c56901b3f65eb3a3ba3c8c6801d6cbfcd8022` |
| `rootfs.squashfs` | `f372473aede9d005da2d074a51af27ba1ed3c4d30f97cdf04132ec822bdb267a` |
| `Image` | `aa38088c4fb39d15aeaed68fa63d78f462d71df668da73d4590a61d4b613add6` |
| `bcm2710-rpi-cm0.dtb` | `f6c9ee59ccc5adb164ddba6508acc99e8038d2fe2017bd1f5fd5567af4999094` |
| DNS Aシリアル | `9625224e6f92eaa58bb7eb04ef8f2bcb3d9bf19b02052f3d451f06fb421ecc61` |
| DNS Bシリアル | `1e0ac0c290a0f925974eb6bc4a94c88bce390e71962face8200be522ce5b95f6` |
| DNS Aパケット | `86fdbfb1450aa074389815eb2ccd91ca768c0b1a3790c3a410925f6ba8e9127d` |
| DNS Bパケット | `f2d44213e27f9e82fc3ff05be6e682e38122cd1da35dd45cf4b9be8c8cbc2e57` |
| NTS A試験 | `1a8a42a7b288005fd2f8f35c2845be5c1aacf9144974fbffa295724d96e013f0` |
| NTS B試験 | `a242ce3052c3835cb06b38d8efd05dd70028ed838bcd025f04d16dc6354f05f3` |

結果はQEMUのものであり、実機の通信や物理SDへの書き込みは未確認。
