# TCP MTU probingとICMP black hole

- 状態: host・QEMU採用run成功
- 実行基準: 必須ICMPのcommit `d1aa6119d24f2dcc89c33264090f2fc3daed4d61`と記録した未commitの写し
- 利用者の決定: 製品のnetwork起動で`net.ipv4.tcp_mtu_probing=1`を設定する

## 計画と条件

試験専用のAP namespaceにTCP serverを置き、clientは256 KiBを送る。
APのnftablesで40078番向けの800 bytes超をICMPv4 type 3 code 4へrejectし、
そのICMPをAPのoutputで捨てる。製品のfirewallは変更しない。
実routerのMTU変更ではなく、制御したpacket長の制限とICMP遮断による比較である。

値0と1で別々のTCP接続を使い、各30秒まで待つ。
0は未完了で再送があり、1は全量を受けたserverの応答が届くことを採用条件にする。
MSSと再送回数、ICMP dropのcounterも保存する。
0で止まったsocketはresetしてから1へ進む。最後の製品値は1に戻す。
固定したhwsimの6接続条件・監視停止・秘密非露出・write校正とwrite 0も維持する。
公開test-only accountのA再起動1回であり、fresh A/Bの受入れではない。

## 根拠と危険

[値の意味と比較](../research/component-options/dhcp-limits.md)は固定kernelの一次資料による。
値1はTCPの再送を手掛かりにするため、ICMP遮断とWi-Fiのpacket損失を完全には区別できない。
誤検出でMSSを下げ、小さいsizeが最長10分ほど続く恐れがある。
既定の再探索間隔600秒がこの目安であり、厳密な回復上限ではない。
送信量や輻輳状態などで再探索が遅れることもある。UDPやDHCPのMTU検査にはならない。
製品で変更するsysctlはtcp_mtu_probingだけで、永続fileへ保存しない。

## 結果

hostは51 tests、25.690秒、OK。C fixtureは通常の全量転送、空応答、接続拒否をloopbackで検査した。
初回QEMUは93秒、PrivacyErrorで停止し、transcriptはprivacy guardが保存を拒否した。
bootの結果は例外の型だけで、詳細な拒否理由は未採取だった。転送を観測できたとはしない。
生成したguest scriptに固定test PIN・passwordが含まれないことは独立に確認した。
原因を断定せず、hwsim runnerだけに固定enum相当の理由名を残す診断を加えて再試行する。
privacy guardの検査・拒否・transcript非保存は変更しない。

2回目のQEMUは626秒、status 0だった。起動時の値1と、実行入力26件のhash一致を確認した。

| 設定 | 30秒以内の転送完了 | 観測時間 | MSSの変化 | 再送回数 |
|---|---|---|---|---|
| 0 | 未完了。socketへ入れられた量は53248 bytesで、serverの全量受信応答なし | 30.059秒 | 948のまま | 7 |
| 1 | 262144 bytesをserverが検査し、全量受信の応答が到着 | 7.857秒 | 948から748へ低下 | 29 |

APでICMP type 3 code 4のdropを34 packet、19584 bytes数えた。
この比較では、ICMPが遮断されても値1は小さいsegmentへ切り替えて完了した。
1回の成立確認であり、速度の分布や実networkでの回復を保証しない。
既存6接続条件、flushとmonitor-kill、DHCP/RA・privacy・MTU、秘密非露出も成功した。
write校正成功、idleとproductのwrite増分はともに0だった。
parserは診断追加後11 tests、0.021秒、OK。ShellCheckは出力なし、終了0。
初回のPrivacyErrorは再発しなかったが、原因は未確定のまま残す。
初回のraw transcriptは保存されておらず、再取得できない。成功runで代用しない。

## 再現

```sh
docker/msd-dev python3 tests/msd-network/run.py
docker/msd-dev python3 -m unittest discover -s tests/msd-network -p '*_test.py'
docker/msd-dev python3 tests/msd-network/hwsim_qemu.py \
  --build output-kernel-hardening-product --out output/p1-tcp-qemu-02 \
  --prepared output/p1-dhcp-fixture-02 --seed output/p1-monitor-qemu-02/disk.img --tcp-bh
```

固定image・SDK・test-only seed・AP fixtureは[DHCPの記録](2026-12-14-p1-dhcp-limits.md)と同じ。
ただし、起動scriptを更新して製品imageを再生成した。
ICMPの規則自体は[別の採用run](2026-12-14-p1-icmp.md)から変更していない。
実行時HEADは`d1aa6119d24f2dcc89c33264090f2fc3daed4d61`で、
TCP用の未commit差分を含む。変更した製品側の写しはS45だけである。
起動後のhash検査とhost側の26入力の照合を分け、いずれも一致を確認した。

## 生データ

[証拠archive](2026-12-14-p1-tcp-mtu-probing-evidence.tar.gz)に、成功・失敗した試行、
入力とbinaryのhash、実行したsource、hostの検査結果を残す。内部54件のhashを照合した。
archiveのSHA-256は`601cc80541e7fbac915d95d1fbf300edf99e0f69dc2ec710a22f00db927cf2b7`。
最終の設定は1へ戻した。実機、fresh/B、IPv6 black hole、実際のWi-Fi損失による誤検出、
10分の再探索は未確認である。

## 未確認

IPv6 black hole、Wi-Fiの実損失による誤検出、10分間の再探索、実機、fresh A/B、画面は未確認。
