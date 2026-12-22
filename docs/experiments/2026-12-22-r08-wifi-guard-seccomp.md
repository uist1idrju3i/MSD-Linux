# R08: Wi-Fi監視子のシステムコール追加測定

## 目的と判定基準

Wi-Fi監視子に対象を絞り、wpa_supplicantの異常終了とネットワークサービスの停止で、
子の回収とプロセスグループの停止を採取する。DHCP監視子、firewall監視親、
wpa_supplicant自体は対象に含めない。

QEMUのA/Bで仮想無線を各1回使う。性能は比較しない。WPA2とSAEの接続を確認した後、
異常終了を起こす対照と通常停止のそれぞれで、監視子のグループへのシグナル発行、
上流の回収、旧PIDの消失を確かめる。許可リストは監視子の役割と照合し、
設定に失敗しても上流が起動せず、停止・回復・遮断を壊さない場合だけ導入する。

## 条件と再現

基準と製品イメージは[syslogdの追加測定](2026-12-22-r08-syslogd-seccomp.md)と同じ。
先行測定のhostapd 2.12を含むhwsim試験用イメージを再利用した。
ゲストに載せるのは試験用ファイルだけで、製品のrootfsは差し替えない。

```sh
python3 tests/msd-network/hwsim_qemu.py --build "$BUILD" \
    --prepared "$FIXTURE" --guard-trace "$STRACE" --out "$OUT/guard-A" --slot A
python3 tests/msd-network/hwsim_qemu.py --build "$BUILD" \
    --prepared "$FIXTURE" --guard-trace "$STRACE" --out "$OUT/guard-B" --slot B
```

## 役割との照合

監視子は上流をforkし、上流が起動の合図を待つ間に自分の権限を落とす。
監視子はPIDファイルを書き、合図を送ってからlifeline FDと子の状態を監視する。
`waitid` の `WNOWAIT` は終了の検出であり、回収ではない。監視終了時には
`kill(-child, SIGKILL)` でグループにシグナルを送り、`waitpid` で上流を回収する。
RAMに置くPIDファイルを削除し、lifelineとロックのFDを閉じる。
DHCP監視子だけが呼ぶアドレス・経路の後始末はこの対象に含めない。

監視子を対象にするならfork後、上流に合図を送る前に適用する必要がある。
fork前に適用すると、上流がこの規則をexec後も引き継ぐ。上流に既に適用されている
ネットワーク用フィルターは別物で、監視子には適用されない。

## 結果と判断

A/Bとも仮想無線のWPA2とSAEで接続した。WPA2の上流を異常終了させた試行では、
`waitid` が `CLD_KILLED` を返した後、監視子はグループへ `SIGKILL` を送り、
`wait4` で同じPIDを回収した。SAEで通常のネットワーク停止を指示した試行では、
監視子が `SIGTERM` を受けた後、同じ後始末を行った。4件とも
`unlinkat` でPIDファイルを消し、両プロセスが消えた。通常の待機は `ppoll` と
`waitid`、停止時のシグナルハンドラーから戻るときは `rt_sigreturn` を観測した。
残りの後始末は `close` と `exit_group`。hwsimの試験区間でSD書き込みは増えず、
書き込み計が増える正の対照も通った。

初回は上流の親を特定した後、`argv[0]` に実行ファイルの絶対パスを期待する試験器が
停止した。再試行では `/proc/PID/exe` と、起動側が渡す `msd-network-launch wifi`
を分けて確認した。[同名CSV](2026-12-22-r08-wifi-guard-seccomp.csv)に失敗試行、
生の集合と証拠のハッシュを載せた。

**今回はフィルターを追加しない。** 終了時の集合は絞れたが、採取開始は上流の接続後。
起動を許可する前から制限するには、PIDファイルの作成・書き込みとgateへの送信も
許可する必要がある。範囲を実測しておらず、フィルター設定不能時に子を起動せず
回収できる対照も未実施。合図を送った後に適用してこの測定不足を避ける方法では、
隔離に失敗した状態で上流が起動し得るため採らない。

製品は変更しておらず、候補の全体再ビルド、禁止呼び出し、制限なし、ABI不一致の
対照は未実施。観測はAArch64のみで、カーネルの32ビット互換ABIおよび実機の無線と
SD内部動作は未測定。

## ネットワークのホスト試験の比較

候補 `5adda6a620b60f408fb55700a0e0bd50beb7995a` の失敗がこの変更だけで
起きるかを確かめるため、クリーンな `origin/main`
`55d2785616c7c2b2e7da3aba4478227af9b5a81e` を別の作業ツリーに取り出した。
それぞれの作業ツリーのルートで、同じ開発用イメージ `msd-dev:local`
（ID `sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`）
を使って各1回実行した。比較するのは性能ではなく、失敗またはエラーになった試験名。

```sh
docker run --rm --tmpfs /tmp:exec,size=128m,mode=1777 \
    --tmpfs /dev/shm:exec,size=128m,mode=1777 -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$PWD:/work:ro" -w /work msd-dev:local sh -c \
    'tests/msd-network/run.sh && python3 -m unittest discover -s tests/msd-network -p "*_tests.py"'
```

双方とも `Ran 82 tests`、`FAILED (failures=16, errors=3)`。失敗・エラー名は
19件すべて一致し、片側にしか出ない項目は0件だった。前半が失敗したため、
`&&` 以降の試験はどちらも実行されていない。

- `monitor_tests.Monitor` の失敗16件と `test_startup_check_failure_launches_nothing`
  のエラー1件は、UID 1000で起動した監視プログラムが `monitor.c` のUID検査で
  終了し、制御ソケットや検査の記録を作らなかったため。対象の製品コードと試験は
  両方のコミットで同じ。
- `store_tests.Store` と `wifi_tests.WiFi` は `setUpClass` で `/run` に
  一時ディレクトリーを作れず `PermissionError`。試験本体に到達していない。
- コンテナーではOpenSSLヘッダーを読み込める。コンテナー外の先行試行でのみ
  `persist_accept_tests.PersistAcceptance.test_profile_classifier_rejects_each_corrupted_byte`
  のコンパイルが `openssl/crypto.h` の欠落で失敗した。

基準側で `--user 0:0` を指定し、監視の2件と、ストア・Wi-Fi・プロファイル分類の
各1件を再実行した対照は `Ran 5 tests`、`OK`。rootでの全体試験は
再実行していない。各ログのSHA-256は同名CSVに記録した。
