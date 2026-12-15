# P1段階3のWi-Fi保存

[実験の一覧へ戻る](README.md)

これは初期実装と試行01〜03の記録である。
その後の修正image、有線・故障・強制停止、socket競合の調査は[追加受入れ](2026-12-15-p1-wifi-persist-acceptance.md)を参照する。

## 目的と判定

利用者の明示操作でだけ1件保存し、再起動後の解錠とfirewall gateを経て接続する。
採用条件は、WPA2とSAEの保存・再起動・自動接続、確認拒否のwrite 0、
保存・削除のprogress終了後の全partitionのwrite増分0である。
同期後は40秒観測し、実SDのFTLや実電源断の保証とは区別する。
これは機能試験で、性能の比較ではないため各条件1回から始める。
強制停止、有線待機、gate障害も別条件として必要で、未実施のまま完了にしない。

## 条件

基準は`172d553558cf299f4851f5327d1007de16c721d5`に作業treeの変更を重ねたもの。
warmの`output-kernel-hardening-product`でmsd-network-reconfigureとimage生成を行った。
製品cross-buildではFORTIFYのwrite戻り値の警告を修正した。
buildには既存sort wrapperによる存在しないsort entryの警告がある。
環境の入口とwrapperを確認し、seedrng等はpost-buildが意図的に削除する項目だと照合した。
この作業では共有sort設定を変更していない。

QEMU前に全packageのlocal patchと.applied_patches_listを照合する。
既存のtest-only再利用accountとhwsim fixtureを使い、通常rootfsの写しへ
S44のAP起動とS46のcounter取得だけを追加する。製品へ試験hookを入れない。
鍵をargvへ渡さず、fixture helperとPTYで入力する。
保存fileは106 bytes、root:rootの0600であることを検査する。

```sh
docker/msd-dev python3 tests/msd-network/run.py
docker/msd-dev make -C output-kernel-hardening-product msd-network-reconfigure
docker/msd-dev make -C output-kernel-hardening-product -j2
docker/msd-dev output-kernel-hardening-product/host/bin/fakeroot -- \
  python3 tests/msd-network/persist_qemu.py \
  --build output-kernel-hardening-product --prepared output/p1-dhcp-fixture-02 \
  --seed output/p1-tcp-qemu-02/disk.img --out output/p1-persist-qemu-02
```

## 現時点の結果

QEMU試行03の前のhost77件は47.892秒で成功した。
所有者不正はcap-drop ALLの開発containerでchownできないため、fstatの障害注入で検査した。
初回host試験のPermissionErrorは隠さず、実所有者を変えた試験とは区別する。
file mode、schema、size、symlink、hardlink、親symlink、short write、EINTR、
ENOSPC、EIO、file/directory fsync、rename、syncfsを検査した。
確認中のgeneration競合、削除取消後のRAM消去、起動時の一時file保持も確認した。

QEMU 11.1.3、kernel 6.18.64-v8、Buildroot 2026.11、Bootlin GCC 15.3.0を使った。
開発containerから見たhost kernelはLinux 7.0.0-48-genericだった。

QEMU試行01はcap-drop ALLでunsquashfsの所有者復元に失敗し、起動前に停止した。
試行02はfakerootで写しの所有者を保持した。
WPA2の初回保存は成功し、拒否のwrite増分0、保存fileの権限、秘密監査を通過した。
保存後40秒のcounterはmmcblk0とp7が1552 sectorsのまま、その他のpartitionも0のままだった。
ただし試行02は既知writeの校正をしていないため、この値だけでwrite 0の受入れは確定しない。
再起動は失敗した。追加の診断で保存fileの権限・magic・長さを検査し、RAMへの読込みも確認した。
原因は、読込み前のpolicy照会がgenerationをcacheし、読込み後の照会が同じ値だと
resume設定の前に戻ることだった。保存file不在という仮説は診断で否定した。
有線readyで待つhost条件では後のgeneration変更で復帰するため、この不具合を捉えられなかった。
読込み後はcacheを無効にして再照会する修正と、generationが変わらない回帰試験を追加した。
修正だけを外した負の対照は、Readyへ進めず7.595秒で失敗した。
試行03では既知の4KiB writeとsyncfsでcounterの増加を検査してから再測定した。
WPA2とSAEの保存・再起動・解錠後の自動接続・明示削除はすべて成功した。
各条件のQEMUは正常終了し、processの取り残しとfallback signalはなかった。
保存拒否、削除拒否、loaderと自動接続、各操作後40秒のidleはwrite増分0だった。
起動の比較はS03と試験fixtureの準備・同期後からで、LUKS解錠やmount前後を含まない。

| 条件 | 操作開始前sector | 操作終了後sector | 操作窓の増分 | 続く40秒の増分 |
|---|---:|---:|---:|---:|
| WPA2保存 | 1480 | 2360 | 880 | 0 |
| WPA2削除 | 872 | 1344 | 472 | 0 |
| SAE保存 | 872 | 1480 | 608 | 0 |
| SAE削除 | 872 | 1344 | 472 | 0 |

単位はkernel block counterの512 bytes sector。mmcblk0とp7が同じ増分を示した。
p1〜p6は全区間で0であり、親deviceとpartitionの値を足して二重計上しない。
保存と削除の操作窓には確認入力も含むが、writerはprogress通知後にだけ起動する。
この4条件では操作後の増分を0にできたが、段階3全体の完了とは扱わない。

## 証拠

[証拠archive](2026-12-15-p1-wifi-persist-evidence.tar.gz)は53 files。
SHA-256は`a87799c400cfdf1dbbf27c19e0f7b47f94fe1ba8e557ed1c3ec2850bc389a115`。
各fileのhashと件数を元の入力に照合した。
製品source、試験source、cross-build、host、負の対照、失敗した再起動、診断、
成功した4起動のserial・guest・process記録とhash一覧を含む。
試行01のunsquashfs失敗は生logを保存できておらず、本文のエラー記録だけである。
失敗した試行02と成功した試行03の生logとは区別する。

## 最終の異常系修正

保存先の検査失敗の応答に、実際のRAM profileの有無を含めるよう修正した。
削除は親directoryを厳格に検査したうえで、内容が不正な保存fileもunlinkできるようにした。
保存fileがsymlinkの場合も参照先は消さず、固定名のlinkだけを消す。
保存失敗時のRAM維持と、削除失敗時のRAM消去、不正fileとsymlinkの削除をhostで追加検査した。
最終hostは79件が48.039秒で成功し、cross-buildとimage生成も終了0だった。

[異常系修正の証拠](2026-12-15-p1-wifi-persist-errors-evidence.tar.gz)は7 filesで、hashと件数を照合した。
SHA-256は`3de6e48517c2c5ae88b80d97d3183baae80babbafffb2c41a69537326d678172`。
QEMU試行03の製品sourceはcommit `6fb6ec4`と同じで、この異常系修正の前である。
最終修正後のQEMUは再実行していないため、保存・削除のQEMU結果を最終HEADの実測とは扱わない。

## 未確認

保存profileを使った有線ready起動・喪失後の接続とdisconnect後の非再接続、
firewall/monitorの障害、保存の各段階でのQEMU強制停止は未実施である。
有線優先とgateのhost回帰試験は通したが、この保存機能のQEMU受入れとは区別する。
非保存connect/retry/status/disconnect/forgetを個別に区切ったQEMUのwrite比較も未実施である。
表示の実画面確認、実SDのFTL、実機の電源断は未確認である。
