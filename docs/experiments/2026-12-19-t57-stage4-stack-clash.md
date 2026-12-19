# task 57: 製品ヘルパー2本のスタック探査

- 状態: 採用・実機未確認
- 日付: 2026-12-19
- 関連: [段階4の基準](2026-12-19-t57-stage4-baseline.md)、[部品監査の残件](../research/component-options/audit-gaps.md)

## 目的と判定

`msd-dns-anchor` の `parse` と `msd-data-boot` の `msd_boot_classify` は、
基準の機械語でそれぞれ73,728、65,536バイトのスタックフレームを一度に確保する。
この2本だけに `-fstack-clash-protection --param=stack-clash-protection-guard-size=12` を指定し、
製品カーネルの4 KiBページごとにスタックを探査する。共通フラグや回復経路は変えない。

| 指定 | 固定ツールチェーンでの確認 | 判断 |
|---|---|---|
| 指定なし | 基準の対象関数にページ単位の探査なし | 比較元として残す |
| `-fstack-clash-protection` のみ | GCC 15.3.0のAArch64試験コードで64 KiB間隔 | 製品のページサイズと異なるため見送り |
| 上記と `--param=stack-clash-protection-guard-size=12` | 試験コードで4 KiB間隔 | 対象2本で検証 |
| さらに `--param=stack-clash-protection-probe-interval=12` | 試験コードでは上の組と同じ機械語 | 追加指定しない |

候補のビルド完了前に、以下の判定条件を定めた。

- 構築終了値0。対象の実コンパイルに両フラグがあり、両関数の機械語に4,096バイトごとの探査がある。構築時と配布時のコードが一致する。
- 製品rootfsの採否表との照合で欠落・追加・重複・不一致が各0件。既存のPIE、NX、RELRO、NOWを維持し、SDK 3例外が増えない。カーネル強化チェックはA/Bとも回帰0件。対象ホスト試験は終了0。
- QEMUでA/B各1回、初期設定、パスワード変更、旧パスワードの拒否、新パスワードでのログイン、認証付きsudo、回復と再起動を確認する。DNSも両スロットで有効・無効なcheckpoint、更新経路、再起動時の採用を確認する。試験用のRAUC代替は実更新の成功には数えない。
- 製品イメージの複製で120秒のアイドル5区間とRAM対照の書き込みは各0セクター。乱数1 MiBのSD対照は全体とデータ区画で各2,048セクター以上。入力イメージのSHA-256は不変。
- 構築・機能確認の回数では起動速度やRTレイテンシーの優劣・同等性を判定しない。

## 条件と手順

| 項目 | 値 |
|---|---|
| 比較元 | `08c3ac3fc3bb592491539db86e412d47f1ff6c28` |
| 候補 | `696c8a846535e1872455b7e2398cf0c255a0edb3` にレシピ2件の差分を適用。差分のSHA-256: `cef65abd3802a5feda3f3c4bcd4b1ff7a228b3359acdf34ae13f3ef9ba1b9ea9`。配布物の `BUILD_ID` は同コミットに `-dirty` を付けた値 |
| ホスト / OCI | Ubuntu 26.04.1 LTS、Linux 7.0.0-48-generic、x86_64 / Debian GNU/Linux 13、`ghcr.io/uist1idrju3i/msd-dev@sha256:df5a1a652cc43d68ac91d7632c59e83baf1155d3c694c89b46a9b6d365670ea2` |
| ビルド | Buildroot 2026.11 (`fdd5941e9753447802dc5fdcd67da3fc31f86659`)、Bootlin AArch64/glibc stable 2026.08-1、GCC 15.3.0、Linux 6.18.64-v8 PREEMPT_RT |
| QEMU | 11.1.3、`23cbc528607cf91c6344408b0b51611f6e6494697667fa371256cc82c875647f`、raspi3ap、512 MiB、icountなし |
| 静的検査 | GNU readelf 2.46、kernel-hardening-checker v0.6.17.1 (`afc376f2a935994793343cfeb05953583cc30191`) |
| 出力とキャッシュ | `O=output/stage4-stack-clash` は新規。共有ダウンロードとccache 4.14.3を再利用。候補の開始時にhit/missを採っていないため構築時間の比較には使わない |

[基準と同じ構築手順](2026-12-19-t57-stage4-baseline.md#手順)で、出力先を
`output/stage4-stack-clash` に替え、`make -j6 V=1` の出力から対象2本の引数を採取した。
シンボルのある構築バイナリーを `aarch64-linux-objdump -d --disassemble=<関数名>` で確認し、
`aarch64-linux-objcopy --dump-section .text=<出力ファイル>` でstrip済みtargetと照合した。
さらにtargetと製品SquashFS内のファイルを `cmp` で照合した。

~~~sh
o="$PWD/output/stage4-stack-clash"
tests/msd-dns/run.sh
tests/msd-data-unlock/run.sh
for slot in a b; do
  kernel-hardening-checker -c "$o/build/linux-custom/.config" \
    -l "board/cardputerzero/cmdline_rootfs_${slot}.txt" -m json > "kernel-hardening-${slot}.json"
done
python3 .github/scripts/check-kernel-hardening.py .github/kernel-hardening-baseline.json \
  kernel-hardening-a.json kernel-hardening-b.json
~~~

認証と書き込みには[基準と同じ手順](2026-12-19-t57-stage4-baseline.md#手順)を使う。
DNSは `python3 tests/msd-dns/anchor_qemu.py --build "$o" --out <新規出力先> --slot A --fixture --checkpoint-reboot` を
A/Bで実行する。カーネルの実行時検査は `python3 tests/kernel-hardening/qemu.py --build "$o" --out <新規出力先> --slot A` をA/Bで実行する。

## 静的検査とホスト試験の結果

| 生成物 | バイト | SHA-256 |
|---|---:|---|
| `sdcard.img` | 1,241,513,984 | `857f1c6569dddb2322aa58fe933c56901b3f65eb3a3ba3c8c6801d6cbfcd8022` |
| `rootfs.squashfs` | 26,845,184 | `f372473aede9d005da2d074a51af27ba1ed3c4d30f97cdf04132ec822bdb267a` |
| `Image` | 19,257,856 | `aa38088c4fb39d15aeaed68fa63d78f462d71df668da73d4590a61d4b613add6` |
| `kernel8.img` | 8,091,378 | `7e75aaa8e477a0b66a350ef5948ef629e9666113e68837ff0453dfe081fd7f53` |
| `msd-update.raucb` | 36,233,938 | `5942a271c9a8c79345d66bdc8ad3982e37644e5d476b07f3b0c3c9b6fbd7ba02` |

両対象の実コンパイルに2つのフラグがあった。候補の両関数には4,096バイトの減算と
スタック上へのストアを繰り返すループがある。各ビルドで構築時とtargetの `.text` が一致し、
候補のtargetとSquashFSも一致した。strip後のファイルサイズは基準と同じで、順に18,208、30,824バイト。

| 配布バイナリー | 基準SHA-256 | 候補SHA-256 |
|---|---|---|
| `msd-dns-anchor` | `ec5e2cd4114ebf805a796de687b32138e8b2111aa7e4e6eba23fb23458cec309` | `ff57b2611bc2c7658559d8a107813d1494246752e1395dabe3f01d38b78f05c6` |
| `msd-data-boot` | `e86f48e12fce19e42a44e077c5ebcb15eda4112cf5a95404b19f0519ac2b7258` | `000850ec811b6b4ba446ac53e9e79e48a72b676d1cbb6b51c328d1a3792a1ed2` |

製品rootfsは2,249件で `missing=0 extra=0 duplicate=0 invalid=0`。
通常ELF 201件のパスとPIE、NX、RELRO、NOW、SSP・FORTIFYの動的参照は基準と一致した。
候補のELF台帳のSHA-256は `f33e8d2bff331e758e45a9abd2772a63cc10e376214bc594e72a64c271f289b2`。
ハッシュが異なるELFは59件。そのうち41件のセクション内容の差は `.dynamic` と `.dynstr` のみだった。
`findmnt` と `sudo` では、配布時に残る文字列の詰め物の長さが1バイト異なり、実効RUNPATHは不変だった。
BusyBoxとlibcryptoは出力内の構築時刻が異なる。カーネルの最終 `.config` は同一だが、
`Image` には別の構築ホスト名と時刻が入っている。残る差の原因は切り分けていないため、
全生成物の差をフラグに帰属させない。

カーネル強化チェックはA/Bとも186 OK、85 FAILで回帰0件。両報告のSHA-256は
`06edabf1d0b949bd01b638f6a531535791f5544f09e302437f2daee4b18b3ca9`。
DNSのホスト試験は34件と10件、データ解錠は15件、17件、5件で終了0（17件の組では1件スキップ）。
構築時に読み取り専用のGit共通ディレクトリーで `index.lock` を作れない警告が出たが、構築は終了0だった。

## QEMUの途中結果

[測定値のCSV](2026-12-19-t57-stage4-stack-clash.csv)に生成物と起動の値を記録する。
Aスロットのパスワード変更は終了0（初回463秒、再起動74秒）。
旧パスワードが拒否され、新パスワードでログインと認証付きsudoができた。
Aスロットの回復試験も終了0（初回440秒、回復88秒、再起動73秒）。
Bスロットのパスワード変更は終了0（初回455秒、再起動64秒）。
Bスロットの回復試験も終了0（初回447秒、回復86秒、再起動62秒）。
両スロットの回復後の再起動で旧パスワードの拒否、新パスワードでのログインとsudoを確認した。
基準と候補で負荷や時間のばらつきを揃えた性能試験ではない。

DNSの候補A試行は579秒で終了1。試験器がゲストにファイルを送る処理で
`/bin/sh: line 0: gzip: not found` が出て、照会用バイナリー、試験用CA証明書、試験用ランチャーの
SHA-256照合が失敗した。送信処理がそこで停止しなかったため、
起動待ちの `DNS_FAILURE phase=unbound-start status=1` まで進んだ。
基準Aでも同じ三つの転送で `gzip: not found` と照合失敗が出て、
`DNS_FAILURE phase=unbound-start status=1` で543秒で終了1だった。
段階3（`dc57fe80`）で製品のBusyBoxから `gzip` などを外した一方で、
試験器はゲストでの展開に `gzip -dc` を使い続けていた。基準・候補とも
`CONFIG_GZIP` と `CONFIG_GUNZIP` は無効で、どちらもanchorのcheckpoint処理には到達していない。
この失敗は段階3で生じた試験側の回帰であり、候補の回帰とは扱わない。
試験器は製品構成を変えずに、非圧縮のBase64転送とSHA-256照合に切り替えた。
修正前の候補BのDNSも同じ箇所で636秒、終了1だった。
カーネルの候補A実行時検査も、試験用バイナリーの送信で
`/bin/sh: line 1: gzip: not found` が出て451秒で終了1。静的なカーネルゲートの合格とは分けて扱う。

転送修正後のカーネル実行時検査では、基準A/Bは828秒・804秒、候補A/Bは841秒・818秒で、
各試行の終了値は0だった。候補Bの別試行（784秒）も終了0だった。
全試行で強化検査の完了、アイドル時の書き込み0、模擬電断での読み取り専用再マウントを確認した。

転送修正後、基準のDNS検査はA/Bとも試験ファイルのSHA-256が一致し、
Unboundが起動した。最初の `cloudflare.com` の照会が `rcode=2 ad=0 answers=0` を返し、
`DNS_FAILURE phase=acceptance status=1` で終了した（Aは1,159秒、Bは1,137秒）。
この時点ではcheckpointの検査に達していない。
基準A/Bを新しい出力先で再試行すると、初回試験877秒・867秒、再起動79秒・76秒で終了値0だった。
最初の照会が失敗した原因は特定していない。
候補A/Bは初回試験1,523秒・1,518秒、再起動77秒・80秒で終了値0だった。
更新操作時のcheckpoint保存、不正なcheckpointの拒否、再起動時の採用を確認した。
ローカルのDoT試験サーバーを用い、平文53番ポートのパケットは両スロットで0件だった。

候補イメージと候補bundleを `board/cardputerzero/tools/bench/rauc-writer-qemu.py --build "$o" --image "$o/images/sdcard.img" --bundle "$o/images/msd-update.raucb" --output-dir <新規出力先>`
に渡したローカル更新試験は終了0（`EXTERNAL_ACCEPTANCE=passed`）。
正常な更新と確定、中断後の旧スロットの起動、再適用と確定を確認した。
試験用seedのSquashFS生成では `Cannot stat sortlist entry` の警告が出た。
`acceptance.json` のSHA-256は `e0feddd3efc31f728fac54cd67f0bee3154dbc841adbff9b38d37b1f5742e6f1`。
HTTPS配信での更新や実機での電断試験ではない。

## SD書き込み

候補Aのイメージの複製で、120秒のアイドル5区間とRAM対照は
ディスク全体・全区画とも増分0セクターだった。乱数1 MiBのSD対照では
`mmcblk0` とデータ区画 `mmcblk0p7` が各4,232セクター、その他は0だった。
計測は終了0で、入力 `sdcard.img` のSHA-256は変わらなかった。
120サンプルの `raw.csv` のSHA-256は
`7745b30b3b81ebe37c783c99edbd951bb9e01d22817463096f0361a85821a9e9`、
`metadata.json` は `104d34bdfc237393297529345877d0dbcd968a72a20e21b48cadb7df98289038`。

## ログと未確認の点

候補の構築ログのSHA-256は `fd693094210bc85c9ea2c61e0a04e3cfb92578618d960df56b5cc585cd845c6c`。
対象ホスト試験ログは `90d318d5ff620052d6ddedfb53b8f363c038b6b300c31196a439bb626a351c3b`。
全試験後、基準・候補それぞれのBuildrootとカーネルの設定、SDイメージ、SquashFS、`Image`、
`kernel8.img`、DTBのSHA-256が試験前と一致した。候補の更新bundleも一致した。

配布コードの4 KiB探査、既存の保護、対象ホスト試験、基準・候補それぞれのQEMU A/B検査、
書き込み対照と入力照合が判定条件を満たしたため、製品ヘルパー2本に限って採用する。
DNSの初回試行と再試行は同時実行数が異なるため、所要時間の差は性能差と扱わない。
実機の周辺機器、SD内部の書き込み、物理電断とRTレイテンシーはこの試験の対象外。
