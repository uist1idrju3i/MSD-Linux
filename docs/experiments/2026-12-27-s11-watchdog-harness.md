# S11 QEMU watchdog 試験の初回起動と再起動

- 日付: 2026-12-27
- 関連: [S11 QEMU watchdog の検証](2026-10-20-s11-qemu-watchdog.md)

## 目的と判定基準

製品イメージの初回起動では、空きデータ領域の 512 MiB を読み取り検査し、PIN と利用者パスワードを設定する。以前の試験は約 180 秒で、読み取り検査の途中に QEMU を止めた。試験側で起動を待ち、初回設定と再起動時の PIN 入力を行えば、watchdog の判定まで進めるかを確かめる。

初回マーカーと、reset を検出してから準備完了までを、それぞれ `QEMU_BOOT_TIMEOUT=1800` 秒まで待つ。reset の判定は緩めない。給餌なしの `stop` と `kill9` はマーカーから 8〜30 秒で reset し、通常再起動のメッセージを出さずに次の起動が準備完了になることを求める。`reboot` は通常再起動のメッセージ、10 秒以内の reset、次の起動の準備完了を求める。`none` は watchdog が active（timeout 15 秒）のまま 60 秒間 reset しないこと、`poweroff` は 30 秒以内に QEMU が正常終了し reset しないことを求める。`term` は観察のみとする。

## 条件と手順

| 項目 | 値 |
|---|---|
| 基点 | `55544ca77419ea3bb8309992de4c05a7ee7f62b1`（PR #454 を含む） |
| ホスト | Ubuntu 22.04.5 LTS、2 vCPU |
| 開発用イメージ | `msd-dev:local`、Debian 13 |
| QEMU | 11.1.3、raspi3ap、512 MiB、TCG、icount 無効 |
| Buildroot / GCC / Linux | `d315b345a1b68487e7ebac9fb7be0949d57ec327` / 15.3.0 / 6.18.70-v8 |
| 入力 | 既存の `output/images/sdcard.img`。製品ビルドはやり直さない |
| 試験用の変更 | 試験用のコピーの両スロットに `S97zz-wdtest` を追加。元のイメージを変更しない |
| 試行数 | 6 mode を各 1 回、直列に実行。起動経路を確認する回帰試験であり、タイミングのばらつきは評価しない |

```sh
export QEMU_WATCHDOG=1 QEMU_BOOT_TIMEOUT=1800
docker/msd-dev bash -ec '
  for mode in stop kill9 reboot poweroff none term; do
    board/cardputerzero/qemu/test-watchdog.sh --mode "$mode" --runs 1
  done
'
```

## 入力の SHA-256

| 入力 | SHA-256 |
|---|---|
| `sdcard.img` | `b29b976e261141cdbb44e3e2079843b977e1f9a552c2fb54a68e722d9cfa3371` |
| `Image` | `fa9e4a1b79de2bbe95f87e8665ecd57599f860249833cd8970458a05582d6f1e` |
| `rootfs.squashfs` | `3e33ad216a6c96e9a71151984c64142be5cabab0bd4d174169f361116ccccaa9` |
| `qemu-system-aarch64` | `622c4b43e03ff872697be5fbde494420d0e088746281daa3d326107abe07bed4` |

## 結果

[CSV](2026-12-27-s11-watchdog-harness.csv) に全試行を記録した。マーカーと reset はホストの単調時計で測定し、単位は秒。判定対象の 5 mode はそれぞれ終了コード 0 だった。`term` も試験は終了コード 0 で、60 秒の観測中に reset はなかった。

- `stop` では、試験開始から 254.200 秒で空き領域の検査が完了し、311.961 秒で最初のマーカーが出た。旧ハーネスの 180 秒では、この試行もマーカーに到達しない。
- `stop` と `kill9` ではマーカーからそれぞれ約 14.042 秒、17.317 秒で reset し、通常再起動のメッセージは出なかった。両方とも PIN 入力後に準備完了になった。
- `reboot` は通常再起動のメッセージがあり、7.584 秒で reset して準備完了になった。これは watchdog reset と区別する対照試行である。
- `poweroff` はカーネルの `reboot: Power down` を出し、マーカーから約 5.445 秒で QEMU が正常終了した。`none` は watchdog が active のまま 60 秒間 reset しなかった。

実機の watchdog、firmware の tryboot とスロット切り替え、既定の 6 mode × 5 回の実験は今回の確認範囲に含まない。

## 生ログの SHA-256

上の手順で生成する `serial.log` の SHA-256 は以下のとおり。CSV の SHA-256 は `5fbe0a4ebf6afabab4c3911cd807d32f9f1cc733b5cf3f603a575da2b2f5d220`。

| mode | SHA-256 |
|---|---|
| stop | `a2476d5bf731b8f84ce95578ea563c11b83276f08f9ee96e436c1db9117f2d80` |
| kill9 | `54b9a8ec070ca4c57f927582f3dedd691b740b57d82905c0e222b9ca7553f26e` |
| reboot | `81f3c56b97bbfe14e386ca9bd5bacf16930b976ea30ae7300d092f926420c014` |
| poweroff | `eef54584875743ee511e9234fcb02fdecf398d30e67e82f57b4be06004c7ea3c` |
| none | `e346f4206d0763ba8a00c37c811c82f3c40bf71782b198f112824a16e92f6916` |
| term | `ed32db7d11142a8142bc0b218caef656cd215423159149d028f2f6c37804b5ac` |
