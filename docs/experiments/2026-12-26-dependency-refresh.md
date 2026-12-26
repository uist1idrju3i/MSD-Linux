# Buildroot・カーネル・M5 overlayの保守更新

- 状態: 実施中
- 日付: 2026-12-26
- 担当: Devin
- 関連: [依存監査](../research/dependencies/dependency-refresh-20261226.md)

## 目的と仮説

Buildroot 2026.11.x、Raspberry Pi Linux 6.18系、M5 overlay、yomiyasuを、採用済み系列の最新固定点へ進める。製品の機能構成は変えず、Buildrootのhost-mtools修正とカーネル・ overlayの保守修正だけを取り込む。上流 `bcm2711_defconfig` に追加された `CONFIG_BATTERY_SBS=m` は、製品が使うM5電池モジュールと重複する汎用SBSドライバーなので、fragmentで無効に保つ。

## 採否の基準（結果を見る前に書く）

- 製品defconfigの生成と `make -C output -j$(nproc)` が終了値0で完了する。
- 生成したカーネル設定で `CONFIG_BATTERY_SBS` が無効であり、従来要求している必須機能が消えない。
- `make printvars` で、M5 overlayが `2803b5d01d2a4af4de9e78cd5baf2fb062f35609`、host-mtoolsが `4.0.50`、カーネルtarballが `ba32401d1a428be5a16e4900d03ec8334f8e5a42` を指す。
- `tests/check-kernel-fragment/run.sh`、`tests/rauc-update/run.sh`、`tests/rauc-backend/run.sh` が成功する。
- `make -C output legal-info` が終了値0で、対象のLinuxとM5のlicense hashについてERRORとhash欠落のWARNINGが増えない。
- QEMU 11.1.3でslot A・Bの初回起動、回復、再起動が終了値0。アイドル60秒の書き込み増分が0セクター。
- 上記を満たさない場合は原因を記録し、満たせない部分を未確認または不採用として報告する。

構築可否と起動確認なので各1回とし、所要時間は性能の結論に使わない。更新前の同一出力がVMに残っていないため、更新前の比較値は直近の[Buildroot・Unbound更新](2026-12-23-buildroot-unbound-refresh.md)と[カーネル・実機部品更新](2026-12-23-kernel-device-refresh.md)の記録を基準資料として使う。今回の採否は更新後revisionで実行した結果だけで判断する。

## 条件

| 項目 | 値 |
|---|---|
| 基準の commit | `276e22e`（`origin/main`） |
| ホスト | Devin VM、Ubuntu、x86_64 |
| QEMU | 11.1.3。実測では実際に使われた実行ファイルのSHA-256を記録する |
| Buildroot | `1874f50a55379705736b4c26b1d0d3983a156c4d` から `d315b345a1b68487e7ebac9fb7be0949d57ec327` |
| カーネル | Raspberry Pi Linux `ffa063910ce57d4d61d31097eb8e5bf2439d336c` から `ba32401d1a428be5a16e4900d03ec8334f8e5a42` |
| M5 overlay | `41162e3063b1dbaa22f6b3f46de4418696a364f0` から `2803b5d01d2a4af4de9e78cd5baf2fb062f35609` |
| yomiyasu | v3.6.0 `d0cb703cbca12320bbd800bd7a3ec3fd35a03288` から v3.6.1 `c39bffbcac7461f8d93c4f7c0c379d691ad947bc` |
| 出力先と状態 | `output/`。VMに既存の出力がないcold build |
| 変える条件 | 上記4件の固定点と、カーネルfragmentの `CONFIG_BATTERY_SBS` 無効化 |
| 変えない条件 | defconfigの選択package、RAUC、OpenSSL、QEMU、外部toolchain、`/data`・更新・ネットワークの製品設定 |
| 繰り返し | 構築とQEMU smokeは各1回。性能比較には使わない |
| 入力とバイナリ | カーネルtarballのSHA-256は `7f6b932535ab5ca02bddd72f3f35a77d93914fac830bf04850153330a5f50c11`。license fileのSHA-256は旧版と同じ |
| 初回と失敗の扱い | 失敗した試行はrun IDと理由を残す。途中の写しを成功結果と混ぜない |

## 手順

```sh
docker/msd-dev python3 .github/scripts/check-pins.py consistency
docker/msd-dev tests/check-kernel-fragment/run.sh
docker/msd-dev tests/rauc-update/run.sh
docker/msd-dev tests/rauc-backend/run.sh
BR2_DL_DIR=$PWD/dl BR2_CCACHE_DIR=$PWD/.ccache CCACHE_MAXSIZE=3G \
  docker/msd-dev bash -c 'make -C vendor/buildroot BR2_EXTERNAL=/work O=/work/output msd_cardputerzero_defconfig && make -C output -j$(nproc) && make -C output legal-info'
board/cardputerzero/qemu/test-boot.sh
board/cardputerzero/qemu/test-ab.sh
```

QEMUの詳細な起動条件は既存の `test-boot.sh` と `test-ab.sh` に従う。ログは大きいためリポジトリへ入れず、再現条件とSHA-256を記録する。

## 計測器の検証

QEMUの書き込み計測は、既存runnerが出すアイドル増分と書き込み対照を使う。対照で増分が出て、アイドルで0になることを確認する。今回の結果が両方とも0または両方とも同じ正の値だけの場合は、計測器の故障として扱い、成功としない。

## 結果

未実施。

## 捨てた試行と経緯

まだない。

## 結論

未確定。

## 未確認の点

QEMUは実機起動、LCD・キーボード・GPIO・I2C、電池ゲージ、実Wi-Fi、物理SDカードのFTL・電源断、firmware tryboot、Standard/Lite実機受け入れの証拠にはしない。

## ログ

未確定。
