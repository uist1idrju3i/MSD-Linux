# task 57: 基準イメージの初回DNS応答

- 状態: 失敗再現・原因未特定
- 日付: 2026-12-19
- 関連: [段階4のスタック探査](2026-12-19-t57-stage4-stack-clash.md)

## 条件と手順

前回の初回DNS失敗が候補の変更を入れていないmainの製品で再現するかを調べた。
基準は `08c3ac3fc3bb592491539db86e412d47f1ff6c28` のビルド済みイメージ
（`output/stage4-main-clean`）。試験器にはPR #402の転送修正を含む
`050848f094ecf69d352f44b182b6a6bfc350210f` を使用した。
開発OCI、QEMU 11.1.3、raspi3ap、512 MiBの条件は前回の実験と同じ。
A/Bで独立に新しい出力先とディスクの複製を使った。

~~~sh
python3 tests/msd-dns/anchor_qemu.py --build output/stage4-main-clean \
  --out <新規出力先> --slot A --fixture --checkpoint-reboot
# Bも別の出力先で実施
~~~

## 結果

| スロット | 初回の終了値と時間 | 最初の cloudflare.com | 再起動時のcheckpoint採用 |
|---|---|---|---|
| A | 0、900秒 | `rcode=0 ad=1 answers=3` | 終了値0、91秒 |
| B | 1、664秒 | `rcode=2 ad=0 answers=0` | 初回で停止したため未実施 |
| B（DoH計測付き再試行） | 0、897秒 | `rcode=0 ad=1 answers=3` | 終了値0、76秒 |

Bでは試験用CA、問い合わせプログラム、起動ヘルパーの転送と照合が成功した。
ローカルDoT設定の有効化、Unbound起動、設定検査、実効権限の検査も通過した。
最初の `cloudflare.com` でSERVFAILを受け、`DNS_FAILURE phase=acceptance status=1`
で停止した。製品に対する変更のない基準での失敗であり、スタック探査や自動変数初期化の
回帰とする根拠はない。

## 原因の切り分け

`--fixture` では、UnboundのDoT接続先をテストホストに変更する。
`tests/msd-dns/dot_fixture.py` はTLS処理の後でDNS要求を受け、
GoogleのDoHに中継する。Bのパケット記録ではDoTポートへのTCP接続開始が63件あり、
fixtureはTLS 1.3で受理した要求を87件記録した。このため、接続が一度も
確立しなかったことや、転送に失敗して試験用設定が無効だったことでは説明できない。

Bのfixtureログには `TimeoutError` 1件、`SSLEOFError` 1件、
`ConnectionError` 61件がある。成功したAでも `ConnectionError` は258件あり、
この例外だけでは失敗を説明できない。失敗時の記録には要求名や例外が出た処理がなく、
fixtureからDoHへの接続・応答待ちと、DoT側の読み取り待ちを区別できない。
また、BではNTS接続の成立を示すログがあったが、これはDNSSEC検証の成功を示さない。
したがって、DoH待ち、DoT切断、ゲスト側でのDNSSECの拒否のいずれかに原因を
確定できていない。

同じBイメージを別の出力先で再試行した。テストホスト側で
`urllib.request.urlopen` と応答の読み取りを包み、要求名・種類・ID・UTC時刻・
応答コードを記録した。試験の成否条件は変えていない。
この回は最初のDNS応答もcheckpoint採用も成功した。
`cloudflare.com` のA、DS、DNSKEYのDoH応答は `rcode=0` で、
DoHの接続・読み取りの例外は記録されなかった。
成功時の対照は得られたが、失敗時に欠けた情報は補えない。
原因を判定するには、同じ計測を加えた失敗回でUnboundのDNSSEC検証ログも採り、
対象の要求と時刻を照合する必要がある。

| Bの証拠 | SHA-256 |
|---|---|
| `fresh.log` | `09b26442d19e1b5ec18de12a5f7707a2d026126ed5e016260624259ce4252ce8` |
| `fresh.pcap` | `8fc98efa3a7b4b12991ffb69d8fcb27c8d0d06b484fa96218102d4e189333705` |
| `dot-events.json` | `6f0f5a58020d077327d65901f4cb0f645f129224d07d87ae415e8240d2edcf2d` |
| DoH計測付き再試行のホストログ | `9392529e5d61508500fbead36d768dace1c9c18cff94247d433aaa22689be0f5` |
