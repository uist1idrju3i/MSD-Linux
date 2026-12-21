# R08: DNSサービスの権限削減

## 目的と判定

[R08の基準測定](2026-12-21-r08-privilege-baseline.md)では、DNS監視親の有効・許可・bounding capabilityは `0x1ffffffffff` だった。UnboundはUID/GID 205で `CAP_NET_BIND_SERVICE` だけを保持した。監視親とDoTプローブの役割を分け、運転中の監視親と子が必要のないファイルを開けない構成にする。

QEMUの両スロットで初回と再起動を各1回試す。合格条件は、隔離後の資格情報とFDが設計どおり、IPv4/IPv6から全profileに問い合わせ可能、必須の隔離に失敗したときDNSが起動せず管理コンソールと回復が使えること。60秒のアイドル区間のSD書き込みは各スロット0セクターとし、明示的な書き込みの正の対照では増分を要求する。ここでは機能を確認し、性能の分布は測らない。

## プロセス別方針

| 対象 | 資格情報とcapability | FDとファイル |
| --- | --- | --- |
| DNS監視親（定常時） | UID/GID 0、許可・有効・bounding `0x15e0`、継承・ambient 0、NNP 1。`KILL` はUID 205の子の停止、`SETUID`・`SETGID` は子の降格、`SETPCAP` は子のbounding削減、`NET_BIND_SERVICE` はUnboundへの受け渡し、`NET_ADMIN` は起動・切替時のfirewall照合に残す | 標準入出力、コンソール、ロック、route netlink、処理中のプローブパイプ。書き込みは `/run/msd-dns`。実行はfirewallヘルパー、Unbound、動的ローダー。ライブラリー、Unbound設定、CAは読み取りのみ |
| Unbound | UID/GID 205、補助グループなし。ポート53に必要な `CAP_NET_BIND_SERVICE` のみを許可・有効・bounding・継承・ambientに保持、NNP 1 | 実行前にFD 3以降を閉じる。自身でloopbackのUDP/TCP socketと上流DoT socketを開く。親の制限を継承し、さらにUnbound本体、ローダー、ライブラリー、設定、CAと生成済み `forward.conf` の読み取りに絞る。書き込みは `/run/msd-dns/anchor` の信頼点更新のみ |
| DoTプローブ | UID/GID 205、補助グループなし、capabilityの全集合0、NNP 1 | 標準入出力とFD 3の結果パイプだけを継承。TLS設定とCAは親のメモリーから利用し、新規のファイル読み書きは許可しない。直接IPにDoT接続する |

近似時刻を待つ期間と信頼点の準備は定常時の隔離前に行う。準備用ヘルパーは、既存の `/data/msd-dns` の保存値を読み、必要ならRAMに展開する。利用者が指示した信頼点の永続保存はこの変更の対象外とした。firewall照合の子には `NET_ADMIN` だけを残す。ファイルのLandlockはABI 5以上を必須とし、適用に失敗した子はネットワーク処理に進まない。ネットワーク、シグナル、すでに開いたFDへの操作を新たにLandlockで制限するものではない。

## 条件と再実行

基準はPR #416の `e3036d7f2cf3aca346bf822a99df999661c991e5`。開発用イメージ `ghcr.io/uist1idrju3i/msd-dev:inputs-dabc7cecf9d72823` に、R08の保存済みSDK、カーネル、DTB、SDイメージを渡した。候補は既存のSquashFSを展開し、AArch64 GCCで `-Os -s -Wall -Wextra -Werror` と `-lssl -lcrypto` を指定して再構築した `msd-dns-launch` だけを交換した。fakeroot下で `mksquashfs -noappend -comp zstd -b 131072 -processors 2` を実行し、SD写しのp5/p6の先頭に書き込んだ。フルBuildrootビルドや配布用bundleの置き換えではない。

| 入力・生成物 | SHA-256 |
| --- | --- |
| 基準SquashFS | `12a5a5e815359415e9e68cd3db1b06f68d913b65d23ca9f50151e122426a8594` |
| QEMU 11.1.3 | `23cbc528607cf91c6344408b0b51611f6e6494697667fa371256cc82c875647f` |
| Linux Image | `14b6abcd52508d53f99fb7a1dc980a224e4e1001b05d35ac15c68df9136292c5` |
| 候補のDNSランチャー | `8397b69254a20bb5515810303eedddedce9024a1f5ee29150706cbcc40e2cfc4` |
| 候補SquashFS | `a7c618d9ebb342449b5174208f6f52e015aac02097d3a6d38a425f914a481e0b` |
| 未起動の候補SDイメージ | `3f3e0875f0cae29e3756f5e64742e27c63939c1edd8ecc6463b07b4004913687` |

開発用イメージのIDは `sha256:df5a1a652cc43d68ac91d7632c59e83baf1155d3c694c89b46a9b6d365670ea2`、OSはDebian 13、SDKはBootlin 2026.08-1のGCC 15.3.0。

公開DNS試験は `python3 tests/msd-dns/qemu.py --build "$BUILD" --out "$OUT" --slot A --public-only --checkpoint-reboot`。基準では `--checkpoint-reboot` の代わりに `--baseline-privileges` を指定した。比較用の全profile切替は `python3 tests/msd-dns/failover.py --build "$BUILD" --out "$OUT" --slot B`。このfixtureの上流は公開DNSではない。カーネルの比較にはchecker v0.6.17.1（`afc376f2a935994793343cfeb05953583cc30191`）、生成済みLinux設定と各スロットの製品cmdlineを使った。

## 測定と未確認項目

[CSV](2026-12-21-r08-dns-privileges.csv)に、試行の終了値と測定値を、未完了の試行と区別して記録する。旧試験は `/proc/*/status` を1回だけ走査していた。新しい試験は起動用PIDファイルから監視親を探し、その直下のUnboundの起動時刻を `status` と `limits` の採取前後で照合する。PID交代や消失で採取できなければ再試行し、uptimeと各PIDを残す。この手順を実際に通った記録と、PID交代を模したホスト試験を区別する。

公開名の正当な応答が `rcode=2` になる[従来の問題](2026-12-20-t57-stage4-dns-sysctl.md)は、Unboundの採取失敗とは別件である。壊れたDNSSEC名に対する期待どおりの `rcode=2` とも区別する。実機のネットワーク、コンソール表示、物理SDの内部書き込みは未確認。

### 公開DNS試験とPIDの採取

候補Aでは、起動後1191.38秒の走査で監視親494の子PID 654を列挙したが、採取は成立しなかった。1192.06秒に再試行し、1194.33秒の走査で子PID 678、1195.73秒に開始tick 119146と資格情報を採取した。Unboundのログにも654から678への交代がある。基準Aは1209.52秒の初回走査で監視親491の子PID 672を列挙し、1210.80秒に開始tick 120899と資格情報を採取した。

候補の監視親の許可・有効・boundingは `0x15e0`、継承・ambientは0、NNPは1。基準はそれぞれ `0x1ffffffffff`、0、0。Unboundは両方ともUID/GID 205、補助グループなし、capabilityの5集合は `0x400`、NNPは1。`Seccomp` は監視親とUnboundとも0。RSSは候補の監視親7520 KiB、Unbound 11012 KiB、基準では7364 KiBと8524 KiBだった。

両方とも採取を通過し、最初のloopback IPv4問い合わせ `cloudflare.com` で `rcode=2 ad=0 answers=0` を返した。基準・候補の全体終了値はともに1、所要時間は1248秒と1225秒。同じ失敗を基準でも観測したため、この公開名の応答は候補固有の退行としない。公開DNSのIPv6とDNS信頼点の再起動確認には進んでいない。

### 全profileのローカルDoT対照

fixtureでは `quad9-853`、`quad9-8853`、`cloudflare-853` の各profileで応答を確認した。Bでは既存の `failover.py` を使い、Aでは同じ試験器の `query_cache` を次のように置き換えた。

```sh
for loopback in 127.0.0.1 ::1; do
    /run/dns-query "$loopback" cache.example.org > /run/cache-result
    cat /run/cache-result
    grep -q 'rcode=0 .*answers=1' /run/cache-result
    printf 'DNS_PROFILE_QUERY profile=%s loopback=%s result=ok\n' \
        "$(sed -n 's/^profile=//p' /run/msd-dns/status)" "$loopback"
done
```

Aの3 profileすべてでIPv4/IPv6のloopback応答が得られた。Bのfixtureで問い合わせたアドレスはIPv4 loopbackだけ。両方で3つのfixture宛てに問い合わせが届き、初回起動を含む試験の終了値はA/Bとも0、1388秒と1575秒。採取したプローブはUID/GID 205、補助グループなし、5つのcapability集合は0、NNPは1。試験中のSDカウンターは変わらず、USBネットワークに平文の53番宛てパケットはなかった。fixtureの上流はIPv4のローカルサーバーであり、公開DoTや上流IPv6の成功を示すものではない。DNSを有効にしたままのシステム再起動後の問い合わせも未確認。

### ホスト試験とカーネル設定

開発用イメージ内の `tests/msd-dns/run.sh` は37件とfixtureの10件が成功した。`tests/msd-network/run.sh` は候補と基準main（`bdad4c4eb6ba0fba51662227232db65d7e9ec2a3`）で各123件中2件が失敗した。失敗は `test_wired_ready_and_loss_keep_both_children_and_firewall_gate` と `test_wired_ready_at_start_still_launches_wifi`。両方とも有線インターフェースのindexの検査で、候補固有の失敗とは判定しない。

カーネル強化ゲートはA/Bとも186件合格、固定基準と同じ85件が不合格で、ゲート終了値は0。cmdlineを渡さなかった先行試行では42件分の検査が欠け、終了値1だった。

### アイドル時のSD書き込み

認証済み管理コンソールから `sync` を行い、5秒待って `/sys/class/block/mmcblk0/stat` の第7列を読み、60秒後の増分を求めた。増分はA/Bとも0セクター。直後に `/data` へ64 KiBをdirect I/Oで書き、削除して同期すると、両方とも904セクター（462,848バイト）増えた。A/Bの試験器終了値は0、初回起動を含む所要時間は870秒と880秒。この試験は外部ネットワークを接続しておらず、DoT通信中の書き込みの値ではない。

### 隔離の対照と回復

試験用の `/run/dns-controls` で、同じUID/GID 205の制限あり・なしを比較した。制限ありでは許可したファイルの読み取りは成功し、一覧、既知名の読み取り、切り詰め、新規作成、rename、linkはいずれも `EACCES`（13）。制限なしの6操作はすべて成功した。この対照は製品と同じLandlock処理を代表ルールで呼ぶ試験であり、Unbound本体に操作を行わせたものではない。試験器は終了値0、873秒。

Landlockをカーネル引数 `lsm=capability,yama,bpf` で外したAでは、認証済み管理コンソールが使えた。近似時刻の準備後、ランチャーのログに `DNS isolation failed / DNSを隔離できません: Operation not supported` が出た。直後の `pidof unbound` に出力はなかった。試験器は終了値0、882秒。先行した二つの対照は管理コマンドの登録漏れで起動前に終了値1だった。

通常のカーネル設定では、`board/cardputerzero/qemu/boot-test.py --recovery-reset` の初回設定、資格情報回復、回復後の再起動はA/Bとも終了値0。回復後は旧パスワードを拒否し、新パスワードと `sudo` を確認した。回復後の再起動はAが90秒、Bが91秒。Landlock無効時に資格情報回復を再実行した結果ではない。

### 証拠の照合

生ログ、pcap、終了値、試験器の83ファイルを `sha256sum -c` で照合した。台帳自体のSHA-256は `24b79ed2f0f0e3d2e02baeeb93b2f1161577c0bf829d479b474bca9ee5965ee6`。
