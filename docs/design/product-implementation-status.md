# 製品方針の実装状態

[決定本文へ戻る](product-decisions.md)。各節の「下記」は対応する決定本文の根拠を参照します。

## DNS段3のRFC 5011（2026-12-09）

[決定本文](product-decisions.md#dns段3のrfc-50112026-12-09)のRAM追跡と操作中checkpointは、[#374](https://github.com/uist1idrju3i/MSD-Linux/pull/374)でmainに実装済み。
[最終受入れ](../experiments/2026-12-13-dns-stage3-timefix.md)はfresh A/B各3回と同一diskでの再起動採用が成功した。
初回QEMU失敗1件（548秒）は原因不明として[当時の記録](../experiments/2026-12-09-dns-stage3.md)に残す。
後続のsettime取消通知の失敗はmsd-timeの別branchで修正し、取り込んだ。
根拠は[helper](../../package/msd-dns/anchor.c)。実機・長期rollover・LCD・電源断は未確認。

## DNS段2のprovider切替（2026-12-09）

[決定と根拠](product-decisions.md#dns段2のprovider切替2026-12-09)

状態: [PR #366](https://github.com/uist1idrju3i/MSD-Linux/pull/366)で実装・QEMU A/B確認済み。根拠は[controller](../../package/msd-dns/launch.c)と下記実験。段3の再開後の状態は上節へ分ける。

## kernelの診断入口とtmpfs（2026-12-09）

[決定と根拠](product-decisions.md#kernelの診断入口とtmpfs2026-12-09)

状態: [PR #365](https://github.com/uist1idrju3i/MSD-Linux/pull/365)で実装済み。[fragment](../../board/cardputerzero/linux.fragment)の最終config・QEMU fresh A/B・GPIO6を確認。実機は未確認。

## P1 networkの段階実装と追加決定（2026-12-08）

[決定と根拠](product-decisions.md#p1-networkの段階実装と追加決定2026-12-08)

状態: [#360](https://github.com/uist1idrju3i/MSD-Linux/pull/360)のUID 202/203・RAM設定、[#361](https://github.com/uist1idrju3i/MSD-Linux/pull/361)のNTS UID 204、[#362](https://github.com/uist1idrju3i/MSD-Linux/pull/362)のHTTPS同期gateは実装済み。
Wi-Fi接続・アドレス管理は段階2、明示操作で1件だけ資格情報を保存し解錠後にfirewallの検査を経て接続する処理は段階3で実装した。有線優先でWi-Fiを待機させる方式は、[#385](https://github.com/uist1idrju3i/MSD-Linux/pull/385)で[両回線を併用する方式](network-connectivity.md)に変更した。DNSは[段3まで実装済み](#dns段3のrfc-50112026-12-09)。実機の接続と切替は未確認。

## RAUC streamingの専用UID（2026-12-08）

[決定と根拠](product-decisions.md#rauc-streamingの専用uid2026-12-08)

状態: [PR #359](https://github.com/uist1idrju3i/MSD-Linux/pull/359)で専用UID 201を実装・QEMU確認済み。[#416](https://github.com/uist1idrju3i/MSD-Linux/pull/416)でHTTPS取得子にLandlock、capability削減、不要なFDの閉鎖を追加した。[権限と検証範囲](../research/security/update-privileges.md)を参照。ローカル更新や回復の隔離、接続先制限、seccompの追加はこの変更の対象外。

## 通信前firewallの決定（2026-12-08）

[決定と根拠](product-decisions.md#通信前firewallの決定2026-12-08)

状態: [PR #358](https://github.com/uist1idrju3i/MSD-Linux/pull/358)で実装・QEMU確認済み。根拠は[S35](../../board/cardputerzero/rootfs-overlay/etc/init.d/S35nftables)と下表の実験。実機・将来のreloadは別確認。

## 認証の決定と暗号強化の要望（記録: 2026-12-07）

[決定と根拠](product-decisions.md#認証の決定と暗号強化の要望記録-2026-12-07)

認証の状態: [#355](https://github.com/uist1idrju3i/MSD-Linux/pull/355)で製品へ接続済み。[helper](../../package/msd-data-unlock/auth-main.c)と[passwd・recoveryのQEMU記録](../experiments/2026-12-08-auth-password-recovery.md)が根拠。実機は未確認。
