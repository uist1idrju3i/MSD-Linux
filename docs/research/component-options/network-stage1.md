# P1 stage 1のnetwork部品とbuild option

Buildroot 2026.11 `fdd5941`、wpa_supplicant 2.12、dhcpcd 10.5.2を対象とする。
既決定の組合せを実装する段階であり、資格情報保存・UI・NTS clientは対象外。

## 代替と採否

| 部品 | 比較・採否 | 依存・保守・未確認 |
|---|---|---|
| wpa_supplicant / iwd | wpa_supplicant採用。station・nl80211・control socket、OpenSSL、SAE/PMF。iwdは不採用を維持 | BSD-3-Clause。OpenSSLを共用。iwd 3.12はELL TLS・D-Busを要し、暗号実装を増やす。容量/RAMの比較測定は未実施 |
| dhcpcd / udhcpc | dhcpcd採用。DHCPv4、IPv6 RA/SLAAC、DHCPv6とprivsep/seccomp。既存udhcpcよりbinaryは増えるが、v6・lifecycleの自作を避ける | BSD-2-Clause。udhcpcはBusyBox GPL-2.0、v6/RAは別構成となり同等privsepを持たない。systemd-networkdはBusyBox init構成に採らない |
| glibc stub / dnsmasq / Unbound | 利用者決定でglibc stubのみ。DNSSEC検証・DoTは提供しない | daemon・cache・listenerを増やさない。DHCP DNSは未認証。dnsmasqのDNSSECにはGMP/Nettle、UnboundにはOpenSSL・libevent・Expat等が増える。固定Unbound 1.26.1のsecurity修正評価も別途必要 |
| 自作network manager | 認証・DHCP parserは作らない。固定launcherと型を検査するRAM resolver hookだけを追加 | 接続UI・profile保存・再接続の統合はR05/R06/R45に残す |

過去の脆弱性にはwpa_supplicantのKRACK/SAE/P2P、udhcpcの不正option解析、
dhcpcdのDHCPv6/control socket、dnsmasqのDNSpooq等がある。
wpa_supplicant 2.12は上流2026-3のSAE H2E crash修正を含む。
この記録は全CVEの非該当証明ではなく、製品への追加後もSBOM/CVE監視を継続する。

## 全build optionの採否

[CSV](network-build-options.csv)は次の面を区別する。

| 面 | 母集団・扱い |
|---|---|
| wpa-source | 固定版defconfigとMakefileの全CONFIG token。末尾underscoreの展開用prefixだけ除く。defconfigの有効値を上流既定、最終.configの値を製品値として記録する。Makefile内部の派生値を外部.configで有効化済みとは扱わない |
| dhcpcd-configure | configureの引数処理が受け付ける全long option。helpだけでは機能optionを列挙しないためcase分岐も抽出する。未指定値は固定版configureの既定・検出に従う |
| buildroot | 両packageのConfig.inが公開する全symbol。toolchainの依存条件と各symbolの既定はConfig.inを正本とする |

再照合は`python3 tests/msd-network/options.py --build output/r04-build`。
全option集合と採否表を比較し、missing/extraを検出する。
CC/CFLAGS/CPPFLAGS/LDFLAGS等の共通toolchain入力は[共通基盤](buildroot-toolchain.md)に従う。
上流最新版への更新ではなく固定版の新規導入であり、版更新時には新optionと既定差を再調査する。

### 明示的な削減と上流の制約

- WPS、AP/P2P、mesh、WEXT、D-Bus、EAP、DPP/OWE/SuiteB、SAE-PK、TDLS、debug file/syslog、802.11rを切る。TKIPも除く。
- BuildrootのWPA3選択はSAE以外も有効化するため、外部recipeでenable一覧から除いてからdisableを適用する。vendorは編集しない。
- PMFは2.12で独立したCONFIG_IEEE80211Wの選択ではない。runtimeの`pmf=2`を使い、最終source/configと実機交渉を区別する。
- Buildrootのwpa_supplicant KconfigはOpenSSLのDES/MD4をselectする。EAPは無効で旧EAP互換を提供しないが、選択による暗号libraryの増分は残る。削減は依存全体の再評価なしに実施しない。
- dhcpcdはprivsepとseccompを明示的に有効化し、DB/rundir/statedirを/runへ向ける。既定のhookは呼ばず固定resolver helperを使う。
- accountはhome作成なしを守るため、dhcpcdのchroot先は`/`となる。空chrootによるpath隔離は実施済みとしない。

## Runtimeと権限

RO policyは`/etc/msd-network/`、可変状態は`/run/msd-network/`と`/run/resolv.conf`。
supplicant設定は空のnetwork一覧、`update_config=0`、`pmf=2`。
dhcpcdはEthernet・USB NIC・wlanを対象とし、DUID-LL、SLAAC hwaddrを使う。
永続secret生成やDHCP hook経由の任意shellを追加しない。
root launcherのambient capabilityとnetfilter seccomp、残るNET_ADMIN/RAWの広さは[権限表](../security/privileges.md)へ分ける。
file setcapは採らず、nopasswd sudoも追加しない。

## 一次資料

- [固定Buildroot recipes](https://github.com/buildroot/buildroot/tree/fdd5941e9753447802dc5fdcd67da3fc31f86659/package)
- [wpa_supplicant 2.12 source・README・defconfig](https://w1.fi/releases/wpa_supplicant-2.12.tar.gz)、[security](https://w1.fi/security/)
- [dhcpcd 10.5.2 source・configure・privsep](https://github.com/NetworkConfiguration/dhcpcd/releases/tag/v10.5.2)
- [iwd 3.12 source](https://www.kernel.org/pub/linux/network/wireless/iwd-3.12.tar.xz)
- [dnsmasq manual](https://thekelleys.org.uk/dnsmasq/docs/dnsmasq-man.html)、[Unbound security](https://www.nlnetlabs.nl/projects/unbound/security-advisories/)

実行結果と実機未確認は[実験記録](../../experiments/2026-12-08-p1-network-privsep.md)を参照する。
