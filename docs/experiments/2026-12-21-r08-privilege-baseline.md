# Task 53 / R08: サービスと特権ヘルパーの実行時基準

- 状態: QEMU A/B の基準測定を完了。短命なヘルパーの一部は未採取。製品の設定・権限は変更しない。
- 関連: [権限の設計](../research/security/privileges.md)、[実験索引](2026-12-index.md)
- 終了値: [CSV](2026-12-21-r08-privilege-baseline.csv)

## 目的と判定条件

隔離を加える前に、製品が通常起動と回復で実際に使う権限・名前空間・FD を採取する。起動後に見えた過剰な権限を記録するが、必要性はこの測定だけで判定しない。

A/B それぞれで初回設定、通常再起動、回復による資格情報の再設定、再設定後の再起動を各1回通す。性能測定ではなく経路の確認なので反復は行わない。各起動で認証、sudo、データの健全性と終了を確認し、PID 1 の完全な採取を計測器の対照とする。パスと FD は用途の手掛かりであり、開いていないパスを含めた実効書き込み権限の一覧ではない。

PID と開始時刻が採取の前後で同じ場合だけ、状態を一つのプロセスに対応付ける。採れない PID、起動しないサービス、採取時点まで残らないヘルパーは区別し、台帳上の未採取として残す。QEMU の経路が成功しても、実機 Wi-Fi、電断、物理 SD、firmware tryboot は未確認とする。

## 条件

| 項目 | 値 |
|---|---|
| 基準のコミット | `ff7826c8377ea543f49bda8f8ac2c1e302ed1cfc` |
| 開発イメージ | `ghcr.io/uist1idrju3i/msd-dev@sha256:df5a1a652cc43d68ac91d7632c59e83baf1155d3c694c89b46a9b6d365670ea2` |
| 製品ビルド | `msd_cardputerzero_defconfig`、新規 `O=output/r08-baseline`。出力は空から作成し、ダウンロードと ccache は既存キャッシュを共有 |
| ソースの固定版 | Buildroot 2026.11 (`fdd5941e9753447802dc5fdcd67da3fc31f86659`)、dtoverlays `a3fd3e83c0247e16e194e7e40f7fc1f5be933dd4` |
| 実行環境 | 開発イメージ内の Debian 13.8 (x86_64)、QEMU 11.1.3、Bootlin 2026.08-1 の GCC 15.3.0、Linux 6.18.64-v8 |
| ゲスト | raspi3ap・512 MiB。USB Ethernet と IPv4/IPv6 の QEMU ユーザー網。外部へは接続しない。 |
| SD 写し | A と B は独立。スロット内の4起動は同じ写しを順に使う。 |

## 手順

固定した開発イメージ内で実行する。連結した作業ツリーでは、本体と Git の共通ディレクトリーを元と同じパスにマウントする。

```sh
make -C vendor/buildroot BR2_EXTERNAL="$PWD" O="$PWD/output/r08-baseline" msd_cardputerzero_defconfig
make -C output/r08-baseline host-ccache
make -C output/r08-baseline -j4 V=1
for slot in A B; do
    python3 board/cardputerzero/tools/bench/r08-privilege-qemu.py \
        --build output/r08-baseline --out "output/r08-capture-$slot" --slot "$slot"
done
```

ゲスト側の採取は [`r08-privilege-guest.sh`](../../board/cardputerzero/tools/bench/r08-privilege-guest.sh) を認証済みセッションから `/run` に送って行う。製品に試験コマンドを追加しない。シリアルログは既存の秘密保護を通し、環境変数、コマンドライン、資格情報、ファイルや通信の中身は採取しない。

通常起動のスナップショットは、初期化や認証の短命な処理を追跡しない。生成カーネル設定は `CONFIG_CONNECTOR=m` で、`CONNECTOR=y` を要求する `PROC_EVENTS` と `FTRACE` はともに無効。起動・回復のシリアル記録から操作の到達は確認できるが、終了した処理の PID・権限は復元できない。

RAUC は起動後の常駐サービスではないため、別の SD 写しで既存の [HTTPS fetch 子の試験](../../tests/rauc-buildroot/fetch-user-qemu.py) を使う。HTTPS に到達した親と子の資格情報と FD を採取する試験であり、更新全体の成功や slot の書き換えを判定するものではない。

```sh
for slot in A B; do
    python3 tests/rauc-buildroot/fetch-user-qemu.py \
        --build output/r08-baseline --out "output/r08-fetch-$slot" --slot "$slot"
done
```

## ビルド結果

新規ビルドは終了値0。採取器・文書の作業ツリー差分により製品の `BUILD_ID` には `-dirty` が付く。製品ソース、defconfig、パッチは変更していない。Git の共通ディレクトリーを読み取り専用にしたため Buildroot の版確認で `index.lock` を作れなかったが、ビルドは完了した。ビルドログの SHA-256 は `85a0215ca546986a4795bb2d43f357841d9fa09800a0487528c07efccf6ac15e`。

| 入力または生成物 | SHA-256 |
|---|---|
| QEMU バイナリー | `23cbc528607cf91c6344408b0b51611f6e6494697667fa371256cc82c875647f` |
| `sdcard.img` | `fc6ef5eb5d93d21aaf3d735195dceadb1e36cdcc8d412a12f0fb179df789875a` |
| `rootfs.squashfs` | `6fe0284d29304180fc8c1dfc82f2bb95e8be28b0691df49854bad49dd26cd0b8` |
| `msd-update.raucb` | `5226a8a9545f661a3f0988d195d9e261b56df2afd9d87483c6e61fa8b06901ae` |
| `Image` | `14b6abcd52508d53f99fb7a1dc980a224e4e1001b05d35ac15c68df9136292c5` |
| `bcm2710-rpi-cm0.dtb` | `f6c9ee59ccc5adb164ddba6508acc99e8038d2fe2017bd1f5fd5567af4999094` |
| Buildroot の生成設定 | `2ff11aabfc5ddc073737e18de851306e7338b14a73dd5d5bcc16f3d4a3561461` |
| Linux の生成設定 | `dd4a068173b9852f461bd9a60a7e60e53284534d463de57f5456b0fc7d76ed5d` |
| 採取時の QEMU 試験器 | `ae3b04652976079135b983bffaabe1c61378efa61b0665bb02c001e71db4a2b3` |
| 採取時のゲストスクリプト | `0c2dcc06ff0fa2886f4d32de8595713cc9dedf55bf4382aa1cfb2308d0f14cd8` |

A/B の生成カーネル設定と cmdline は、固定した検査器 v0.6.17.1 (`afc376f2a935994793343cfeb05953583cc30191`) で確認した。各186件 OK・85件 FAIL は、基準との差分を検査するゲートで終了値0だった。SquashFS の setuid は root 所有の `sudo` と `passwd` で、`/data` は root:root・0755。生成設定では Landlock、Yama、AppArmor、seccomp filter が有効だが、製品イメージに AppArmor の利用者空間パッケージは入らない。

この測定のシリアルログにある `/var/log` の所有者とモードは、リンク自体の値で、リンク先の値は未採取。測定後に採取器を修正し、各パスについてリンクをたどった値を別に記録するようにした。

## 失敗した試行

| 試行 | 結果 | ログの SHA-256 |
|---|---|---|
| build-01 | 終了値1。保存ログは終了値のみで、原因の特定には使えない | `850384e208a77c27f683a498179218699e6f06bd00784e52617271f2637390fc` |
| build-02 | dtoverlays が未初期化。製品イメージの生成前に停止 | `ab00128361e60b06ce460854842481c78bb1abda9e3f700f942f211ab1d55bfb` |
| control-01 | コンテナから証拠ディレクトリーを作れず、起動前に停止 | `3946a77a53881fab33269e1464498d58c770dac72b34117e4a2fff4dba23fc7c` |
| control-02 | 採取スクリプトの参照先が一階層上を指し、起動前に停止 | `7b7f23af1a312d52b932de7d8df7e9576de20239d342dbf5c871fe3a43f32730` |
| control-03 | 旧製品で初回認証と採取を実行。カーネルが空の `/proc/PID/cgroup` を返し、集計器が欠損と誤判定したため終了値1 | `d8bf9fcc6e4200592900b5f46a6c6683bee7dfe538c922bafbb7deeab2173abc` |

## 計測器の対照

旧製品を使った `control-04` では、初回設定、通常再起動、回復、回復後の再起動の順に各1回を実行し、4回とも終了値0。回復では再設定の入力が2回あり、回復後は初回設定に戻らず旧パスワードを拒否した。この試行は計測器の確認に限り、今回の製品結果には含めない。実行ログの SHA-256 は `53ffbd0be628c0396205b6a614faf8dfd4bc664f978fcd345a86324c0f15b95d`。

ホスト試験では、開始・終了のマーカーがそろっていない採取と、PID 1 のマウント名前空間を欠いた採取を却下する。空の cgroup と、別のネットワーク名前空間にある同じ inode 番号を含むソケット表を使い、誤って欠損にしたり別のソケットに結び付けたりしないことも確認する。

## 短時間で終了する経路

次の表は呼び出し元の照合であり、各コマンドの実効権限を採取した結果ではない。

| 呼び出し元 | 役割と未採取の範囲 |
|---|---|
| `S02a-msd-early-io`、`S02msd-data`、`S03msd-etc-overlay`、`S04msd-auth` | 入出力の初期化、データ区画の準備・解錠、RAM overlay、認証の初期化。初回・通常・回復で使うヘルパーの PID と状態は未採取。 |
| `S02sysctl`、`S04msd-keymap`、`S05msd-ash-history`、`S11modules`、`S35nftables`、`S40network` | カーネル・コンソール・履歴・モジュール・パケットフィルター・ネットワークの初期設定。終了した子の FD と状態は未採取。 |
| `S97msd-hwinfo`、`S98msd-ready`、`S99msd-health`、`S99msd-zram` | 診断、起動通知、スロットの確定、zram。起動・更新時に動く子の状態は未採取。 |
| `mdev` のフック、`msd-syncfs` | デバイスの準備、キーボード、電断通知と同期。実機のイベントと、イベントに応じて起動する子は未測定。 |
| `msd-rauc-update`、`rauc-*` ヘルパー | ローカル更新、非稼働スロットへの書き込み、読み戻し、起動状態の回復。HTTPS の親子とは別で、各操作中の PID と状態は未採取。 |
| `login`、`sudo`、`passwd` | 認証とパスワード設定。採取を実行する sudo を除き、短時間で終了した過程の状態は未採取。 |

## 起動後の実効権限

以下は A の初回設定直後に採った値。capability は16進数、`NNP / Seccomp / filter` の最後はフィルター数。採取を実行した sudo と root shell は観測用で、常駐サービスの数には含めない。

| プロセス | 実効 UID:GID、補助グループ | Inh / Prm / Eff / Bnd / Amb | NNP / Seccomp / filter | 主な FD・ソケット |
|---|---|---|---|---|
| init、syslogd、klogd、mdev | 0:0、なし | `0 / 1ffffffffff / 1ffffffffff / 1ffffffffff / 0` | `0 / 0 / 0` | init はコンソール、ログ処理は UNIX、mdev は netlink |
| firewall monitor、network guard 2本、msd-wifi | 0:0、なし | `0 / 1ffffffffff / 1ffffffffff / 1ffffffffff / 0` | `0 / 0 / 0` | `/run/msd-network` のロックと UNIX、monitor は netlink も保持 |
| wpa_supplicant | 202:202、なし | `3000 / 3000 / 3000 / 3000 / 3000` | `1 / 2 / 1` | `/run/msd-network/wifi.log`、UNIX、netlink |
| dhcpcd の非特権プロセス4本 | 203:203、203 | `0 / 0 / 0 / 434c0 / 0` | `1 / 2 / 2` | `/run/msd-network/dhcpcd.log`、UNIX、netlink、UDP/UDP6、raw6、packet |
| dhcpcd の特権 proxy | 0:0、なし | `0 / 434c0 / 434c0 / 434c0 / 0` | `1 / 2 / 1` | 同じ RAM ログ、UNIX、netlink、raw/raw6 |
| 時刻監視 | 0:0、なし | `0 / 20015c0 / 20015c0 / 20015c0 / 0` | `1 / 0 / 0` | `/run/msd-time/launcher.log` とロック、ソケット FD なし |
| DNS 監視 | 0:0、なし | `0 / 1ffffffffff / 1ffffffffff / 1ffffffffff / 0` | `0 / 0 / 0` | `/run/msd-dns/launcher.log` とロック、ソケット FD なし |
| ログイン後の shell | 1000:1000、101・1000 | `0 / 0 / 0 / 1ffffffffff / 0` | `0 / 0 / 0` | コンソール |
| 採取用 sudo 2本と shell | 0:0、0・10 | `0 / 1ffffffffff / 1ffffffffff / 1ffffffffff / 0` | `0 / 0 / 0` | コンソール、UNIX、疑似端末。sudo の実 UID は1000 |

採取時には時計が未設定で、試験網は外部への通信を禁止している。ntpd と Unbound はこの採取に含まれず、両子の権限は[既存の時刻・DNS 試験](2026-12-20-t57-stage4-daemons.md)と区別する。watchdog は通常の QEMU 起動引数でドライバーを無効にしているため、この条件で常駐プロセスに入らない。通常起動後に getty と login は利用者の shell に替わっている。

観測した `/data` は root:root・0755、btrfs の `noatime,nodev,nosuid,compress=zstd:3`。書き込み用に開いているログ FD は RAM 上のもので、開いていないパスへの権限までは示さない。カーネルが初期化した LSM は `capability,landlock,yama,apparmor`、Yama の `ptrace_scope` は1。LSM の初期化はサービスに規則が適用された証拠ではない。

### スロット A

4回とも認証と採取を終え、QMP で停止した。回復では資格情報の設定を2回行い、回復後の再起動では再設定なしで新パスワードを使い、旧パスワードは拒否された。各回とも利用者空間の20プロセスを採取し、列挙した PID の欠損は0。ソケット FD 59個のうち3個はソケット表に対応せず、採取用 shell の一時 FD 1個でフラグを取得できなかった。PID 欠損0は全サービスの採取を意味しない。

| 起動 | 終了値 | シリアルログの SHA-256 | 採取 JSON の SHA-256 |
|---|---:|---|---|
| 初回設定 | 0 | `5c5375bd539fca3a1988a8da5beb955554d5069fccedea915b57982224313f84` | `38ac06406fc4de47e8b8ee978784fd8b398dc1b25af8981921e116ee9c6bfc67` |
| 通常再起動 | 0 | `91bca2a0f27dc9abb3eaebc5bb869c6e0564b1db39034c49d12099743256c37f` | `fa87fb81341907a4e6e57b10c4b74ffee0ac98b7da958c6ec4cad619814de76a` |
| 回復 | 0 | `456079726c09ffe0b49c42f00e78e6bc5b33cbeb2cd06d5aac886f5a5626f807` | `d7475509810e99eab61357aeec62d7758005d7df82c552e286c61ef5192595ec` |
| 回復後の再起動 | 0 | `00b898f172d673e679ba1d66b1e9420b2a1c08e4ad64037613622af9867dc389` | `8e7d01500a2dffb27db6759cac68eb181ad8f6516866e31e12fc6b00f968aee1` |

起動ログが示す QEMU とカーネルの SHA-256 はビルド結果と一致し、QEMU 用に変更した DTB は4回とも `f74c77dd83941a1f15e0fbb62d943b14e508942bc6c0eba7b2fd632c3b56798f`。SD 写しの起動時ハッシュは各ログに残る。

### スロット B

A と同じく4回とも認証と採取に成功し、回復後の再起動では旧パスワードを拒否した。採取したプロセス数は各20。初回では PID 46 の開始時刻を読めず1件の欠損とした。他の3回は列挙した PID の欠損0。ソケット FD とフラグの欠損数は A と同じ。

| 起動 | 終了値 | シリアルログの SHA-256 | 採取 JSON の SHA-256 |
|---|---:|---|---|
| 初回設定 | 0 | `9167b22b1c81169ddf4eaf4bc63c5222b864f8af4625ecafa4be147cfa6bbd50` | `29839e90767abd1cbfadafb2e68159d31d6991624c67f103f40c63def16d4f81` |
| 通常再起動 | 0 | `5e01017802c9a932818be6ef55cfeb9f7202138cfed0a76ca2bc6631bbdcce9a` | `d850b450ddcec6c63aae1390b124291ef19ba9bf9f0d1be05838b4428438444b` |
| 回復 | 0 | `c758bdaa12ed6bba2f0558ad64c96f40a6f8b061437f68b18a740b1dd19a3681` | `d7efe1975f0f9281237fe27634a3d3acd6b484511fbdb79048abb1791d549c39` |
| 回復後の再起動 | 0 | `df6e09221833baf1b549901583c17d04becb52de5a7fbfd189fcefb30082842d` | `f10dc8b0625538ae54ce06ce12df1413a6062852bc9613e945b975e4b17f5fc3` |

B の QEMU 用 DTB の SHA-256 は4回とも `403c5f4bbc42d3269e25ad9d81e3d880551a4b2334a9195bb51da8cd3dc22979`。QEMU とカーネルは A と同じ。全8回で、採取できたプロセスの実行ファイル・資格情報・capability・NNP・seccomp は一致し、マウントとネットワークの名前空間は各回ともそれぞれ1種類だった。

### HTTPS fetch 子

A/B の初回設定と再起動では、同じ UID/GID 201 の試験プロセスが `/data` を一覧できた。一方、試験で列挙した私有パスとブロックデバイスは開けなかった。一覧取得を再現したのは試験プロセスであり、RAUC の子自身ではない。

HTTPS リクエストはローカルの試験サーバーで確認した。実際の `rauc-nbd` は UID/GID 201、補助グループ201。capability は `Inh / Prm / Eff / Bnd / Amb = 0 / 0 / 0 / 1ffffffffff / 0`、`NNP / Seccomp / filter = 1 / 0 / 0` だった。親は UID/GID 0、補助グループ0・10、`0 / 1ffffffffff / 1ffffffffff / 1ffffffffff / 0`、`0 / 0 / 0`。子の FD は `/dev/null`、RAM ログ、ソケット2個、eventfd 2個で、ブロックデバイスの FD はなかった。この試験では親の FD と、親子の名前空間は未採取。

| スロットと起動 | 終了値 | シリアルログの SHA-256 |
|---|---:|---|
| A 初回設定 | 0 | `2c2682221668211c152de2a8152cf8fb8931e423ed63d70c3086e3c331ad27d3` |
| A 通常再起動 | 0 | `274ec8d4f1b27fcc14311f856949f0695fbe676d5ecad8acfeec533d4ad01212` |
| B 初回設定 | 0 | `2f03e38deb51355e2f57593111b82eb51929f0d22762023e2b2562bf909d13ac` |
| B 通常再起動 | 0 | `538e057eb59f02644148f9435e9675f25e3475ebb85fa541d59c68b158aa8919` |

計測後の入力ハッシュ照合は終了値0。SD の写しを除く生ログ、集計結果、終了値など76ファイルの `SHA256SUMS` は照合済みで、一覧自体の SHA-256 は `56b13350f24bb199ab73a2568c4d8e8eece463dd96bd48fbaf18ff47342f11be`。
