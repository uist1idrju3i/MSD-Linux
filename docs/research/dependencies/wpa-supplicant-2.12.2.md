# wpa_supplicant 2.12.2の更新判断

[依存関係の入口](README.md) / [修正ごとの判定](wpa-supplicant-2.12.2-security.md) / [試験](../../experiments/2026-12-15-wpa-supplicant-2.12.2.md)

## 対象と資料

2026-12-15に2.12から2.12.2へ更新する。station、PMF必須、RAM設定、有線ready時のWi-Fi停止を維持する。二つのinterfaceを常時接続する変更は含めない。

- [配布元](https://w1.fi/releases/)の2.12.1、2.12.2のarchive内`wpa_supplicant/ChangeLog`、[security一覧](https://w1.fi/security/)、2026-1から2026-5の本文・修正を読む。
- tagは2.12=`831364bf02710ad09c2f27d3efa92abeeb5634c0`、2.12.1=`84a573a4b56ac5d9415c6f65e2cdb07d2d413d2b`、2.12.2=`d83271ea6a6346d2879c3cc31d18ae7f35695992`。
- [tag間の全差分](https://w1.fi/cgit/hostap/diff/?id=hostap_2_12_2&id2=hostap_2_12)、全214 commitの本文と変更fileを確認する。[commit一覧](wpa-supplicant-2.12.2-commits.csv)はsecurity修正だけに絞らない。
- 固定Buildroot `fdd5941e9753447802dc5fdcd67da3fc31f86659`と公開2026.11、2026.11.xのrecipeはいずれも2.12。2.12.2の取込みを前提にしない。

release indexには2.12.1と2.12.2のarchiveがある。独立した2.12.2の長文release noteは取得できず、archive内ChangeLogとrelease tagの変更履歴を判断材料にした。取得した本文、diff、hashは実験の証拠に保持する。

## 製品設定と実際のobject

根拠は[defconfig](../../../configs/msd_cardputerzero_defconfig)、[package設定](../../../package/msd-network/msd-network.mk)、[launcher](../../../package/msd-network/launch.c)、再生成した`.config`とobject一覧である。生成物のhashは実験に記録する。

| 項目 | 更新後の値と判断 |
|---|---|
| 使用する機能 | `CONFIG_DRIVER_NL80211=y`、`CONFIG_SAE=y`、`CONFIG_CTRL_IFACE=y`、`CONFIG_MATCH_IFACE=y`、`CONFIG_NO_TKIP=y` |
| 無線世代 | AC/AX/BEは有効。BEを使わない機器という理由だけで共通MLE parserを除外しない |
| 暗号 | `CONFIG_TLS=openssl`だがEAP methodは無効。実際には`tls_none.o`であり、`tls_openssl.o`と`tls_openssl_ocsp.o`は生成されない。OpenSSLの暗号primitiveを使うこととTLS/OCSPを使うことを分ける |
| RRM | `CONFIG_NO_RRM`は無効で`rrm.o`がある。RRMを未buildとは判定しない |
| 対象外 | EAP各method、AP、P2P、WPS、DPP、MESH、PCSC、MACsec、FST、PASN、FILS、SAE-PK、DBus、WEXTは無効 |
| wpa_priv | `CONFIG_PRIVSEP`は設定されず、wpa_privはbuild・installしない。製品の専用UID/capabilityによる分離と、この上流の任意helperを混同しない |
| 起動 | `-Dnl80211 -g/run/msd-network/wifi/global -M -iwlan* -c/run/msd-network/wifi.conf`。`-K`を渡さない |
| network | `key_mgmt SAE WPA-PSK`、RSN、CCMP、PMF必須。`update_config=0`。秘密とcontrol socketは`/run` |

## advisoryの照合

「2.12.2に含まれる」だけで「2.12では未修正」とはしない。advisoryが指す開発branchのcommitと、2.12 tagのbackport commitはSHAが違うため、件名・patch内容・基準tag内の履歴を照合した。

| advisory | 製品でのbuildと到達条件 | 2.12からの差と判断 |
|---|---|---|
| [2026-1: MLO parser](https://w1.fi/security/2026-1/missing-ml-parsing-validation.txt) | BE有効でSTA側の共通parserを含む。AP側は含まない。MLO情報を含むscan/association入力が条件。実機driverの各分岐到達と不正frameの再現は未確認 | 8修正の対応commit `e223bb77d/8bbb97cda/3962fb0a1/5f483bd73/84987e216/256729e88/02f061eec/8be9b57d2`は既に2.12内。今回の新規修正とは数えない |
| [2026-2: PMKSAのcontext/AKMP](https://w1.fi/security/2026-2/missing-network-context-validation-for-pmksa-caching.txt) | STAのPMKSA cacheを含む。SAEとWPA2-PSKを許すため関連する。別network/cache利用という不正条件の再現は未実施 | 対応`b0b23f99d`は2.12内。今回さらにAKMP不一致拒否等を取り込む |
| [2026-3: SAE H2E](https://w1.fi/security/2026-3/unexpected-sae-commit-message-contents-terminating-wpa_suppliant.txt) | SAEをbuildし通常接続に使う。H2E交渉と異常Commitが条件。通常接続成功だけで不正入力の再現としない | 対応`025af1c2e`は2.12内。今回のSAE状態・解放・tailroomの追加修正は別に必要 |
| [2026-4: mesh AMPE](https://w1.fi/security/2026-4/incomplete-bounds-checking-of-mesh-ampe-messages-in-wpa_supplicant.txt) | MESH無効で処理を含まず、station専用の製品から使わない | 対応`fc8d82534`は2.12内。meshは有効化しない |
| [2026-5: RADIUS](https://w1.fi/security/2026-5/incomplete-radius-message-authenticator-attribute-validation-in-hostapd.txt) | hostapd/RADIUS認証serverを含まない。製品は受信serverを起動しない | `c257c46ad`を更新で取り込むが製品の到達経路はない。RADIUSを追加しない |

## 機能・option・既定・互換性の採否

| 変更 | 採否と理由 |
|---|---|
| SAE、RRM、PMKSA、nl80211入力、秘密消去の修正 | 採用。現在のSTA経路を安全に保つ。新しい認証方式は追加しない |
| `-K`なしの鍵情報の抑制、無効passwordの非表示、control commandのmask、wpa_cli履歴filter | 採用。既存の秘密非露出方針に合う。wpa_cliの短縮command・IFNAME付き・曖昧なcommandの履歴も抑制する。履歴を永続storageへ新設しない |
| RRMのBeacon request/report eventをcontrol monitorだけへ送る変更 | 採用。不要な情報を通常logへ送らない。製品の固定STATUS/SCAN_RESULTS/認証eventの使用は変えない |
| `-x`による設定fileの必須prefix | 指定は追加しない。現在は固定`/run/msd-network/wifi.conf`と権限制限したcontrol socketだけを使い、任意fileの読書きを利用者へ公開しない。controllerや任意EAP設定の公開範囲を変える時に再評価する |
| 設定fileの0600、排他的open、symlink拒否、fclose検査 | 上流修正を含める。書込みの許可条件は緩めない。製品は`update_config=0`でSAVE_CONFIGを使わず、明示保存は独自の保存helperで行う。外部toolでの設定保存の互換性を本製品の受入れで保証しない |
| APの`gas_max_peers`とGAS peer分離 | 不採用。APをbuildしない。peer上限等のAP既定の変更をSTA設定へ移さない |
| WNMのexit待ち5秒、group key検査、MBOとPMFの整合 | 無効のまま。省電力の別調査での候補と、今回の認証更新を混ぜない |
| P2P PCCのR1 GO fallback、PSK/PMF optional、DFS/MLO変更 | 不採用。P2P無効。製品のPMF必須をoptionalへ変えない |
| PASNの`pasn_groups`保存、FILS、SAE-PK修正 | 不採用。該当機能は無効。SAE-PK group 20/21の修正を通常SAEの有効化と混同しない |
| EAP-FAST PACのprefix/権限、EAP-TTLS TLS1.3再開とPEAPのRFC9427、SAKE Session-ID | 無効のまま。EAPやPAC/SQLite fileを追加しない |
| OpenSSL 4.0/BoringSSL/wolfSSL/libxml2のAPI対応 | 上流sourceには含める。暗号backendや依存版は変えない。wolfSSLの新EAP-FAST APIを使うためだけにbackendを追加しない |
| 未使用HTTP POST等の内部API削除 | 追加利用しない。製品はOSU client/libcurlをsupplicantへ組み込まない。外部独自link先のABI互換は未評価 |
| license | BSD-3-Clauseを維持。READMEのSHA-256は2.12と同じ`83be1b142c59ccf0d6c5dde0695d8f84dfba109bea058e78ec2942389ccf327f`。licenseの採否変更なし |

`ssid_fields[]`、`global_fields[]`、defconfig/MakefileのCONFIG token集合に追加・削除はない。値の一覧は[network表](../component-options/power-network-options.csv)を2.12.2のsourceから再生成する。parser token一致だけを全behaviorの一致とはしない。

## 固定値・監視・撤去条件

[board override](../../../board/cardputerzero/package-overrides.mk)で版とsiteを固定し、[board側hash](../../../board/cardputerzero/patches/wpa_supplicant/wpa_supplicant.hash)を使う。vendorのrecipeは編集しない。Buildrootのglobal patch directory内hash探索と実際のarchive検証の両方を確認する。

週次の[固定版確認](../../../.github/scripts/check-pins.py)にrelease indexとの比較を加え、空応答・版不正・取得失敗を「確認できず」とする。CVEは生成SBOMのwpa_supplicant CPE/版を既存NVD監視へ渡す。advisoryとbuild到達性の判断をCPE一致だけに任せず、例外やVEXで未確認の脆弱性を消さない。

Buildrootが2.12.2以上へ追従した時は全変更・設定・hashを再照合し、この版/site overrideとboard hashを撤去する。問題が起きた時のrollbackは旧recipeへ戻してdirclean・再build・受入れを行う。2.12へ戻すと今回の追加修正を失うため、単に旧imageを採用して安全としない。
