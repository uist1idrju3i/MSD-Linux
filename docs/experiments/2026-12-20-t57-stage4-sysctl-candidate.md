# task 57: sysctl強化候補の製品試験

- 開始日: 2026-12-20
- 基準: [設定を追加していない製品の読み戻し](2026-12-20-t57-stage4-dns-sysctl.md#sysctl)
- 生の値とハッシュ: [CSV](2026-12-20-t57-stage4-sysctl-candidate.csv)

## 条件と手順

[現行の製品基準](2026-12-20-t57-stage4-optimizer-baseline.md)と同じソース、固定OCI、GCC 15.3.0を用いた。
製品defconfigの写しの `BR2_ROOTFS_OVERLAY` に実験用overlayを追加し、以下の内容を `/etc/sysctl.d/90-msd-stage4.conf` に置いて別の出力先で構築した。
生成したSquashFSから設定を抽出し、overlayの原本と一致することを確認した。

```ini
kernel.kptr_restrict=2
fs.protected_hardlinks=1
fs.protected_symlinks=1
fs.protected_fifos=2
fs.protected_regular=2
net.ipv4.conf.all.accept_redirects=0
net.ipv4.conf.default.accept_redirects=0
net.ipv4.conf.lo.accept_redirects=0
net.ipv6.conf.all.accept_redirects=0
net.ipv6.conf.default.accept_redirects=0
net.ipv6.conf.lo.accept_redirects=0
```

QEMU 11.1.3のA/B両スロットを使う。DNS試験ではネットワーク準備後、問い合わせ前に設定ファイルを読み、`sysctl -n` の値と終了値を記録する。
ファイルの11項目に加え、IPv4とIPv6の `usb0` のredirect受け入れを確認する。実効値の取得が失敗した項目は0として扱わない。
回復試験は `test-boot.sh` と `test-ab.sh` の `--recovery-reset`、DNSは `tests/msd-dns/qemu.py` のfixture試験と公開経路、時刻同期は `tests/msd-time/qemu.py` の初回起動と再起動を用いる。

## 失敗した試行

回復Aの初回は、SDイメージを一時ファイルへ複製する段階で `OSError: [Errno 28] No space left on device` となり、終了値1だった。QEMUに到達していないため、製品の回復失敗とは判定しない。
カーネル構築の証拠11,387件を退避し、不一致0を確認してから再生成できる中間出力を削除した。同じイメージを別の出力先で試し、回復Aは終了値0だった。

## 結果と採否

DNS fixture試験と公開経路試験で、A/Bとも13項目を設定どおり読み戻した。
基準では `kernel.kptr_restrict` と調べた `fs.protected_*` が0、調べたredirect受け入れは1だった。候補では上の設定値に変わり、`usb0` のIPv4とIPv6も0だった。
これは読み戻しによる確認であり、パケットを受けたときの挙動や、未試験のインターフェースまでは確認していない。

| 試験 | A | B |
|---|---|---|
| 回復と再起動 | 初回1、再試行0 | 0 |
| DNS fixture | 0 | 0 |
| 公開経路のDNS | 1、Unbound確認で停止 | 1、Unbound確認で停止 |
| 時刻同期の初回・再起動 | 0・0 | 0・0 |

ホストのDNS・時刻試験はともに終了値0だった。公開経路では読み戻し後、問い合わせ前の `unbound-process` で停止した。
[基準の追試](2026-12-20-t57-stage4-dns-sysctl.md#pidを追跡した追試)でも同じ段階が失敗した。そこでPIDを追跡して確認した走査と再起動の競合は、今回の試行では計測していない。
従って、この失敗をsysctlによる回帰とは判定せず、公開経路の問い合わせやチェックポイント後の再起動を成功とも扱わない。
試験前後でイメージ・設定・計測器10件のSHA-256が一致した。

設定ファイルの採用は保留する。回復・fixture・時刻同期は通ったが、公開経路のDNS試験を完走していない。実機の通信と回復は未確認。
