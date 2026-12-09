# RAUC更新入口の契約

公開HTTPS入口・同意・中断を扱う。slot・health・版下限の契約は[RAUC更新契約](rauc-update-contract.md)を参照する。

## 入力と処理順序

⑥aの入口は`/usr/sbin/msd-rauc-update install <local .raucb | https URL>`で、別名は作らない。
ローカル入力は通常fileの`.raucb`に限る。
URLは`https://github.com/uist1idrju3i/MSD-Linux/releases/download/<tag>/<name>.raucb`だけを受け付ける。
tagとasset名は英数字・ピリオド・下線・ハイフンに限り、空のtag、`.`、`..`、`latest`、空のasset名は拒否する。
token、query、fragment、percent escape、private release、最新版検索、stdin、旧tar、`--allow-downgrade`は扱わない。
HTTPSではNTS同期を先に確認する。その後はRAM lock、三者照合とtrial拒否、通信前の同意、TLSとCMSを検証する`rauc info`、
署名済み版・size・checksum・manifest hashのRAM保存、版下限検査、署名済み版を示した書込み同意、
`rauc install --require-manifest-hash=<hash>`、両imageの全長readback、trying保存、tryboot要求とする。
同意はローカルでも2回で、各回`y`を入力し、非対話は拒否する。`--test-confirm`は試験に限り両方を承認する。
ローカルbundleだけはprivateなRAM directoryへ全体をコピーする。URLを全量downloadしてからRAUCへ渡す経路は作らない。
readbackはRAMに保存した検証済みmetadataを使い、URLへ再接続しない。
manifestの差替えはRAUCがslotのwriteより前に拒否する。
通信・署名・版・install・readbackの失敗ではtryingとtrybootへ進まず、英日で再実行を案内して非0で終える。
書込み前のSIGINT/SIGTERMは子processの停止を待って終了する。
install・readback中は中断を保留して英日表示し、実行中の段が終わったら非0で終了する。tryingは保存しない。
保留要求がないことを確認後、trying保存開始からtryboot要求までは取消を受け付けない。
この区間は`Finalizing; cancellation unavailable / 確定処理中・中断不可`と表示し、SIGINT/SIGTERMで止めない。
同じ境界をローカルとHTTPSへ適用する。電源断の安全性を、このsignal制御で保証するものではない。
conf・CMS keyringは固定し、infoのdata-directoryだけをRAMへ切り替える。installの作業メモリまでは予約しない。
各段の0%・100%・経過秒と、RAUC callbackの段階・割合を英日併記し、中断可否を表示する。
callbackの割合はRAUC内部の進捗であり、networkの受信率でも転送bytesでもない。
同じinstall段階の割合は下がる値を省き、一度表示したcallbackを終了時に再表示しない。
完了通知を受けてから残りのlogを読み切り、最後の段階名と割合も表示する。
詳細は[更新手順](../UPDATE.md)を参照する。

## 通信と再試行

HTTPSだけはntpdのsys同期を要求する。leapは0/1/2、stratumは1〜15で、選択されたNTS peerが必要である。
kernelのSTA_UNSYNC解除はRTCの条件であり、HTTPSの条件にはしない。
`msd-time-state`がroot所有のRAM状態と生存するntpdを確認し、鮮度切れ・欠損・不正形式・書換え可能な状態を拒否する。
記録秒との差が3を超えれば鮮度切れとする。秒未満は切り捨てるため上限は4秒未満である。
入力の判定後と、同意後のinfo・install開始直前に検査し、通信前に終了75と
`NTS time synchronization required before HTTPS install; wait and retry / HTTPS更新にはNTS時刻同期が必要です。同期後に再実行してください`
を表示する。helperの欠損・読取り失敗も同じ拒否にする。local .raucbにはこの検査を適用しない。
検査後の通信中まで同期の継続を保証するものではなく、TLSの時刻・CA検証は省かない。
状態の公開方法と権限は[時刻設計](time-sync.md#更新との境界)、測定は[gateの実験](../experiments/2026-12-08-rauc-nts-gate.md)を参照する。

TLSは`/etc/ssl/certs/ca-certificates.crt`、CMSは`/usr/lib/rauc/ca.pem`を使う。
TLS groupはRAUC streamingのcurl handleだけに
`SecP384r1MLKEM1024:X25519MLKEM768:secp384r1:X25519:secp256r1`を指定する。
hybridを優先し、非対応の相手へは古典方式を残す。SECLEVEL=2、証明書検証、
cipherとTLS1.2以上の条件は変更しない。
systemのGroupsを変えない理由と実測範囲は[設定の比較](../research/component-options/rauc-tls-groups.md)に記す。
接続済みnetworkと正しい時計を前提にし、接続設定・NTP・proxy対応は追加しない。proxy環境変数は入口で消す。
`use-bundle-signing-time`はCMSだけに作用し、TLSの時計検証を緩めない。
製品patchはredirect先をHTTPSに限り、netrcとredirect先への認証情報転送を無効にする。
Rangeの200と403は直ちに失敗し、全量downloadへfallbackしない。
429はlibcurlで秒数・HTTP-dateのRetry-Afterを読み、最低1秒待つ。指定が30秒を超えれば短縮せず失敗する。
各要求は従来どおり最大5回retryする。失敗後は元のtag URLから手動で再実行し、signed URLを保存・再利用しない。
libcurlには1 byte/秒未満が10秒続いたときの低速上限と、1要求60秒の上限を設ける。
retry・redirectを繰り返しても待ち続けないよう、HTTPSのinfoとinstallは各1800秒を上限とする。
後者は表示と独立したwrapperの監視でRAUC本体へSIGTERMを送り、後片付けのため10秒待つ。
RAUCがSIGTERMで自分の後片付けを行うとは仮定せず、その後に残るprocess groupを停止する。
RAUC既存設定の接続20秒だけでは受信stallと処理全体を制限できないため、この二つを併用する。
期限切れは通常の取消保留と異なり、install中でも停止し、trying保存・trybootへ進まない。
非実行slotは書きかけになり得るがprimaryではなく、次の更新で上書きする。
停止前にmountとdeviceの関係をRAMに保存し、停止後にも調べる。
対象は`/run/rauc/`、`/data/rauc/`、info専用のRAM data-directoryの下にあるRAUCのmountと、
固定名`rauc-verity-bundle`のdm、その下のloop・NBD、およびRAUC自身が開いた関連deviceに限る。
major:minor、dmのUUID、loopのbacking file、NBDのpidを照合し、別のdeviceへ変わっていたら外さない。
mountを深い順で外し、dm、loop、NBDの順に解放し、mountinfoとsysfsで残存を確認する。
外部commandは各5秒、停止の猶予2秒で制限する。lazy unmountやdeferred removalだけを成功とは見なさない。
解放commandの終了値だけでは失敗とせず、最大5秒、1秒間隔で残存を確認する。
所有関係に問題がなく対象が消えていれば、kernelの非同期削除とcommandの失敗が重なっても成功とする。
期限後は通常のprogressを止め、後片付け専用の英日表示へ切り替える。
監視の終了待ちと残存確認の間も、1秒ごとに経過秒数と「中断不可」を表示する。
開始時の「中断できます」は表示し続けない。
NBDはRAUCのdisconnect-on-closeも利用するが、残存時は`nbd-client -d`が使える場合だけ明示的に切断する。
製品にそのcommandがなく、切断済みと確認できなければ、後述の再起動必須として扱う。
後片付けを確認できた場合だけlockを解放し、非0と英日案内で明示的な再実行を促す。
残存・所有関係の不明・後片付けの失敗時は、`Reboot required; updates remain locked / 再起動が必要です。更新はlock中です`と表示する。
この場合もactivateせず非0で終えるが、RAM作業directoryを消さず、lockのfdを専用processへ引き継ぐ。
再起動まで同じlockを保持し、RAM上の`reboot-required`印でも次の更新を拒否する。
再起動後に明示的に再実行する。印の手動削除やlock保持processの停止は回復手順としない。
readbackと確定処理にはnetwork用の期限を適用しない。
試験時だけ`--test-confirm`と`MSD_RAUC_TEST_NETWORK_LIMIT`を併用して上限を1〜1800秒へ短縮できる。
同じ試験optionの下で、`MSD_RAUC_TEST_NETWORK_GRACE`は猶予を1〜10秒へ短縮し、
`MSD_RAUC_TEST_RESOURCE_SYS`・`MSD_RAUC_TEST_RESOURCE_MOUNTS`・`MSD_RAUC_TEST_RESOURCE_PREFIX`はhost fixtureへ切り替える。

⑥aのhost試験とbuild・容量の根拠は[実験記録](../experiments/2026-11-29-rauc-streaming-entry.md)にまとめる。
⑥bの[QEMU予備測定](../experiments/2026-11-30-rauc-streaming-qemu.md)は4時間の許可を超える見積りで中止した。
後に10時間までの許可を受けた[全matrix](../experiments/2026-11-30-rauc-streaming-matrix.md)では、正常系25本と故障4本が成功した。
429はRetry-Afterを識別できず、readback中cancelは測定器の注入失敗を保存し、別IDの追試で成功した。
全条件の受入完了とはせず、破損indexのentryを実際に読んで不一致を検出した経路も未確認である。
実機のfirmware tryboot・電断・LCD表示は未確認である。

[調査の入口へ戻る](rauc-update-contract.md)。以下は移動前の本文です。状態は記録時点のものとして読みます。

## ローカルfile・HTTPS更新の入口

⑥aは二段階同意、署名済みmanifestへのinstall固定、保存済みmetadataのreadbackを共通RAM lock内で行う。
入力制限、処理順序、TLS・retryと中断境界は[更新入口の契約](rauc-update-entry.md)にまとめる。
trying保存開始からtryboot要求までは、ローカルでもHTTPSでも取消を受け付けず、英日で「確定処理中・中断不可」と表示する。
