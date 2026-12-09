# DNSとnetworkの契約

[networkの境界](../research/security/network.md) / [時刻](time-sync.md) /
[optionの全表](../research/component-options/unbound.md)

## 段1の実装

Unbound 1.26.2が自前でDNSSECを検証し、Quad9の`dns.quad9.net`へDoTだけで転送する。
9.9.9.9、149.112.112.112、2620:fe::fe、2620:fe::9の853だけを同時に使う。
平文fallbackを禁止し、外部からはlistenしない。127.0.0.1と::1のUDP/TCP 53だけで受ける。
glibcの`/etc/resolv.conf`はRAMの`/run/resolv.conf`へ向け、この2つのloopbackだけを書く。
DHCP/RAのDNS・domain・searchは解決に使わず、leaseとaddress取得は維持する。

`BR2_PACKAGE_OVERRIDE_FILE`と外部hashで版・configure引数を固定し、vendorは変えない。
DSA/GOST、ECS、外部cache、Python、remote control、chrootを使わない。
署名時刻skewは上流既定のままにし、serve-expiredとprefetchを無効にする。
Quad9のfilter応答がlocal DNSSECでSERVFAILになり得ることを受け入れ、
その1応答をprovider全体の障害とは数えない。

S48はS45 networkとS47 timeの後で起動し、待機はbackgroundで行う。
firewallを開始前・daemon起動直前に検査する。
RTC読取り又は利用者の概略時刻設定を示すroot所有のRAM `time-known`を待つ。
親directoryのtmpfs・所有者・mode、file型・所有者・書込みmodeを検査する。
NTS同期は待たない。DNSを先に使えるようにし、NTS serverの名前解決との循環を避ける。

## TLSと権限

不変の`/etc/unbound/openssl.cnf`を専用OPENSSL_CONFとして使う。
環境を消去し、default provider、TLS 1.3以上、SECLEVEL=2、
`SecP384r1MLKEM1024:X25519MLKEM768:secp384r1:X25519:secp256r1`を指定する。
launcherもSSL_CTXを作り、設定失敗・最低版やsecurity levelの低下を拒否する。
製品CAと`IP@853#dns.quad9.net`で証明書chainとhostnameを検証する。
groupの指定は交渉の優先案であり、PQC成立の保証ではない。

UID/GID 205の`msd-dns`はlocked、homeなし、shellなし、補助groupなし。
launcherはexec前に降格し、UnboundにはNET_BIND_SERVICEだけを残す。
bounding/permitted/effective/inheritable/ambientを限定し、NoNewPrivsを設定する。
seccomp・filesystem sandboxはこの段階では実装していない。
S03は`/etc/unbound`全体をRO-bindする。
rootが固定profileを`/run/msd-dns/forward.conf`へatomic renameで公開する。
Unbound UIDにこのdirectoryでのfile作成権限を渡さない。

## 状態と書込み

cacheはprocess内だけ、logはrootが開いたRAM fileの64 KiB上限、coreは0。
log満杯のSIGXFSZとbroken pipeを無視し、SDへlogを逃がさない。
初期の時刻待機とDoT失敗時は`DNS unavailable / DNSを利用できません`をconsoleへ表示する。
非特権の監視processはcapabilityなしで、30秒待機ごとに同じCA・TLS条件で
root SOAを直接DoT照会する。少なくとも1 addressが成功すれば利用可能と表示する。
全addressを試す分の時間が待機に加わる。domain単体のbogusはこの判定に使わない。
この表示はtransportの検査であり、全domainの解決を保証しない。
停止・再起動ではcacheを捨てる。通常稼働のSD書込みは追加しない。

root anchorは段1だけ静的DSとする。IANAのXMLとPKCS7署名を検証し、
期限終了の19036を除く20326・38696を収録した。取得と信頼経路の限界は
[実験記録](../experiments/2026-12-08-dns-stage1.md)へ記録する。

## 後続段階

- 段2：全addressが約10秒到達不能又は証明書検証失敗なら、Quad9 8853、
  Cloudflare security 853の順へ切り替える。切替は再起動しcacheを捨てる。
  Quad9への復帰は30秒ごとの連続成功で判定する。連続回数等は段2で固定する。
- 段3：RFC 5011をRAMで追跡し、利用者の操作中だけ/dataへcheckpointする。
  受理済み鍵だけでなくADDPEND、観測回数、timer reset、失効も保存対象にする。
  稼働中の自動SD書込みやunbound-anchorの自動実行は段1へ入れない。

実機LCDの視覚確認、実SDのFTL、RX8130は未確認である。
