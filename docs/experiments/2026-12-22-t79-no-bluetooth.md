# Task 79：初期リリースではBluetoothを使わない

## 比較の条件と判定

基準は `af9777300de3fe6fee559d53a2fd2a25737f5069`。比較側ではCM0のBluetooth用DTノードを無効にし、カーネルのBluetoothとファームウェアのHCDを除く。Wi-FiのSDIOノード・ドライバー・ファームウェア、シリアルの割り当ては変えない。

採用条件は両Bluetoothノードが無効、Bluetoothモジュール・HCD・BlueZが0件、Wi-Fiファームウェアの内容とリンクが同じ、A/B起動・回復と仮想Wi-Fiが成功、カーネル強化の新規失敗が0件であること。アイドル区間のSD書き込み増分は0、書き込みを行う対照では正の増分を求める。イメージの容量は各条件の生成物を1回ずつ比較し、性能差の推定には使わない。QEMUでは実機無線の電源やSD内部の動作は分からない。

## 再実行

基準と比較側を別の作業ツリーに置き、固定の開発用イメージでそれぞれ新規出力を使う。両方とも製品defconfigから開始する。

ホストはUbuntu 26.04.1 LTS。開発用イメージIDは `sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`。Buildroot 2026.11（`fdd5941e9753447802dc5fdcd67da3fc31f86659`）、Bootlin 2026.08-1のGCC 15.3.0、Raspberry Pi Linux 6.18.64（`a40f735325391b1705161b07f36ed45e1bf04521`）を使用。両側とも新規の出力ツリーと共有ccacheを使用し、ビルド時間は比較しない。開発用イメージ内のQEMUは11.1.3（実行ファイルのSHA-256は `d3c80bbf1cb03d672d111d0926f476423dd2c7a5c7962b3287249d7848310d36`）。

```sh
make -C vendor/buildroot BR2_EXTERNAL="$PWD" O="$OUTPUT_DIR" msd_cardputerzero_defconfig
make -C "$OUTPUT_DIR"
python3 board/cardputerzero/tools/bench/no-bluetooth-qemu.py --build "$OUTPUT_DIR" --out "$EVIDENCE/a" --slot A
python3 board/cardputerzero/tools/bench/no-bluetooth-qemu.py --build "$OUTPUT_DIR" --out "$EVIDENCE/b" --slot B
QEMU_DTB_BLUETOOTH=1 python3 tests/msd-network/hwsim_qemu.py --build "$OUTPUT_DIR" --out "$EVIDENCE/hwsim"
```

QEMUのBluetooth無効化処理を使わず、生成DTBの状態をゲストから読む。SDの測定は使い捨てのイメージで行う。再起動後、全体・A・B・データ区画の書き込み済みセクター数を読み、60秒間待つ。対照ではデータ区画に1 MiBを書き、同期して削除する。

## 構成と事前確認

両側のBuildroot生成設定でWi-Fi用配送が有効で、BlueZは無効。Bluetooth用配送は基準で有効、比較側で無効。
固定カーネルのdefconfigと製品fragmentを結合して `olddefconfig` まで実行した事前確認では、基準の `CONFIG_BT=m` が比較側で無効となり、両側で `CONFIG_BRCMFMAC=m`、`CONFIG_BRCMFMAC_SDIO=y`、`CONFIG_MAC80211_HWSIM=m` だった。この手順はBuildrootの追加設定処理を含まない。強化検査は両側のA/Bとも成功190件、失敗81件で、同じslotの出力が一致した。基準表に対する `CONFIG_SYN_COOKIES` の差はこの事前確認の両側で出たもので、製品の判定には使わない。

固定カーネルのCM0 DTSの写しにパッチを適用し、単体でDTBを生成した。PL011とmini-UARTのBluetooth子ノードはいずれも `disabled`。Wi-Fi子ノードは基準と同じ位置にあり、`serial0` はmini-UART、`serial1` はPL011のままだった。この単体確認は製品イメージのDTBの検査とは別である。

固定LibreELECアーカイブからパッケージの選択とpost-buildの除外処理を別々に再現した。比較側ではHCDが3件、81,171バイト減り、残るWi-Fiの通常ファイルとリンク計18件の内容またはリンク先は一致した。この値はSquashFSの差ではない。[測定CSV](2026-12-22-t79-no-bluetooth.csv)に事前確認の値を示す。

基準側の最初の構築はGitのメタデータを読み取り専用でマウントしたため中止した。再試行では別の基準作業ツリーと書き込み可能なGitメタデータを使用した。

## Buildroot生成設定とカーネル強化

Buildrootの追加設定処理後も、比較側は `CONFIG_BT` が無効で、HCI UARTを含むBluetoothの従属項目はない。Wi-Fi用の `CONFIG_BRCMFMAC=m` と `CONFIG_BRCMFMAC_SDIO=y`、仮想試験用の `CONFIG_MAC80211_HWSIM=m` は両側で同じだった。
生成 `.config` のSHA-256は基準が `dd4a068173b9852f461bd9a60a7e60e53284534d463de57f5456b0fc7d76ed5d`、比較側が `b42f416f6c712167aababac6c6625ff6605c1cca6c69fa595e29a3fc85827b5b`。

製品CIと同じ kernel-hardening-checker v0.6.17.1（`afc376f2a935994793343cfeb05953583cc30191`）に生成設定と各slotのcmdlineを渡した。両側のA/Bとも成功186件、失敗85件。同じslotの基準と比較側のJSONはバイト単位で一致し、比較側の回帰検査の終了値は0だった。

製品ビルドのカーネル工程で生成したCM0 DTBでも、PL011のBluetooth子ノードは基準の `okay` から比較側の `disabled` に変わり、mini-UART側は両側とも `disabled` だった。SDIO Wi-Fiの位置と状態は変わらない。DTBのSHA-256は基準が `f6c9ee59ccc5adb164ddba6508acc99e8038d2fe2017bd1f5fd5567af4999094`、比較側が `c88a008b7911aa699e7de123c1c66a5e8b78aadf9fb011eafc7457098df1427a`。

## 製品イメージの比較

両側の製品ビルドが完了した。最終成果物のCM0 DTBはカーネル工程で確認したものと一致した。SquashFSを展開し、パスとファイルのSHA-256、リンク先を比較した。Bluetoothモジュール8件とHCD 3件、関連する空ディレクトリ6件がなくなり、新しいパスはなかった。共通の1,090件で内容が変わり、そのうち1,024件は残ったモジュールである。全ファームウェアからHCDを除いた通常ファイル・リンク20件はすべて一致した。BlueZデーモン、ライブラリ、起動スクリプト、D-Busサービス、`btattach`、`hciattach` は両側ともなかった。

| 対象 | 基準（バイト） | 比較側（バイト） | 増減（バイト） |
| --- | ---: | ---: | ---: |
| Image | 19,257,856 | 19,257,856 | 0 |
| rootfs.squashfs | 26,849,280 | 26,542,080 | -307,200 |
| sdcard.img（論理サイズ） | 1,241,513,984 | 1,241,513,984 | 0 |
| 圧縮モジュール合計 | 9,537,188 | 9,286,136 | -251,052 |
| Bluetoothモジュール | 251,412 | 0 | -251,412 |
| HCD | 81,171 | 0 | -81,171 |

生成物のSHA-256と件数は[測定CSV](2026-12-22-t79-no-bluetooth.csv)を参照。最初のイメージ比較とQEMU実行は、rootless Docker内でホストとは異なるUIDに割り当てられた実行者に出力権限がなく、試験開始前に中止した。再実行では出力を所有するUIDを使用した。

## QEMUの起動・回復と書き込み

QEMU 11.1.3の `raspi3ap`（512 MiB、icountなし）でA/Bを各1回確認した。初回起動・回復による再設定・再起動の終了値はすべて0で、再起動時は旧パスワードが拒否された。初回起動と回復にはそれぞれAで445秒・85秒、Bで448秒・85秒を要した。両側の再起動試験はゲストの60秒待機を含め120秒だった。試験は並行して実施し、処理時間の比較には使わない。

再起動した両slotのゲストで、両Bluetooth DTノードは `disabled`、指定したBluetoothモジュール、Bluetoothのserdevバインド、HCIクラスは検出されなかった。カード全体・A・B・データ区画の順で、アイドル60秒の書き込み済みセクター数の増分は両slotで `[0, 0, 0, 0]`、1 MiBのファイルを書いて削除した対照の増分は両slotで `[856, 0, 0, 856]` だった。これはブロック層のカウンターで、SD内部の書き込み量ではない。

## 仮想Wi-Fi

比較側の製品イメージで既存の `mac80211_hwsim` 試験を1回実行した。Aから起動し、仮想APを使ったゲスト試験は `HWSIM_GUEST_EXIT=0`、全体は `HWSIM_QEMU status=0 seconds=954` だった。ビルド途中の準備試行は `msd-ntpsec` の構築ディレクトリがまだなく、起動前に中止した。仮想Wi-Fiの成功は、物理SDIOの通信や無線の共存を確認するものではない。

## 実機で確認する残件

StandardとLiteの両方で、冷間起動、通常起動、再起動、回復、Wi-Fi使用中のBluetooth部の停止、リセットおよび電源を確認する。Wi-Fiと共有する電源とBluetooth部の状態を区別する。
[BLEキーボード案](../research/component-options/kernel-firmware.md#初期リリースのbluetooth)は将来の候補であり、初期リリースには採用しない。
