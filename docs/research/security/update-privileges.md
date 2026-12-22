# 更新時の権限分離と認可

[元の文書](privileges.md)へ戻る。

RAUC streamingの専用UIDと、更新処理を分離しても保つ認可の条件を扱います。

## R04の第一段階: RAUC streamingの専用UID

[users table](../../../board/cardputerzero/users.txt)で`msd-fetch`のUID/GID 201をsystem用に予約します。
passwordはlocked、shellは`/bin/false`です。homeは作成せず、passwdのhome欄は`/`になります。`/data`にhomeやstagingを増やしません。
[外部recipe](../../../package/rauc/rauc.mk)からMesonの`streaming_user=msd-fetch`を渡します。
ROのsystem.confでは`[streaming] sandbox-user`を上書きせず、このbuild既定を使います。
Buildroot標準のhost RAUCはstreaming無効であり、その既定nobodyとは区別します。
passwd/groupは引き続きS03のRO bind対象です。vendorの編集、別downloader、別stagingはありません。

RAUC 1.15.2の[`nbd.c`](https://github.com/rauc/rauc/blob/v1.15.2/src/nbd.c)はroot起動時に
対象userのgroup一覧を取得し、setgroups、setgid、setuidの順に適用します。
専用userに追加groupを与えないので、親のroot/disk groupは継承せず、primary group 201だけになります。
childは既存のPR_SET_NO_NEW_PRIVSを設定します。transportのTLS検証、group優先順、時間・容量上限は変更しません。
非rootの`rauc info`では上流が呼出し元の資格情報を維持するため、必ずUID 201へ再分離する機能ではありません。
製品のsudo経由の更新はroot親からこの分離を使います。

R04で利用者が選んだ方針Bは、標準の製品data treeで次を拒否するものでした。

- `/data`配下への書込み、`/data/home/muromi`・`/data/etc/msd-auth`・RAUC stateの読取り。
- root専用の鍵・LUKS material、root process memoryへのアクセス。
- `/dev/mmcblk*`・NBD等のblock deviceのopen、RAUC keyring/configの書込み。

専用UIDとDACだけの対照では、`/data`の一覧取得と公開ファイルの読取りが可能です。
この対照ではrootが公開の書込み先を作れば、DACだけでは書込みを拒否できません。
`/data` rootのmode・ownerは変更せず、boot時の永続chmodも追加しません。
R04はwriter・認可IPC等を含むためpartially-implementedのままです。

R08の製品パッチは、root起動時にHTTPS取得子のcapability bounding setをUID降格前に空にします。
非rootの呼出しではbounding setを維持します。子はどちらの場合も `NoNewPrivs=1` を設定し、permitted・effective・ambient capabilityがないことを条件とします。
不要なFDを閉じてからLandlockを適用します。
親子ソケットと標準入出力は残し、CA・NSS・resolverの指定ファイルは読取りだけを許可します。`/data`の一覧・読取り・書込みは許可しません。
必須の制限を適用できなければHTTPS取得を開始せず、ローカルの`.raucb`を案内します。共有DAC、ローカル更新、回復の実装は変更しません。
この規則はパスの存在を隠すものではなく、seccompや接続先の制限も追加しません。実測と未確認範囲は[隔離の実験記録](../../experiments/2026-12-21-r08-fetch-boundary.md)を参照してください。
測定条件・拒否操作・未確認範囲は[専用実験記録](../../experiments/2026-12-08-r04-fetch-user.md)へ分けます。

| 処理とソース | 現行の責務・入力 | 提案する最小境界と注意 |
|---|---|---|
| PID 1、[S02msd-data](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S02msd-data)、[S03msd-etc-overlay](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S03msd-etc-overlay) | data deviceの識別、coordinatorによる初期設定・解錠・mount、etc overlay | 初期化専用の信頼処理。device・partitionを固定して検査し、通常userやnetwork parserから任意mount・formatを要求できないようにする。CAP_SYS_ADMINを通常serviceへ広げない |
| [msd-data-partition-grow](../../../board/cardputerzero/rootfs-overlay/usr/sbin/msd-data-partition-grow) | partition tableと容量を読み、最後のdata領域を拡張 | boot領域とdata領域の境界を認可側が検査する。全diskへの書き込み能力を持つため、一般アプリへ実行権限だけを無条件に委譲しない |
| [S10mdev](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S10mdev)、[post-build](../../../board/cardputerzero/post-build.sh) | mdevの起動、sysfs modaliasからmodule load、eventに応じたhook | device作成・module load・hookの信頼処理を分けて監査する。hotplug入力をshellコマンドとして評価しない。module署名はhookとdevice権限の認可を代替しない |
| [keyboard helper](../../../board/cardputerzero/rootfs-overlay/usr/libexec/msd/cardputer-keyboard) | tca8418cの名前を確認し、内蔵keyboardのsymlinkを管理 | input eventは現行root:root 0640のrule。一般アプリへ全input deviceの読み書きをまとめて与えない。読取りでも他の入力の観測、書込みやioctlでは操作の注入等を考慮し、必要nodeと操作を限定する |
| [S01msd-watchdog](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S01msd-watchdog)、[powerfail helper](../../../board/cardputerzero/rootfs-overlay/usr/libexec/msd/powerfail-notify) | watchdog deviceへの定期通知、powerfail時のlogとsync | watchdogはopenしたdevice FDと必要な操作へ限定する案。rootでしかできないかはdeviceのmode・driverごとに確認する。restartとFD closeがrebootを起こす条件も試験する |
| [msd-hwinfo](../../../board/cardputerzero/rootfs-overlay/usr/sbin/msd-hwinfo)、[S97](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S97msd-hwinfo) | sysfs等を読んで状態を出力 | 表示だけなら書き込み権限・network・block deviceを不要にする。取得失敗で他userへ権限を増やさない。read-only診断と設定変更を分ける |
| [msd-update](https://github.com/uist1idrju3i/MSD-Linux/commit/0e8dc74b499d767528fc31199fbab3c2aa2b1cd8#diff-ddd66b0799c17f11ba9622ee5f9fb28ac6af75b4e128d985b3547ff3d48196ec) | archive一覧・展開、署名・hash・version検査、inactive slot書き込み、read-back、try/commit | 解析・認証・書き込みの分離候補。現行は一つの処理であり、署名前のtar解析も同じ権限で行う。特権writerへ任意path・コマンド・環境設定を渡さない |
| [S98ready](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S98msd-ready)、[S99health](../../../board/cardputerzero/rootfs-overlay/etc/init.d/S99msd-health) | ready marker、試験用module load、SquashFS/data mountとmarkerの確認後にcommit | readyの存在だけをsandbox・networkの健全性にしない。試験用起動引数も信頼入力。製品で必須のpolicyをhealth条件に追加する時は、失敗時のrollbackも試験する |

## 更新を分離しても認可を失わない

現行updaterはmemberを4つの通常fileへ制限し、署名とhashを確認してからinactive slotへ書き、read-backします。一方、展開後にimageのsizeを確認するため、取得量・展開量・CPU・作業領域には事前上限とquotaの設計が必要です。署名は、それ以前に実行するarchive parserを保護しません。

新たな分離案では、次を契約にします。自作を始める前に[更新framework](../alternatives/updates.md)の既存の検証・writerと比較します。

1. downloaderのAPI応答や「検証成功」という申告だけでは書きません。認可側は信頼鍵、署名対象bytes、機種、hash、length、更新番号、許可する操作を確認します。
2. path文字列を受け取り、あとでrootとして開き直す方式を避けます。[openat2](https://man7.org/linux/man-pages/man2/openat2.2.html)の解決制限や[FD受渡し](https://man7.org/linux/man-pages/man7/unix.7.html)は候補ですが、同じFDでも内容が不変とは限りません。検証中・書込み中の変更を防ぐ所有権・snapshot等と、実bytesのhash/length照合が必要です。
3. [sealed memfd](https://man7.org/linux/man-pages/man2/memfd_create.2.html)は小さいmetadata等の候補で、全imageを複製すれば512 MiB機器のRAMを圧迫します。上限付きdisk staging、認可側の所有する写し等とも比較し、必要RAM・SD書込み・競合を測ります。
4. UNIX socketなら接続時のpeer credentials等を確認し、渡せるFD、message種別、長さ、状態遷移を限定します。同じUIDや有効な署名だけで全管理操作を許可しません。
5. deviceの判定、inactive slot、連続した処理のlock、write/read-back/fsync、try/commitの正しさを認可側が保持します。parserへ書込み可能なboot device FDを渡せば、分離した意味を失います。

UID、AppArmor、seccomp等を何層重ねても、認可のないIPCが全ての特権操作を代行するなら、そのIPCが境界の抜け道になります。process数を増やすことではなく、侵害されたprocessに何ができないかで評価します。
