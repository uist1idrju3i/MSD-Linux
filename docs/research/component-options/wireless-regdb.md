# 署名済み無線規制データベースの選定

Wi-Fiドライバーが参照するcfg80211の規制情報を製品に収録する。署名検証は維持し、国の既定値、Broadcomのファームウェア、永続領域への書き込み方針は変えない。

## 固定版と署名者

[固定Buildrootのレシピ](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/package/wireless-regdb/wireless-regdb.mk)は2026.09.03を指定する。2026-12-23に[kernel.orgの配布一覧](https://www.kernel.org/pub/software/network/wireless-regdb/)と[公開ハッシュ一覧](https://www.kernel.org/pub/software/network/wireless-regdb/sha256sums.asc)で確認した最新版も2026.09.03。同じ配布物なので、版の間で追加・廃止された設定や既定値の差はない。アーカイブとISCライセンス原文のSHA-256は[固定Buildrootのハッシュ](https://github.com/buildroot/buildroot/blob/fdd5941e9753447802dc5fdcd67da3fc31f86659/package/wireless-regdb/wireless-regdb.hash)と一致した。[固定版の更新確認](../../../.github/workflows/pins-check.yml)はBuildrootの固定レシピを配布一覧と毎週照合する。

2026.09.03の `regulatory.db.p7s` の署名者は `CN=wens`。固定[Raspberry Pi Linuxの証明書一覧](https://github.com/raspberrypi/linux/tree/a40f735325391b1705161b07f36ed45e1bf04521/net/wireless/certs)には `wens.hex`、従来のSeth Forsheeの `sforshee.hex`、`debian.hex` がある。[Kconfig](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/net/wireless/Kconfig)の説明はSeth Forsheeだけを挙げるが、[Makefile](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/net/wireless/Makefile)は同じディレクトリーの全 `*.hex` を組み込む。今回の署名を `sforshee` で検証するわけではない。

## 採否

| 方式・設定 | 固定版の既定値と働き | 採否と理由 |
|---|---|---|
| `BR2_PACKAGE_WIRELESS_REGDB` | 既定は無効。レシピは配布済みのDBと署名を `/lib/firmware/` に置く | 有効にする。読み取り専用rootfsに2ファイルを収録し、常駐プログラムを増やさない |
| `CONFIG_CFG80211_REQUIRE_SIGNED_REGDB`、`CONFIG_CFG80211_USE_KERNEL_REGDB_KEYS` | ともに既定 `y`。署名を必須にし、固定カーネルに同梱された証明書を信頼する | 現行の `y` を維持する。未署名のDBや独自の再署名を使わない |
| `CONFIG_CFG80211_EXTRA_REGDB_KEYDIR` | 既定は空。DER証明書を追加できる | 空のまま。配布物に追加の信頼鍵は不要 |
| `BR2_PACKAGE_CRDA`、`CONFIG_CFG80211_CRDA_SUPPORT` | 前者は無効、後者は `y`。カーネルはDBを先に試し、利用できないときにCRDAに問い合わせる | CRDAを製品に入れない。カーネル設定は変更しない。CRDA無効時、Buildrootは `regulatory.bin` や `/etc/wireless-regdb/pubkeys/` を導入しない |
| `CONFIG_CFG80211_INTERNAL_REGDB` | 固定カーネルにはない | 見送る。旧カーネルの機能であり、現在の選択肢ではない |
| `CONFIG_EXTRA_FIRMWARE`、`CONFIG_EXTRA_FIRMWARE_DIR` | 固定カーネルの[ファームウェア設定](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/drivers/base/firmware_loader/Kconfig)にある。DBと署名をカーネルイメージに組み込める | 見送る。cfg80211はモジュールで、rootfsにDBを置けば初期化時に読み込める。内蔵方式ではDBの入れ替えにカーネルの再構築も要る |
| BroadcomのCLMだけを使う | CLMはファームウェア側の規制情報。cfg80211のDBは提供しない | 代替にはしない。既存のCLMは維持する |

レシピが公開する設定は `BR2_PACKAGE_WIRELESS_REGDB` の1項目。レシピは上流のMakefileを実行しないため、配布物の作り直し、署名鍵の指定、インストールパスの上書きといった上流のMake変数はBuildrootから渡さない。上流[配布アーカイブ](https://www.kernel.org/pub/software/network/wireless-regdb/wireless-regdb-2026.09.03.tar.xz)のMakefileにある変数を用途別に分けると、配置は `PREFIX CRDA_PATH CRDA_KEY_PATH FIRMWARE_PATH MANDIR DESTDIR`、補助コマンドは `SHA1SUM LSB_RELEASE WHOAMI`、配布者・署名は `LSB_ID DISTRO_PRIVKEY DISTRO_PUBKEY REGDB_AUTHOR REGDB_PRIVKEY REGDB_PUBKEY REGDB_PUBCERT REGDB_UPSTREAM_PUBKEY`。差分検出の内部変数 `REGDB_CHANGED` は設定項目に数えない。上流Makefileの `?=` による既定値16件、レシピの公開項目1件、固定カーネルのREGDB・CRDA項目4件を抽出して本文と照合し、記載漏れはなかった。

## 実行時の国設定

[cfg80211の実装](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/net/wireless/reg.c)は初期の世界規制ドメイン（既定のモジュール引数 `ieee80211_regdom=00`）と、ユーザー・ドライバー・接続先のCountry IEからのヒントを扱う。ユーザー空間では `iw reg set <国コード>` またはwpa_supplicantのグローバル設定 `country=` がnl80211の `NL80211_CMD_REQ_SET_REG` を送る。製品は `iw` を追加せず、特定の国も既定にしない。試験で指定する `JP` は署名検証を通ったDBから国を選べるかを調べるための入力であり、出荷時の設定ではない。

[ファームウェアの検索順](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/drivers/base/firmware_loader/main.c)には標準の `/lib/firmware` が含まれる。優先パスを指定する `firmware_class.path` の既定値は空で、製品では上書きしない。

[brcmfmacの実装](https://github.com/raspberrypi/linux/blob/a40f735325391b1705161b07f36ed45e1bf04521/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c)は規制通知を受け、国コードをファームウェア向けのコードに変換して `country` を設定する。マッピングの有無とファームウェアの応答により設定が反映されない場合がある。カーネル側でDBを読み込めてもCardputerZeroの実際のチャネル、送信電力、販売地域への適合は確認できない。[実機受入れ](../alternatives/network-acceptance.md)で別に確かめる。
