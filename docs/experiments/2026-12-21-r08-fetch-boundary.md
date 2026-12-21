# R08: HTTPS取得子のファイル隔離

## 目的と受入条件

[隔離前の基準](2026-12-21-r08-privilege-baseline.md)では、UID/GID 201の対照プロセスで `/data` を一覧できた。共有DACは変えず、RAUCのHTTPS取得子だけで一覧・読取り・書込みを拒否する。

実子の `CapBnd=0`、`NoNewPrivs=1`、親子ソケットとCA・名前解決の読取りを確認する。対照では一覧・既知ファイル読取り・書込み・rename・link・ブロック装置・不要な継承FDの拒否を確かめる。Landlockが使えない場合は英日併記でローカル更新を案内し、HTTPS要求を0件とする。A/Bの署名済みHTTPS更新から再起動・確定まで、ローカル更新・回復、無操作時のSD書込み0と正の対照、カーネル強化の非退行も受入条件とする。機能確認は各経路1回で、性能の比較には使わない。

## 条件と再実行

- 基準: `89b0bd07d6d4067823379aa6da54baddaa2f5b47`。Buildroot 2026.11、RAUC 1.15.2、GCC 15.3.0、Linux 6.18.64-v8。基準の `O=output/r08-baseline` を再利用してRAUCを作り直した。
- 開発イメージ: `ghcr.io/uist1idrju3i/msd-dev@sha256:df5a1a652cc43d68ac91d7632c59e83baf1155d3c694c89b46a9b6d365670ea2`。QEMU 11.1.3、raspi3ap、512 MiB。USB Ethernetの試験網で外部へは接続しない。
- [取得試験器](../../tests/rauc-buildroot/fetch-user-qemu.py)はスロットごとに別のSD写しを用意し、初回起動と再起動では同じ写しを使う。TLS 1.3サーバーが要求を受け取った時点で実子を採取する。試験サーバーの応答は署名済みbundleではない。

```sh
make -C output/r08-baseline rauc-dirclean
make -C output/r08-baseline -j4
for slot in A B; do
  python3 tests/rauc-buildroot/fetch-user-qemu.py --build output/r08-baseline \
    --slot "$slot" --boundary confined --out "output/r08-fetch-$slot"
done
python3 tests/rauc-buildroot/fetch-user-qemu.py --build output/r08-baseline \
  --slot A --boundary no-landlock --out output/r08-fetch-no-landlock
tests/rauc-buildroot/run.sh
```

## 結果

[生値と失敗試行のCSV](2026-12-21-r08-fetch-boundary.csv)。取り込み条件はまだ満たしていない。

- 先行ビルドではA/Bの初回・再起動の4経路でHTTPS要求を受け取った。Bの再起動時、子はUID/GID 201・group 201、`CapEff/CapPrm/CapBnd/CapAmb=0`、`NoNewPrivs=1`、`Seccomp=0` だった。親の `CapBnd` は `000001ffffffffff`。実子の出力に `HTTPS fetch Landlock applied (ABI 7)` があった。
- 同じ採取でFD 0は `/dev/null`、1/2はRAMのログ、3は親子ソケット、4/5はeventfd、6は別のソケットだった。パッチは転送初期化前に4以上を閉じる。その後libcurlはwake-up用FDを作るが、採取した全FDの生成元を一つずつ追跡したわけではない。
- Landlockを無効にした先行2試行はHTTPS要求0件だったが、試験器が待ち時間を超え、英日併記の案内とRAUC終了値を確認できなかった。要求0件だけでは合格に数えない。
- 再ビルド（08）のA初回と再起動では、Landlock無効時にRAUCが終了値1を返し、英日併記でローカル更新を案内した。試験サーバーへの要求は両方とも0件だった。この対照は `rauc info` を使い、製品の更新入口全体は通していない。
- 先行ビルドのBでも初回・再起動・資格情報回復・回復後の再起動がいずれも終了値0だった。
- 先行ビルドでAの資格情報回復と回復後の再起動は終了値0。署名済みHTTPSの完全更新は準備段階の容量不足と待ち時間超過で止まった。ローカルbundleの更新、同一規則による禁止操作と継承FDの対照、名前解決、最終イメージでのSD計測は未確認。
- カーネル強化ゲートはA/Bとも186件合格、固定基準から据え置きの85件が不合格で、ゲートは終了値0。RAUC Buildrootのホスト試験は36件で終了値0。更新ホスト試験には、Gitメタデータが見えない試行と、DNS保存の10件が不合格になった試行がある。変更による回帰かは未判定。

### ハッシュ

既存のターゲット用CFLAGSを保持してビルドした生成物を、先行QEMUの生ログと区別する。再ビルド（08）は終了値0。先行QEMUの成功をこの生成物の結果には数えない。

| 対象 | SHA-256 |
|---|---|
| 再ビルドログ | `164f0cd4a0dcf6aed92e58e29a3715fc8c9312216df92ddcac81b6f66090ad44` |
| QEMU | `23cbc528607cf91c6344408b0b51611f6e6494697667fa371256cc82c875647f` |
| Image | `14b6abcd52508d53f99fb7a1dc980a224e4e1001b05d35ac15c68df9136292c5` |
| Linux生成設定 | `dd4a068173b9852f461bd9a60a7e60e53284534d463de57f5456b0fc7d76ed5d` |
| rootfs.squashfs | `24b96789daac32fc997931b76d3bfacf582b19520c2595fd50886995e6719a79` |
| msd-update.raucb | `3db496c7998892982b7b81f95f79e6910a9af8efec1fbfbba3a0ffc6fe179c41` |
| sdcard.img | `6072d50cff484a66080685b30edd7a90845f9218ffb49012524d9ab02d4cb693` |
| 先行HTTPS A 初回 | `4613bc8cfda3028950ca4684fc2614feae9aadcc1137f2bcf2dfcf59049cc879` |
| 先行HTTPS A 再起動 | `40911b66640420acbeac704ef571b258f3faa6441a2107b71e04d75a24be2e91` |
| 先行HTTPS B 初回 | `03994aa38fae33849130c3715b9de92320d49b306f2aa6b043553251fadfd46` |
| 先行HTTPS B 再起動 | `5cdeafb3a9386fe13c630ab797eb10034c316fb78c3badbea1c32000fd08e2a1` |
| Landlock無効試行02 | `aff930b1f89c13edb6c041e517e1761594b9abb2d1c4c4c946ff05647bee2b60` |
| Landlock無効試行05 | `18689610ec30863734239b32384b7adefad15a97b5de696300e5bcea5531ca3b` |
| 再ビルド（08）のLandlock無効・A初回シリアルログ | `7c10cf9d685f0ecc40949d9843a1dd7c15ab593d14923bae2d0a948c6b7d7704` |
| 同じ試行のHTTPS要求記録 | `b76ff1034902c9878fab15910c878ffd2990dece60af093c81e9ffb09db75282` |
| 再ビルド（08）のLandlock無効・A再起動シリアルログ | `4a20f48130b1ed553e0d63615c2498fd64281bade062630316f9e0cfcdb63016` |
| 同じ試行のHTTPS要求記録 | `e8bf1345616666bd80b5336cb898ebffa3908beb924c61491f65a73769ac5fb0` |
| カーネル強化ゲート | `dd786f95e2aa421325f83dab2133adba8441e6098a738a3dc4628b8e3fd57e93` |

QEMUの結果は実機の回復、電断、SD内部の書込み、実機ネットワークの検証ではない。
