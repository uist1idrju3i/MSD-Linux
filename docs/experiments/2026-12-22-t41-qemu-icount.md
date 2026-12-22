# Task 41：QEMU 11.1.4のicount起動を再確認

## 比較条件

以前の比較では11.0.2で起動できた製品イメージを11.1.4で起動すると、最初の起動が600秒で終了した。今回は固定版11.1.3と11.1.4を比較し、両版に差があるかを先に確かめる。

製品イメージ、カーネル、DTB、開発用イメージのDockerfile、QEMUの4パッチと構築オプションをそろえる。同じホストで並列起動せず、公式の比較スクリプトと同じ `test-boot.sh` を使う。片方が失敗しても他方を測るため、各試行は個別に実行する。最初の起動と再起動の制限時間は変えない。

最初にA/Aを1組測り、続いてA/BとB/Aを各1組測る。各版の成否が2組とも分かれた場合に限り、原因の二分探索に進む。探索は90分で区切る。版を採用する条件は別にあり、再起動の所要時間が11.0.2の1.5倍以内であることを既存の比較手順で確かめる。

## 入力と再現方法

- 比較スクリプトの基準: `af9777300de3fe6fee559d53a2fd2a25737f5069`。
- ホスト: Ubuntu 26.04.1 LTS、Linux `7.0.0-48-generic`。QEMUは `raspi3ap`、512 MiB、`icount=shift=0,sleep=off`。
- 製品入力は[ネットワーク監査](2026-12-22-r08-network-daemons.md#再現方法)の既存ビルドを再利用した。比較中に製品を再構築せず、各試行で元のSDイメージを写し直す。
- SHA-256: `sdcard.img` は `6bbbd7b3f78867416a33c45426129a93f7600381e2f7b9a138c0b0c3b3f552f9`、`Image` は `b696eabbe2b006730de191437697fe8737f33ff220f32b21b82d7a0e3927b2d5`、`bcm2710-rpi-cm0.dtb` は `f6c9ee59ccc5adb164ddba6508acc99e8038d2fe2017bd1f5fd5567af4999094`。
- Aは[開発用調査ツールの追加時](2026-12-22-t71-dev-image-power-tools.md)に構築したamd64イメージ `sha256:e9e83fb90d733683977d40c048b28e7657e1785ad1b165eee4fa9d925db7d1f8`。QEMU 11.1.3の実行ファイルは `3431f7a87c8409ba069dbf304c4480cdd3538eb5c90029f0c83616750a719a68`。
- Bは同じDockerfileに `--build-arg QEMU_VERSION=11.1.4 --build-arg QEMU_SHA256=2ec793f6eb71425797906837e05f7539df2ba580810d5bcfcbb06f2dc9b07458` を渡して構築した。署名検証とビルドは終了値0。イメージは `sha256:024ff544a70e3412b5b3561b44f54ff0cea1b0cf9f0f45cf9e7ab8c0041e0635`、QEMU実行ファイルは `cb262965043ac21dc9869d821ad60c7cce37a856a26076ccc434ad19cf40e1b7`。

両イメージで、同じ製品の構築出力を `/product` に読み取り専用で割り当てる。試行ごとに空の出力先を割り当て、次を実行する。

```sh
OUTPUT_DIR=/product QEMU_LOG_DIR=/results \
  QEMU_ICOUNT=shift=0,sleep=off QEMU_MODULE_TEST='' \
  board/cardputerzero/qemu/test-boot.sh
```

### 計測準備の失敗

rootless Dockerでホストと同じ数値のUIDをコンテナに指定した2試行は、`/results` にシリアルログを書けず終了値1となった。両方の実行ログのSHA-256は `66eba84fdecd00746022dbef0be3afe305c19eb93bd277a3f8726b062b91d574`。起動の成否はこの2試行から判定しない。コンテナ内のUID 0がホスト側の実行者に対応し、出力先に書き込めることを確認した後、両版をUID 0で測り直す。

## 判定

11.1.3の4試行と11.1.4の2試行はすべて、最初の起動が600秒で時間切れになり、終了値124となった。全6試行で `SIGTERM` 後にQEMUを回収した。最後に採取した進捗は `/data` の空領域検査で、再起動には進んでいない。これはログの到達位置であり、遅延の原因を示すものではない。終了値、最後の進捗のバイト数、ログのSHA-256は[生データ](2026-12-22-t41-qemu-icount.csv)に示す。

固定版も同じ条件で時間切れになったため、11.1.4だけの回帰は確認できなかった。二分探索は行わず、11.0.2を基準とする1.5倍の採用判定も行っていない。固定版は11.1.3のままとする。この結果は既存の製品イメージを用いたQEMU試験に限り、実機やほかのイメージでの挙動は未確認。

## mainのCIと手動の採用判定

[mainのbuildジョブ](https://github.com/uist1idrju3i/MSD-Linux/actions/runs/50965581094/job/157341664358)は基準コミットで成功した。ログでは公開済みの開発用イメージ `ghcr.io/uist1idrju3i/msd-dev:inputs-af4f60bb74c42a39` を取得し、同じジョブで `msd_cardputerzero_defconfig` から製品を構築している。[buildワークフロー](../../.github/workflows/build.yml)はこの `output/images/` のSDイメージ、カーネル、DTBを使い、`docker/msd-dev board/cardputerzero/qemu/test-boot.sh` と `test-ab.sh` を実行する。ログ上の所要時間は、初回起動と再起動の順にAが184秒と15秒、Bが176秒と14秒だった。

CIは `QEMU_ICOUNT` を設定しない。[起動スクリプト](../../board/cardputerzero/qemu/run-qemu.sh)は値が空なら `-icount` を渡さない。既定は `raspi3ap`・512 MiBで、CIでは既定のモジュール検査も有効。buildジョブ全体は150分、[起動試験](../../board/cardputerzero/qemu/boot-test.py)のログイン待ちは既定600秒。今回の比較は同じ600秒の設定でも、`icount=shift=0,sleep=off`、モジュール検査なし、既存の別の製品イメージ、別ホストで実行した。CIの成功から、どの条件が時間差を生んだかは判断できない。

固定版の更新時に使う [compare-icount.sh](../../board/cardputerzero/tools/compare-icount.sh) はCIの定期検査ではなく手動の採用判定である。同じ製品入力を候補と基準に渡し、上記のicount設定とモジュール検査なしで初回起動と再起動を試す。既定は各1試行で、再起動の所要時間が基準の1.5倍以内なら合格する。初回起動で時間切れになると比は出ない。

[11月22日の更新記録](2026-11-22-deps-update.md)では、当時の製品イメージで11.1.3は再起動まで到達した。11.0.2との比較は19秒対91秒（4.79倍、不合格）、当時の固定版11.1.2との比較は90秒対98秒（1.09倍、合格）だった。[12月7日の比較](2026-12-07-dev-image-update.md)は別の製品イメージで11.0.2と11.1.4を測ったもので、11.1.3は測っていない。mainで確認できた現行の合格は通常起動のCIであり、11.1.3が現行の製品入力で手動の採用判定を通るかは未確認。
