# Task 53 / R08の時刻サービスの権限削減

## 目的と採否

時計とネットワークを待つ監視親、firewall検査子、NTPsecに、
それぞれに必要な権限だけを残す。隔離に失敗した場合、時刻サービスだけを止める。
管理コンソールと資格情報の回復は、時刻サービスに依存させない。

基準と候補を同じQEMU試験器で測る。各スロットの初回起動と再起動を1回ずつ試す。
この回数は起動経路の確認に限り、同期時間の性能比較には使わない。
採否には、基準で成立するNTS鍵交換と同期、同一UIDでの禁止操作の対照、
Landlockなしでの起動拒否と回復、A/Bでのアイドル書き込み0セクターと正の対照、
カーネル強化ゲートで追加の失敗がないことを用いる。
公開上流の失敗は、基準の結果、ntpdのログ、pcapを照合して別に扱う。

## 基準と変更範囲

基準はmainの `3cd10c9fba2db86d611d737ae5446ca29cbed693`。
比較に使うSDイメージはDNS実験の全体ビルドから再利用する。ビルド元は
`20a8e8a5207c9d5b27dc23808c7adad8bd25a879` で、`package`、`configs`、`board`、
`vendor`、`Config.in`、`external.mk`、`external.desc` の差分はない。
基準SDイメージのSHA-256は `3e2a4de711deda2ece5e82a82638563a4cd84b99185fb2fb6a7336de027628cb`。
[R08の基準採取](2026-12-21-r08-privilege-baseline.md)では、時計を待つ監視親の
実効・許可・bounding setが `0x20015c0`、NNPが1で、ソケットFDはなかった。
NTPsecはその採取に含まれない。[先行するQEMU採取](2026-12-20-t57-stage4-daemons.md)では、
ntpdはUID/GID 204、実効集合 `0x2000400`、bounding set `0x20004c0`、seccomp mode 2だった。

| プロセス | capabilityとFD | ファイルの境界 |
|---|---|---|
| 時刻監視親 | RTCの読み取りと時刻設定、UID/GIDを変える子の起動、firewall検査子の起動に必要な `0x20015c0` を維持。呼び出し元のFD 3以上を閉じる | RTCを閉じた後にLandlockを適用。設定・ライブラリの読み取り、`/dev/null`、RAM上の時刻サービスのファイルを許可 |
| firewall検査子 | `NET_ADMIN` だけ。標準FD以外を閉じる | 監視親の隔離後に起動する検査子はLandlockも継承。検査はルールの読み取りとマーカーの確認のみ |
| ntpd | 起動時に `NET_ADMIN` を持たず、UID/GIDの変更前に `SETUID`、`SETGID`、`SETPCAP` をbounding setから落とす。標準FDと同期状態用FD 198を渡す | 設定、CAとライブラリ、ローカル時刻帯、`/run`のファイル読み取りを許可。PIDファイルと `/run/msd-time/ntp` に書き込みを限る |

`/etc/resolv.conf` の実体はRAM上の `/run/resolv.conf`。
ネットワークの再初期化が一時ファイルからrenameするため、inodeを固定せず `/run`
にファイル読み取りを許可する。これは `/run` の一覧や書き込みの許可ではない。
時刻の読取り用FD、監視親の錠、firewall検査子の余分なFDをntpdに引き継がない。
LandlockはABI 5以上を必須とし、許可していないファイルとデバイスへの操作を拒否する。

永続領域への書き込みは追加しない。drift、cookie、ログ、同期状態はRAMに置く。
[書き込みの台帳](../design/write-policy.md)に登録が必要な新しい永続経路はない。

## 試験手順

空のBuildroot出力を使い、`msd_cardputerzero_defconfig` から全製品を構築する。
候補のQEMUイメージでは、ランチャーとntpdを後から差し替えない。
ホストはUbuntu 26.04.1 LTS、カーネルは `7.0.0-48-generic`。
開発用イメージ `sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`
のQEMU 11.1.3を使う。Buildrootは `fdd5941e9753447802dc5fdcd67da3fc31f86659`、
Bootlin 2026.08-1 / GCC 15.3.0を使用した。

```sh
make -C vendor/buildroot BR2_EXTERNAL="$PWD" O="$build" msd_cardputerzero_defconfig
make -C "$build" -j8
python3 tests/msd-time/run.py
python3 tests/msd-time/trace_test.py
python3 tests/msd-time/archive_test.py
for slot in A B; do
    python3 tests/msd-time/qemu.py --build "$baseline" --slot "$slot" --out "baseline-$slot"
    python3 tests/msd-time/qemu.py --build "$build" --slot "$slot" \
        --expect-reduced-bounding --sandbox-control --out "candidate-$slot"
    python3 tests/msd-time/qemu.py --build "$build" --slot "$slot" \
        --no-landlock --fresh-only --out "no-landlock-$slot"
done
```

NTS試験器は起動後の時刻、PID、開始時刻、capability、FDと同期状態を記録する。
DNSは時刻の目印を待って起動する。時刻設定直後のntpdログを残す。
名前解決に失敗したときは、DNSが上流を選んだ後に時刻サービスを一度だけ再起動する。
DNSの準備、ntpdの起動、NTSの同期を分けて記録する。
禁止操作は製品と同じLandlockルール作成処理を使い、同一UIDの制限なし対照と比較する。

## 採取結果

空の出力からの全体ビルドは終了値0。生成物のSHA-256は次のとおり。

| 生成物 | SHA-256 |
|---|---|
| `sdcard.img` | `b54414a31515e76250a8265e8f68236bad65da8e393c66e15819b4b193bf8026` |
| `rootfs.squashfs` | `544f9fadede6ddd46aabd4842174740ecfde1d53940e20949d05064a4f512292` |
| `msd-update.raucb` | `a93ef0b9b9fe032952cface286fdb4cfb51d9a677f9b904cee4cc94be36039f1` |
| `msd-time-launch` | `bae954c0d6047827e168c1872dfd00b4e4d1e45b344af56d990cf06f2acc81ca` |
| `ntpd` | `29278169b8514ca33776a5f0cf148b8bbcbb8a6d9aa7f4d59cc6ed3850d14d9a` |

[CSV](2026-12-21-r08-time-privileges.csv)を参照。Outpostホストでは、
4つの公開名が返した28アドレス全てにTCP 4460で接続した。これはQEMU内の
NTS鍵交換、UDP 123、同期の成功を示さない。旧試験器の基準A/Bの初回起動と再起動では、
ntpdが稼働していたが、全4名の名前解決が一時失敗し、pcapにTCP 4460もUDP 123も
現れなかった。`STA_UNSYNC=1` で、試験の終了値0は同期の成功を意味しない。

改訂した試験器では、最初の名前解決エラーを保存し、DNSの上流準備後に
時刻サービスを再起動した。基準ではA/Bの初回起動・システム再起動の4回で
全4上流のNTS鍵交換と `STA_UNSYNC=0` を観測した。候補の初回起動は、
A/Bとも全4上流の鍵交換に成功し、時刻の補正を記録した。システム再起動後も
A/Bとも全4上流の鍵交換に成功し、`STA_UNSYNC=0` を観測した。
Bの初回起動ではNTP応答があり、ntpdは `leap=0, stratum=2` を返したが、試験の観測期間中、
カーネルの `STA_UNSYNC` は1のままだった。上流到達不能とは判定しない。
候補Aの初回起動では `STA_UNSYNC=0` の採取後、基準と同じく終了前に
カーネルの非同期状態がログに現れた。同期状態の持続は未確認で、
Bの初回起動で観測期間内に同期を確認できなかった原因も確定していない。

候補の初回起動の監視親はUID/GID 0、補助グループなし、NNP 1で、FDは
`/dev/null`、標準出力・エラー用のRAMログ、錠、timerfdだった。
ntpdはUID/GID 204、補助グループ204、NNP 1、seccomp mode 2で、実効・許可・
bounding setはいずれも `0x2000400`（基準のbounding setは `0x20004c0`）。
継承集合・ambient集合は空だった。標準FDと同期状態用FD 198、
ntpdが開いたソケットなどを記録した。短命なfirewall検査子の直接採取は未確認。
同一UID 204の対照では、一覧、既知名の読取り、切り詰め、作成、rename、linkは
隔離時に `EACCES`、制限なしでは全て成功した。製品と同じルール作成処理を使う
試験用プロセスの結果であり、動作中のntpdに対する操作試験ではない。

Landlockを起動引数 `lsm=capability,yama,bpf` で無効にすると、A/Bとも
時刻サービスは起動を拒否し、管理コンソールから再度実行しても拒否した。
同じ起動引数で `boot-test.py --recovery-reset` を実行し、A/Bとも資格情報の
回復、再起動後の旧パスワード拒否、新パスワードでのログインとsudoを確認した。
アイドル時の60秒間のSD書き込み差分はA/Bとも0セクター。正の対照では
`/data` に64 KiBを書いて同期し、削除したときに各904セクター増えた。

候補と基準のカーネル生成設定はバイト単位で一致し、カーネル強化検査のJSONも
A/Bとも一致した。各スロットとも `OK: 186`、`FAIL: 85` で、追加の失敗はなかった。
生ログとpcapを含む149ファイルの `SHA256SUMS` のSHA-256は
`110c44ca4117f413323a45d4501f91de7e303386440c7e240990f7998eeceec4`。
実機のRTC、実機での通信・同期、物理SD内部の書き込みは対象外。

## B初回起動の追試

候補Bの初回起動だけ `STA_UNSYNC=0` を観測できなかったため、製品バイナリを
差し替えず、候補A・候補B・基準Bで各3回を試した。各回とも未起動のSDイメージを
複製し、3条件を同時に起動する組を3組繰り返す。スロットを指定する引数と
候補だけに使う `--expect-reduced-bounding` 以外の条件はそろえた。

```sh
for n in 1 2 3; do
    python3 tests/msd-time/qemu.py --build "$build" --slot A --expect-reduced-bounding \
        --fresh-only --trace --fresh-trace-seconds 1200 --out "candidate-A-$n" &
    python3 tests/msd-time/qemu.py --build "$build" --slot B --expect-reduced-bounding \
        --fresh-only --trace --fresh-trace-seconds 1200 --out "candidate-B-$n" &
    python3 tests/msd-time/qemu.py --build "$baseline" --slot B \
        --fresh-only --trace --fresh-trace-seconds 1200 --out "main-B-$n" &
    wait
done
```

30秒ごとに、ntpdの選択peer、reach、オフセット、jitterと、`adjtimex` の状態・
補正値を採取する。600秒と1200秒を判定点とし、一度でも同期したかと、
最終の採取時の状態を分ける。採取点の間の遷移は数えない。
`elapsed` は観測開始からのsleepの合計で、起動後の秒数ではない。
採取間の実経過は `NTP_MONOTONIC` で照合した。

QEMUバイナリのSHA-256は全条件で
`d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`。
カーネルの設定は一致したが `Image` のSHA-256は候補が
`3aebd7b97eb836e5890e86d495ea638d6b1b8053da3397d5fe69452167d88ca8`、
基準が `9bf72d7f42c42889aa122e65c8abbfc66524fd8a1d963cc63a29443108eb9efd`。

製品のntpdログとカーネルログを照合した。通常のLandlock設定ではexec後の拒否を
監査ログだけで追えないため、監査用の別試行では候補BのランチャーをRAM上で
差し替え、`landlock_restrict_self` の第2引数を
`LANDLOCK_RESTRICT_SELF_LOG_NEW_EXEC_ON` に変えた。カーネルに `audit=1` を
指定した初回はリングバッファに観測開始時の記録が残らず、2回目では
`log_buf_len=2M` を追加した。この2回は同期率に含めない。

### 追試の結果

製品バイナリの9回は全て終了値0で、各回41点を採取した。全てDNS準備後に
時刻サービスを再起動し、4上流とのNTS鍵交換、ntpdの選択peer、時計のstepを
確認した。次の表は同期を初めて観測した時点を示す。単位は秒。

| 条件 | 回 | ntpd | カーネル | カーネル（monotonic差分） |
|---|---:|---:|---:|---:|
| 候補A | 1 | 390 | 1050 | 1072 |
| 候補A | 2 | 390 | 450 | 459 |
| 候補A | 3 | 330 | 390 | 394 |
| 候補B | 1 | 390 | 540 | 551 |
| 候補B | 2 | 330 | 810 | 827 |
| 候補B | 3 | 330 | 390 | 394 |
| 基準B | 1 | 390 | 570 | 581 |
| 基準B | 2 | 330 | 450 | 459 |
| 基準B | 3 | 330 | 330 | 334 |

600秒までのカーネル同期は候補A 2/3、候補B 2/3、基準B 3/3だった。
1200秒までと1200秒時点はどの条件も3/3だった。最終状態は全て
`adjtimex.status=0x2001` で、最初の同期から最終点までの採取点に
非同期への復帰はなかった。ntpd同期後もカーネルが非同期だった採取点の
ntpdループのオフセットは候補で−6.048～+2.802 ms、基準で−2.313～+4.754 ms。

候補と基準のntpdは実効集合に `CAP_SYS_TIME` を持ち、いずれも起動時に
`TIME_ERROR: 0x41: Clock Unsynchronized` を記録した。候補の遅い回でも
最終的にカーネルPLLが同期し、ntpdログに `ntp_adjtime` の失敗や
drift書き込みの失敗はなかった。driftは全回で未生成で、ntpsecの最初の
毎時書き込み処理はこの観測窓の外にある。製品設定にleapfileの指定はない。
ファイル書き込みの成功をこの観測で確認したわけではない。

監査用2回は510秒と450秒でカーネル同期を観測した。2回目では時刻ランチャーの
ドメインで `/etc/protocols` の読み取り拒否3件を採取したが、これらは
観測対象のntpd起動前で、その後のntpd起動と同期は成功した。
対象ntpdの拒否は採取できなかった。ただし監査キューのあふれで
`audit_lost` は3341まで増えたため、拒否がなかったとは判断しない。

先行する[NTPsecの追試](2026-12-08-nts-kernel-sync.md)では、初期周波数校正と
PLL更新待ちの間に、選択peerがあってもカーネルが非同期のままになることを
内部状態で確認した。今回もntpdの同期が先行しており、起動ごとの同期時刻の
ばらつきと整合する。ただし今回は製品ntpdの内部カウンターを採取しておらず、
短い窓では候補の同期率が低い。各条件3回では同期時刻への影響を除外できず、
最初の候補Bの原因も断定しない。同期に影響する権限不足や拒否は特定できなかった
ため、製品のcapabilityとLandlock規則は変更しない。

生ログ、pcap、条件ごとの採取値をまとめた `timelines.json` など104ファイルを
照合した。追試の `SHA256SUMS` のSHA-256は
`1683ea8d7fa9cd23ba0c8a1b21be21b90584daeae67e26648ee73c71850585c2`。

全追跡ファイルの厳格JIS走査は `errors=0 warnings=9 files=1917`（終了値1）。
警告は基準と差分のないJISスキルの説明2件とフォント調査の例示7件だった。
