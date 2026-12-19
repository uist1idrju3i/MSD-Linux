# task 57: 段階4の基準採取

- 状態: 基準採取済み・実機未確認
- 日付: 2026-12-19
- 関連: [部品監査の計画と残件](../research/component-options/audit-gaps.md)、[段階3の動作確認](2026-12-18-t57-stage3-verification.md)

## 目的と判定

現在のmainを変更せずに製品イメージを構築し、段階4の比較に用いる。
実効引数と配布ELFを対応付ける。SSPやFORTIFYの参照がないだけでは、保護の不足とは判定しない。

- 製品ビルドとホスト試験は終了0。製品の `BUILD_ID` は基準のコミットと一致し、rootfsは採否表との差が0件。
- QEMUのA/B各スロットで初回設定、パスワード変更、旧パスワードの拒否、新パスワードでのログインと認証付きsudoを確認する。回復では再設定後も同じ認証条件を確認する。
- 製品の120秒アイドル5区間とRAM対照はSD書き込み増分0。SD対照は全体・データ区画とも2,048セクター以上。入力イメージのSHA-256は不変。
- カーネルのA/B報告は項目ごとに記録する。既知のFAILは安全性の証明ではない。

## 条件

| 項目 | 値 |
|---|---|
| MSD/Linux | `08c3ac3fc3bb592491539db86e412d47f1ff6c28` |
| Buildroot | 2026.11、`fdd5941e9753447802dc5fdcd67da3fc31f86659` |
| Linux | 6.18.64-v8、PREEMPT_RT、4 KiBページ |
| 交差ツールチェーン | Bootlin AArch64/glibc stable 2026.08-1、GCC 15.3.0 |
| ホスト | Ubuntu 26.04.1 LTS、Linux 7.0.0-48-generic、x86_64 |
| 開発用OCI | Debian GNU/Linux 13、`ghcr.io/uist1idrju3i/msd-dev@sha256:df5a1a652cc43d68ac91d7632c59e83baf1155d3c694c89b46a9b6d365670ea2` |
| QEMU | 11.1.3、`23cbc528607cf91c6344408b0b51611f6e6494697667fa371256cc82c875647f`、raspi3ap、512 MiB、icountなし |
| 静的確認 | GNU readelf 2.46、kernel-hardening-checker v0.6.17.1（`afc376f2a935994793343cfeb05953583cc30191`） |
| 出力と反復 | 通常と追跡のビルドは新規の別出力。構築と認証機能は各条件1回で確認し、性能比較には用いない |
| キャッシュ | 既存ダウンロードを再利用。通常構築はccache 4.14.3、追跡時は `CCACHE_DISABLE=1` |

## 手順

固定OCI内で作業ツリーをホストと同じ絶対位置にマウントし、Gitの共通ディレクトリーは読み取り専用にする。

~~~sh
export GIT_OPTIONAL_LOCKS=0 BR2_DL_DIR=/cache/dl BR2_CCACHE_DIR=/cache/ccache
o="$PWD/output/stage4-main-clean"
make -C vendor/buildroot BR2_EXTERNAL="$PWD" O="$o" msd_cardputerzero_defconfig
make -C "$o" host-ccache
make -C "$o" -j6 V=1
python3 .github/scripts/run-host-tests.py --jobs 2 --output-dir output/host-tests
~~~

実効引数の採取用に `O=output/stage4-main-trace` を用意する。
[段階2の再採取手順](2026-12-18-t57-effective-build.md#再採取)と同じstraceオプションで `make -j4` を追跡する。
`stage2_inventory.py` に実際の `--build-prefix` と `--initial-cwd` を指定し、`--summary` と `--detail` を保存する。
展開したSquashFSの通常ELFには `readelf -W -h -n -l -d --dyn-syms` を実行する。
symlinkと圧縮カーネルモジュールは別扱いとする。

~~~sh
for slot in a b; do
  kernel-hardening-checker -c "$o/build/linux-custom/.config" \
    -l "board/cardputerzero/cmdline_rootfs_${slot}.txt" -m json > "kernel-hardening-${slot}.json"
done
for entry in boot ab; do
  for scenario in password-change recovery-reset; do
    OUTPUT_DIR="$o" QEMU_LOG_DIR="$o/qemu-$entry-$scenario" QEMU_BOOT_TIMEOUT=1800 \
      "board/cardputerzero/qemu/test-$entry.sh" "--$scenario"
  done
done
~~~

書き込みには[段階3の製品用測定](2026-12-18-t57-stage3-verification.md)と同じ手順を使う。
`boot-test.py` の `supervise` に `login_mode="user"` を渡し、製品ディスクの写しで初回ログインする。
認証付きsudoで計測器の `guest.sh` の写しを実行し、`/sys/class/block/mmcblk0*/stat` の累積値を測る。
120秒のアイドル区間を5回、RAMに1 MiB、`/data` に乱数1 MiBを書き込む対照を各1回実行する。
対照の書き込みは `dd` の終了時に同期する。

## 結果

| 生成物 | バイト | SHA-256 |
|---|---:|---|
| `sdcard.img` | 1,241,513,984 | `e3b96aaf38b121fae3ed5735e367d07e2992863ca146ba6c8491d03197831037` |
| `rootfs.squashfs` | 26,845,184 | `bfb2048f9d24ca7d9bd85edd5959a63a8f4fb4dc45d71f82980cef62678b8e0b` |
| `Image` | 19,257,856 | `2169f6ef6fdd530fa8342bfd8b9fe516517aa32252f159911a21d85fbb488f6f` |
| `kernel8.img` | 8,091,346 | `9ff1a5733c755de2dcd46511e7b2555c4538ca44a3247d583f7fe6097bfdf590` |

通常ビルドは終了0、ホスト試験は19組成功。ccacheの累積カウンターの差は
21,180 cacheable calls、20,336 hits、844 misses。共有キャッシュなので、この試行だけのヒット率とはしない。
別に実行したホスト試験も、ネットワーク123件、DNS 34件と10件、ファイアウォール14件が成功した。
SquashFSは段階3と同じ容量だが、同じハッシュではない。採否表との照合は2,249パス、
`missing=0 extra=0 duplicate=0 invalid=0`。
選択の照合も同じく不一致0件（製品123、開発123、OCI APT 245、CI入口16）。

通常ELFは201件。実行形式119件はすべてPIE。DSOは82件で、インタープリターとSONAMEを両方持つlibc・libcap・libpsxを含む。
全201件で非実行 `GNU_STACK` と `GNU_RELRO` を確認した。NOWは198件。
SSPの動的参照は176件、FORTIFYの確認用シンボルへの動的参照は163件。
最終Buildroot構成ではSSP strong、FORTIFY 3、PIE、完全RELROが有効だった。
実効引数に見つかったMesonのFORTIFY解除とsudoのFORTIFY 2指定は構成試験
（`testfile.c`、`output.c`、`conftest.c`）であり、出荷物の不足には数えない。
この確認範囲では、次のSDK例外を除いて製品ルールを変更する根拠はなかった。
次の3件はSDKから導入され、strip前のtargetとSDK sysrootでハッシュが一致した。
パッケージのリンク引数はこの3件には作用しないため、SDKの入替えや再リンクはせず、既知の例外として残す。

| NOWなしのSDK DSO | strip前のSHA-256 |
|---|---|
| `lib/libatomic.so.1.2.0` | `7a51b7d9b4e498fc1aef2f2dd10c2fa8a573e884f10a93445a2017481a2e2c2f` |
| `lib/libgcc_s.so.1` | `83c00ac1ee9e77748d76cd0ab117ba5d770999bcc5e1b1c6a44b447d699bb920` |
| `usr/lib/libstdc++.so.6.0.34` | `7b8e23ef5266dd2f013181b5bb14605090c857b212d46e4d99b1927b917e62d6` |

カーネル報告はA/Bとも186 OK・85 FAIL、SHA-256は両方
`06edabf1d0b949bd01b638f6a531535791f5544f09e302437f2daee4b18b3ca9`。
sysctlは入力に含めていない。
Aスロットのパスワード変更は終了0（初回423秒、再起動55秒）。
Aスロットの回復試験は終了0（初回418秒、回復81秒、再起動57秒）。
回復時はパスワードの設定を求め、再起動後は旧パスワードを拒否した。
Bスロットのパスワード変更も終了0（初回415秒、再起動60秒）。旧パスワードの拒否、新パスワードでのログインと認証付きsudoを確認した。
Bスロットの回復試験も終了0（初回414秒、回復86秒、再起動59秒）。再起動後は旧パスワードを拒否し、新パスワードでのログインと認証付きsudoを確認した。
追跡ビルドと並行したため、起動時間の比較には使わない。

書き込み測定は終了0。120秒以上のアイドル5区間とRAM対照では、ディスク全体と全7区画で増分0セクターだった。SD対照では `mmcblk0` と `mmcblk0p7` が各4,232セクター、ほかは0だった。測定後も入力イメージのSHA-256は変わらなかった。

## 失敗した試行

最初のビルドはGitの参照先を解決できず、`M5STACK_CARDPUTERZERO_VERSION is empty` で中断した。
マウント位置と参照先をそろえ、別の出力に切り替えた。
読み取り専用のGit共通領域では `git update-index --refresh --unmerged` による `index.lock` 作成が引き続き拒否された。
通常ビルドはこの診断の後に終了0となり、`BUILD_ID` は基準と一致した。

## ログと未確認の点

通常ビルドログのSHA-256は `a5dcbc275cab1a888c0f07b74953a057280f3ed8170ff7bb5615cd111a02dcde`。
ELF表のSHA-256は `8c85b07a72a970ac802e44f75a9d4eda21d5614904f5f48a9bd25c472c8f73f9`。
[書き込みの生CSV](2026-12-19-t57-stage4-baseline.csv)のSHA-256は
`3b1fe703f85530540e02b20036babd9a8fd50bea013536944931cc52e52267ce`。
追跡ビルドは終了0。照合は30領域で `missing=0 extra=0 invalid=0`。
target ELFは1,233件（通常201件、モジュール1,032件）、host ELFは275件。
通常ビルドと追跡ビルドのSquashFS・Imageは同じ容量だが、同じバイト列ではない。
認証・書き込みの入力には追跡ビルドではなく、上表の通常ビルドのイメージを使った。

| 追跡の証拠 | SHA-256 |
|---|---|
| `exec.trace` | `19bf968557b499adaff574054db1db2506f06e5f59c3aa88f66aa33eda70d0a6` |
| `show-info.json` | `e8cb04d6076fb5744e26124a4787732f15c62420d12573ae8cebde553ed72a6f` |
| 要約JSON | `9b3323a58d4c50ffc337d1626c7609451e02eb3de4da12be39357852a20517e7` |
| 詳細JSON | `77583a7c6f7a9784f0cac0810433ab08d432f08e76de00e08dd7650002da6712` |
| `rootfs.squashfs` | `63d64e41503ba86e06602194379d4952c6b201dad28815b89c3257a44faa01e4` |
| `Image` | `109e3235ad55d695a6662500e8ecf6fb72ed4fd995541a6c8eebef0e6c1d855f` |

各試験の終了値と入力ハッシュを照合し、このイメージを比較の基準とする。
現行のHTTPS更新完了、性能差、BTI/PACの実機での強制はこの試行では確認していない。
QEMUは実機のRT遅延、SD内部の書き込み、ファームウェアのtrybootを検証しない。
