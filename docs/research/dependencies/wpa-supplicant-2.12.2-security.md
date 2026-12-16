# wpa_supplicantの修正ごとのbuildと到達性

[更新判断](wpa-supplicant-2.12.2.md) / [全214 commit](wpa-supplicant-2.12.2-commits.csv)

## 判定の範囲

短縮SHAは`hostap_2_12..hostap_2_12_2`内のcommit。固定tagのsource位置と生成設定・object一覧を照合した。変更fileはCSVにある。独立advisoryの5件と基準tagの修正済み判定は更新判断に記す。

「含む」は該当objectまたは共通処理をbuildすること。「条件付き」は相手の能力・設定・入力による分岐があること。不正frameでcrash/UAFを再現したという意味ではない。「含まない」はMakefileのgateが無効で対象objectもないこと。「採用」は上流修正を取り込むことで、未使用機能を有効化することではない。

### 到達経路の根拠

`src/drivers/driver_nl80211_event.c`の`do_process_drv_event`と`mlme_event`からSTAのevent処理へ進む。`wpa_supplicant/events.c`は管理frameをdispatchし、SAEは`sme.c`から`src/common/sae.c`へ進む。製品はnl80211とSAE/WPA-PSKを使う。接続先の不正frameも評価対象とし、IP firewallで遮断できるとはしない。

RRMは`events.c`の`WLAN_ACTION_RADIO_MEASUREMENT`から`rrm.c:wpas_rrm_handle_radio_measurement_request`へ進む。ただし`WPA_COMPLETED`と`rrm_used`を要求する。Beacon reportの異常分岐にはRRM交渉・要求内容が必要で、今回その不正入力は再現していない。

EAP methodが無効なので`TLS_FUNCS`は立たず、OpenSSL TLS objectの追加条件を通らない。生成された`tls_none.o`とTLS/OCSP objectの不在も確認した。`CONFIG_TLS=openssl`だけでOCSP到達性を認定しない。

## 2.12.1のChangeLog

| 修正・commit | build | 製品での到達性と採否 |
|---|---|---|
| SAE confirm状態不足 `3344fe00e` | 含む | SAE Commit/Confirmが対象。異常frameは未再現だが現在の認証方式なので採用 |
| SAE token二重解放・timeout `63acf6ea8`、`175b1709e` | 含む | SAE認証・失敗・timeoutで使う。採用。通常SAE成功を二重解放の再現とはしない |
| RRM zero-length element `3d051dd6b` | 含む | RRM交渉後のBeacon report構築が条件。採用 |
| RRM長すぎるelementのskip `401bb35b7` | 含む | report構築が同じ要素を処理し続ける問題を防ぐ。採用 |
| RRM進捗なし・過大report停止 `9f45a90e9` | 含む | 同じRRM経路。loopとbuffer成長を制限する修正を採用 |
| EAP-TTLS AVP header境界 `6a2e69403` | 含まない | EAP_TTLS無効。Enterprise設定を追加しない |
| EAP-TTLS realloc(0)の解放/二重解放 `258872803` | 含まない | EAP_TTLS無効。methodを有効化しない |
| WNM group key長・subelement移動 `8ff1d09e5`、`d7a1e7645`、`8c33a1129` | 含まない | WNM無効。sleep exitのGTK/IGTK/BIGTKを使わない |
| 設定file排他的作成・symlink・close検査 `ae4023167`、`125d6a71a` | file backendを含む | 製品はupdate_config=0でSAVE_CONFIGを使わない。上流制約を取り込む |
| 設定file prefix `e5e105fcf` | file backendを含む | -x未指定。固定RAM設定と権限制限controlだけを使う。任意file操作を公開しない |
| EAP-FAST PAC権限/prefix `247df846e`、`ec0f06c08` | 含まない | EAP_FAST無効。PACを作らない |
| P2PS ASP prefix長・空query `9b0ce893f`、`e80456736` | 含まない | P2P無効。service discoveryを追加しない |
| SAE-PK group 20/21 KEK `935cfaa0a` | 含まない | SAE_PK無効。通常SAEと区別する |
| DPP PKEX鍵長 `684428c31` | 含まない | DPP無効 |
| AP DPP GAS context不在 `18fe95a53` | 含まない | AP/DPP無効 |
| wolfSSL EAP-FAST新API `308b78b95` | 含まない | wolfSSLをbuildしない |
| Wi-Fi Direct R2 PMKSA選択 `2a179f28b` | 含まない | P2P/PASN無効。通常STA cacheとは別 |
| DPP-over-TCP解放後参照 `6e2c81217` | 含まない | DPP controllerを使わない |
| DPP Presence/Reconfig NULL `c93bd7660` | 含まない | DPP controllerを使わない |
| PASN wrapped FILS欠落element `f67347690` | 含まない | PASN/FILS無効 |
| EAP-SAKE Session-ID `aa4c9e0da` | 含まない | EAP_SAKE無効 |

## 2.12.2のChangeLog

| 修正・commit | build | 製品での到達性と採否 |
|---|---|---|
| OpenSSL cached X509 pointerのshutdown時clear `84b6e8e7b` | 含まない | TLS_FUNCS無効。stapled OCSPを使わず、通常SAEからこのTLS処理へ進まない |
| meshの予期しないtoken request `3b9edae37` | mesh分岐は含まない | MESH無効 |
| mesh token長制限 `e62ff7a68` | mesh分岐は含まない | MESH無効。SAE有効だけでmesh処理を有効としない |
| rejected Commitでpeer値を置換しない `00355d9f7` | 共通SAEを含む | 不正Commit処理に関連。meshだけの修正として除外せず採用 |
| Commit/Confirm前の値の検査 `a7800433e` | 共通SAEを含む | 状態不足の異常入力が条件。採用。該当errorは未再現 |
| SAE wpabuf tailroom検査 `1bf314da0` | 共通SAEを含む | SAE message構築の境界。採用。全group/異常bufferの動的検証は未実施 |
| wpa_priv長さ・加算overflow `909b95d17` | 含まない | CONFIG_PRIVSEP無効、wpa_priv未install。専用UID方式とは別のhelper |
| PCSC PIN Status TLV `ca2a8ac01` | 含まない | PCSC/SIM readerをbuildしない |
| MACsec/PAE SAK debug境界 `15bc54678` | 含まない | MACSEC無効 |
| pcsc_pin/control command log抑制 `831f16da0`、`d817d0c7f` | control/configを含む | SET_NETWORK等に関係する。-Kなしで採用。PCSC自体は使わない |
| 無効password/鍵/global field log抑制 `8e272d57d` | config parserを含む | 誤資格情報も入力されるため採用。error logへ秘密を残さない |
| wpa_cli sensitive command追加 `b4bf369fe` | CLIを含む | managerは直接socketを使うがCLI利用時の抑制も採用 |
| wpa_cli短縮名/IFNAME/曖昧command filter `cda7ee177` | CLIを含む | 履歴の漏洩抑制を採用。永続履歴を新設しない |
| nl80211 vendor data log抑制 `0fa4fcfd5` | 含む | vendor event受信が条件。STA driver経路なので採用 |
| DPP/WPS/PCSC等の追加log抑制 `049db902b`、`10368b63f`、`c10ec5508`、`c87fcf823`、`18d350a29`、`6ffc7caad` | 対象protocolは含まない | 該当機能は無効のまま。将来も-Kを既定にしない |
| hostapd command/PSK log抑制 `45d1de324`、`c0a7b8961` | 含まない | hostapdをinstallしない |

## tag差分の追加修正

以下はChangeLogの「その他」にまとめられた修正も含む。

| 修正・commit | build | 製品での到達性と採否 |
|---|---|---|
| PMKSA削除list `9c40cd54c` | 含む | network削除/cache解放に関連。採用 |
| PMKSA flush address `ed4f4bece` | 含む | cache flushが条件。採用 |
| AKMP不一致PMKSA禁止 `9f4f19317` | 含む | SAE/WPA-PSKを使うので関連。異なるAKMPの悪用は未再現。採用 |
| current network削除時config clear `7e139b483` | WPAを含む。EAPOLはstub | disconnect/forgetもnetworkを削除する。古いconfigを残さない修正を採用 |
| HE optional NSS境界 `5244415c2` | 共通parserを含む | HE情報を含む能力処理が条件。AX有効なので採用。異常frameは未検証 |
| Basic MLE Common Info off-by-one `a4225f5fc` | BE共通parserを含む | MLE無線入力が条件。実機driverの情報伝達は未確認。未buildとはせず採用 |
| nl80211 auth_alg前のframe長 `df093541c` | 含む | 管理frame eventを使う。短いframeの動的試験は未実施。採用 |
| BRCM vendor log NULL文字列 `5f2ff8f1c` | 含む | dataなしのBRCM eventが条件。実機発生は未確認。採用 |
| GTK rekey offloadのAKM `55251a1c8` | 含む | firmware offload対応が条件。hwsimで実firmwareの動作を保証しない。採用 |
| WPA PTK導出buffer消去 `9c744d6fe` | 含む | WPA鍵導出に関連。採用 |
| TLS PRF helper消去 `b786c2a53`、`1653df9e9` | 一部の共通helperを含む | TLS sessionは使わない。helperのbuildとTLS到達を分け、消去修正は採用 |
| OpenSSL DN mismatch長/level `12ed64cb5`、`5a5fc7584` | 対象TLS処理を含まない | EAP/TLS無効。OpenSSL primitive利用からの到達を仮定しない |
| OCSP署名・解放 `eb8ef9e7f`、`5811a0ee2`、`7a27e6bd2`、`ca831fdb6` | 対象TLS処理を含まない | TLS_FUNCS無効。内部TLS/OpenSSL/BoringSSLの修正を区別する |
| 内部TLS DH上限/PKCS#1 PS `f8bde2e07`、`a083434f5` | 含まない | 内部TLSを使わない |
| GnuTLS error free `f771db418` | 含まない | GnuTLSを選択しない |
| wolfSSL ECDH鍵長 `bee293008` | 含まない | wolfSSLを選択しない |
| internal DES/Linux AF_ALG/LibTomCrypt `1d7ce1f42`、`90dda1c74`、`ac96b6690`、`724b64e5d` | 対象backendを含まない | OpenSSL backendを維持し、別backendを追加しない |
| EAP-MSCHAPv2失敗文字列NULL算術 `abf68d453` | 含まない | EAP_MSCHAPV2無効 |
| EAP-TTLS TNC内method制限 `93c2a9de1` | 含まない | EAP_TTLS/TNC無効 |
| EAP-FAST PAC制御文字/fallback権限 `c27eaf080`、`80df22a43` | 含まない | EAP_FAST無効。Linuxで非open fallbackも使わない |
| SIM DB権限/socket名/reauth copy `47c1e3b40`、`f39e56e4c`、`ed8087076` | 含まない | EAP server/SIM DBを使わない |
| hlr_auc_gw DB権限/delimiter `85d0c7bae`、`94a158ec1` | 含まない | 認証server用toolを製品に入れない |
| EAP-PEAP SoH長/encrypt失敗NULL `30c4c9fcd`、`ac852f121` | 含まない | EAP serverをbuildしない |
| EAP-TTLS cached-session長 `6e686a9d1` | 含まない | EAP serverをbuildしない |
| PASN認証frame長 `04f0e6e7a` | 含まない | PASN無効 |
| FILS cur_pmksa NULL `3d65a4b6a` | 含まない | FILS無効 |
| P2P PBMA長/DBus引数・NULL/bootstrap NULL `c3cf5b612`、`493b92532`、`bf4923716`、`49f5032ed` | 含まない | P2P/DBus無効 |
| P2P GO/peer evictと端末名制御文字 `dc0795931`、`b1a3cd99c`、`d2c53ee8a` | 含まない | P2P無効 |
| WPS URL CR/LFとretry NULL `72a6a9b5b`、`491dd60c7`、`9b88125a1` | 含まない | WPS/UPnP無効 |
| WPS制御文字/credential event制限 `01508a030`、`05394633c` | 含まない | WPS無効 |
| WNM待機状態/timeout/group handshake `82e87b83f`、`a7b67a394`、`6ad600646` | WNM分岐を含まない | WNM無効。共通stateの追加だけでsleepを開始しない |
| WNM NULL bss/URL制御文字 `ede76bb78`、`bacf29af6` | 含まない | WNM/HS20無効 |
| MBOのPMF条件 `a49751a5d` | 含まない | MBO無効。製品のPMF必須は維持 |
| FST session list境界 `31b60199b` | 含まない | FST無効 |
| IBSS peer state再初期化 `5202ee859` | 含まない | IBSS_RSN無効 |
| MACsec秘密消去 `25ea85979` | 含まない | MACSEC無効 |
| proc_coord sender PID overflow `0396b3955` | 含まない | AP側process coordinationをbuildしない |
| NDIS SSID/IE長 `6c264d395`、`b4458a618` | 含まない | Windows NDISをbuildしない |
| GUI event項目数 `0957255d0` | 含まない | Qt GUIをbuildしない |
| AP MLD応答buffer/Key Delivery `eabf58e31`、`d9c983d80`、`482678858` | 含まない | AP応答を構築しない |
| AP HE/EHT/NAN/ANQP境界 `fe581c745`、`eb1478eda`、`67ff64d16`、`f5c6d9449` | 含まない | AP側parser。STAの共通BE parserとは別 |
| AP FT RDIE/RIC境界・room `01844cf17`、`935f1d876`、`2a867f383`、`0feebb9f6`、`f496bf413` | 含まない | AP/FT無効 |
| AP Timeout Interval room `24710298e` | 含まない | AP応答を構築しない |
| AP EAPOL-Key Request GTK rekey遅延 `0bbfe633c` | 含まない | AP authenticatorを使わない |
| AP DHCP snoop/FILS応答元 `7d2821302`、`517bea13d` | 含まない | AP snoop/FILS serverを使わない。製品dhcpcdとは別 |
| その他protocol別debug抑制 | 有効protocolだけ | 全commit CSVのlog系変更も取り込む。未buildのEAP/WPS/DPP/HS20を有効化せず、-Kを追加しない |

APのSAE password追跡、GTK/FT cache/VLAN、EAP serverのTLS1.3成功通知・cryptobindingも無効なroleに属する。これらの機能・既定値への採否は更新判断に記す。変更の小ささをsecurity性の否定材料にせず、非該当の根拠をbuildとroleに置く。

## 未確認

QEMUの正常接続・失敗条件は、不正frameのfuzzerや全upstream hwsim試験の代わりではない。実機brcmfmac/firmwareのMLO情報伝達、RRM交渉、GTK offload、不正無線frame、RF・SD/FTL・電源断・省電力は未確認。機能を増やす時は再評価する。
