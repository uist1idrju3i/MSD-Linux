# systemd Stage 1の権限制限と終了試験

- 状態: QEMUで確認済み、実機は未確認
- 基準: [Wave 3Bの実験構成](2026-12-26-systemd-stage1.md)、`0cbab2488c9ccf10a747ab416a708f6d6806904f`

## 目的と判定基準

追加した14サービスすべてが`systemd-analyze security`でMEDIUM以下になり、失敗unitが0件であることを確かめる。Aスロットは初回と再起動、Bスロットは初回設定済みのSDで起動し、ready表示の後に認証してログインする。unit構文、RAM journal、30秒間のSD書き込み、sysctl、firewallにもWave 3Bと同じ条件を課す。

Aの再起動後はゲストから通常の電源オフを要求し、カーネルの停止通知とQEMUの正常終了を確認する。BはGPIO6を切り替え、カーネルとユーザー空間の通知、`/data`の読み取り専用化と書き込み拒否、`/boot`同期警告0件を確認する。各条件は1回とし、速度の比較には使わない。

## 設定差と手順

`/data`、`/etc`、`/etc/shadow`のmountと電源断時の再mountは他サービスから見える必要がある。これを担うunitに、サービス固有のmount namespaceを作る設定は付けない。代わりにcapability、アドレスファミリーとsyscallを絞る。通常起動の疎通を、実機の初期化やRAUCの試し起動と同一には扱わない。

```sh
docker/msd-dev bash -c '
    set -euo pipefail
    export BR2_DL_DIR=/work/dl BR2_CCACHE_DIR=/work/.ccache CCACHE_MAXSIZE=3G
    grep -Fx BR2_INIT_SYSTEMD=y output-systemd/.config
    make -C output-systemd -j"$(nproc)"
    board/cardputerzero/check-image-layout.sh output-systemd/images/sdcard.img
'
docker/msd-dev python3 board/cardputerzero/tools/bench/systemd-stage1.py \
    --build output-systemd --out output/wave3c-evidence --wave3c
```

ホストはUbuntu 22.04.5 LTS（x86_64）、開発コンテナはDebian 13。QEMU 11.1.3（raspi3ap、512 MiB、icountなし）にシリアル接続した。Buildrootは`d315b345a1b68487e7ebac9fb7be0949d57ec327`、BootlinはGCC 16.2.0とLinuxヘッダー6.12、ゲストはLinux 6.18.70-v8とsystemd 262.2。構築済みの`output-systemd/`で増分ビルドし、再設定はしていない。初回起動の前にSDイメージを複製し、その写しを後続の起動で使った。

| 生成物・ツール | サイズ（B） | SHA-256 |
|---|---:|---|
| `rootfs.squashfs` | 59,133,952 | `3b5572ced27e99e4f7824cd725ff525e2b72089889f3a80bfb0cd0695f057ab6` |
| `Image` | 26,405,376 | `0e95872712f031c7b861e5794a0d582f8b6df37eead905a9ebfa5f8c2c7d4d54` |
| `sdcard.img`（複製前） | 1,241,513,984 | `419fd18ebf5530d57dca93366c2d19448ec2a57d39eafc6d28a7cdada953b0a4` |
| `qemu-system-aarch64` | - | `622c4b43e03ff872697be5fbde494420d0e088746281daa3d326107abe07bed4` |

## 失敗した試行

最初の増分ビルドと配置検査は136秒、終了コード0。最初のAの初回起動はreadyとログインまで進み、失敗unitは0、構文検査も成功した。ただし、試験で`/boot`のパスが存在しないことまで要求したため、測定コマンドが終了コード1で止まった。実験版のSquashFSには空の`/boot`がある。測定は`/boot`が未mountであることと、GPIO6試験の同期警告0件に分けた。イメージはこの修正では再構築せず、新しいSDの写しと出力先で再試行した。

第2試行はAの初回が368秒で合格した。再起動では通常の電源オフを要求できたが、systemdは`/zram0`のswap停止失敗を報告した。最終処理でswapは解除できたものの、カーネルは電源オフを実行できず停止し、QEMUは213秒で強制終了した。QEMUの起動スクリプトは既定で電源オフハンドラーも登録するBCM2835 watchdogドライバーを無効にする。このため、電源オフ試験に限り同ドライバーを有効にする。zramは初期化を従来のサービスに残し、swapの有効化と停止を正しいデバイス名を指定したsystemdのswap unitに任せる。

第3試行はAの初回が346秒で合格した。再起動ではzramの停止に成功し、カーネルが`reboot: Power down`を出してQEMUが終了コード0で終了した。ただし、systemdが`/etc/machine-id`のunmount失敗を報告したため、135秒で不合格とした。PID 1が元の`/etc`に置くbind mountは、製品の`/etc` overlayが上から覆う。systemd構成では、overlayに同じIDをRAM上の読み取り専用ファイルとして用意し、先に元のbind mountを解除する。BusyBox側の手順は変更しない。

第4試行は、増分ビルドが112秒、Aの初回が323秒、再起動と通常の電源オフが134秒で合格した。Bはready、ログイン、失敗unit 0件を確認したが、GPIO6を切り替えた直後に行ったrootの書き込み試験が成功し、112秒で不合格とした。ログでは、その時点で通知サービスは開始済みだが、再mountの完了は確認できない。試験では読み取り専用化を待ってからrootで書き込みを試す。

## 最終結果

同じ最終イメージの新しい写しで、A初回、A再起動、B通常起動の3条件に合格した。いずれもPID 1は`/usr/lib/systemd/systemd`。ready表示後にログインでき、失敗unitは0件、unitの構文検査、firewallの検査、zramの優先度100、製品sysctl 5項目の読み戻しに成功した。journalはtmpfsの`/run/log/journal`に2 MiB、上限16 MiB。30秒間のSD本体と全区画で、書き込み、discard、flushのカウンタ増分は0だった。

| 条件 | ホスト試験時間（秒） | systemd起動時間（秒） | 使用 / 利用可能RAM（MiB） | シリアルログのSHA-256 |
|---|---:|---:|---:|---|
| A初回 | 330 | 281.431 | 83 / 317 | `1506b45e4433aaa8535242645078b2540f2a751fecf828d2e0e74976dfe7ec39` |
| A再起動と電源オフ | 127 | 62.637 | 82 / 319 | `3841b385f7ff347b2e1075c08f176dbc638f734defc5c2945ea2a9ff3be93d15` |
| B通常起動とGPIO6 | 114 | 63.797 | 93 / 307 | `15e9726996943006af8db620aee34db0be0a681243ec6f3868792c6c72a08a1a` |

A再起動ではゲストが通常の電源オフを要求した。カーネルは`reboot: Power down`を出し、QEMUはQMP quitやホストからのシグナルなしで終了コード0で終了した。BではGPIO6通知を受けたサービスが`/data`を読み取り専用に再mountし、rootによる書き込みも拒否された。`/boot`のパス解決と同期の警告はともに0件だった。生の値は[結果CSV](2026-12-27-systemd-stage1-hardening.csv)に記録した。

## 権限評価

14サービスとも、Wave 3CのA初回、A再起動、B通常起動で同じ評価だった。UNSAFEは3件から0件になった。評価は設定の静的な指標であり、実機でのサンドボックス動作を保証しない。

| サービス | Wave 3B | Wave 3C |
|---|---|---|
| msd-auth | 9.1 UNSAFE | 4.2 OK |
| msd-data | 9.1 UNSAFE | 4.5 OK |
| msd-dns | 4.9 OK | 4.9 OK |
| msd-early-io | 6.9 MEDIUM | 3.2 OK |
| msd-etc | 7.2 MEDIUM | 4.2 OK |
| msd-firewall | 4.2 OK | 4.2 OK |
| msd-health | 9.1 UNSAFE | 3.0 OK |
| msd-history | 4.2 OK | 4.2 OK |
| msd-hwinfo | 4.1 OK | 4.1 OK |
| msd-network | 5.2 MEDIUM | 5.2 MEDIUM |
| msd-powerfail | 6.8 MEDIUM | 3.6 OK |
| msd-ready | 4.7 OK | 4.7 OK |
| msd-time | 5.0 MEDIUM | 5.0 MEDIUM |
| msd-zram | 6.9 MEDIUM | 2.5 OK |

## 未確認の範囲

systemd既定の`kernel.sysrq=16`では、モジュールが要求するSysRq-Uはカーネルに拒否される。この試験では、別経路であるudevと`msd-powerfail.service`による再mountを検証する。カーネル単独の再mountは合格として扱わない。

追加したunitはBPF依存の制限を使わない。上流journald unitのIP制限はWave 3Bと同様に適用されない。firewallの検査はこの制限の代わりにはならない。shutdown中のSD書き込み量は測定していない。

物理LCD、キーボード、I2C、実機watchdog、ファームウェアのtryboot、電源保持時間、SD内部の書き込み動作は未確認。通常起動の結果だけではRAUCの試し起動から確定やロールバックに進む経路も検証できない。
