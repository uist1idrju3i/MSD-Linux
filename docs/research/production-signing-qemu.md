# 署名確認と使い捨てCAによるQEMU受入れ

[本番署名確認](../RELEASE-SIGNING.md#tagを作らない本番署名確認)は検証ログとbundleのSHA-256・sizeだけを公開する。
生成bundleは製品と異なる`msd_cardputerzero-signing-check` compatibleで、一時directory内で検証して削除する。
本番署名checkを端末やQEMUへinstallする経路は作らない。
install・A/B・中断の受入れは、使い捨てML-DSA-87 CAを最初から持つ開発imageと、そのCAで署名した対応bundleを入力とする。
以下はcodeを読んだ結果であり、QEMUは実行していない。既存harnessの引数追加もこの変更では行わない。

## 現在ある経路

| harness・symbol | 現在の範囲 | 外部artifactへの対応 |
|---|---|---|
| [rauc-writer-qemu.py](../../board/cardputerzero/tools/bench/rauc-writer-qemu.py)の`main`・`Probe`・`fixtures` | `--build`、`--output-dir`、`--boot-timeout`。A-normalでinstall、hostがB-trialを別起動してS99確定、B-normal、その後Aへ戻る。内部版100・200・300とdev鍵のfixtureを生成する | install→他slot→mark-goodの土台。ただし`/sbin/reboot`は記録用stubであり、自動firmware trybootではない。外部bundle引数はない |
| [rauc-backend-qemu.py](../../board/cardputerzero/tools/bench/rauc-backend-qemu.py)の`main`・`Inspect`・`failure_run` | `--build`、`--output-dir`、`--boot-timeout`。A-normal、B-tryboot、B-normal、health失敗時のkernel rebootと復帰を検査 | 実bundleのinstallはしない。slot・trialをhostが指定する。中断install後の回復試験ではない |
| [rauc-streaming-qemu.py](../../board/cardputerzero/tools/bench/rauc-streaming-qemu.py)の`run`・`validate` | actionは`prepare/seed/indexes/run/matrix`。`--build`、`--fixtures`、`--output-dir`、`--seed`、`--variant`。`cancel-install`・`cancel-readback`・`disconnect`等で旧primary、下限100、trying未設定、資源解放を検査 | 中断後の同一guest内の安全状態まで。reboot後の回復やmark-goodまでは検査しない。署名bundleはfixtureの`full.raucb`等、版200に固定 |
| [rauc-pki-qemu.py](../../board/cardputerzero/tools/bench/rauc-pki-qemu.py)の`main` | `--base`、`--output-dir`。`images/msd-update.raucb`の正常・改変版へtargetの`rauc info`を実行 | 署名検証だけ。install・slot切替え・mark-goodはしない。既定bundle pathの変更か`--bundle`追加が必要 |
| [test-boot.sh](../../board/cardputerzero/qemu/test-boot.sh)・[test-ab.sh](../../board/cardputerzero/qemu/test-ab.sh) | diskを位置引数、`OUTPUT_DIR`、`KERNEL_IMAGE`、`DTB_IMAGE`等で指定し、A又はBの起動を検査 | bundleを受け取らず、installもしない。単独の成功を更新受入れに読み替えない |

既存harnessの組合せには、外部の署名bundleをそのまま受け取り、
install→slot切替え→mark-goodと、中断install→reboot→回復を通す完成済み経路はない。
特にstreamingのcancelとbackendのhealth失敗を足しても、中断installからの回復を実測したことにはならない。

## 次に必要な外部入力mode

1. writerに、未実装の`--bundle`・`--image`・`--initial-version`相当を追加する。
   使い捨てCAで作った対応image・bundleのCOMMIT・hash・CAを照合する。本番check artifactからはbundleを取得できない。
   `--build`が現在要求するtarget tree・host tools・Image・DTBはunsigned artifactだけでは全部そろわない。
   同じsourceのbuild出力を用意するか、diskのboot/rootfs partitionから抽出するmodeとkernel/DTB指定を追加する。
   別版のkernelやrootfsを混ぜて「対応image」としない。
2. 入力imageの公開CAを保持した隔離imageの**コピーだけ**をseed化する。
   実行中の内部番号と永続下限を署名bundleより小さい正整数へそろえる。
   同版install、未来の下限の人工設定、版比較の無効化はしない。
   imageの書換え範囲とhashを記録し、元imageを変更しない。
3. fixture生成を迂回し、外部bundleを再署名・改変せずguestへ渡す。検証にはimage自身のkeyringを使い、harness内で別のCAへ交換しない。
   `Probe`の100/200/300、`next_version = self.version + 100`、fixture専用boot marker、
   計測用wrapperと固定promptへの依存を、署名manifestから読んだ番号と製品の状態検査へ分ける。
   install後のreadback、inactive slotだけへのwrite、tryingを確認してからguestを再起動し、
   QEMUではhost指定のB-trialでS99のmark-goodと下限上昇、続くB-normalを検査する。
4. 中断系はstreamingの段階検知を再利用し、同じ外部署名bundleに対するinstall中・readback中へ中断を注入する。
   cancel処理とQEMU強制終了は別caseにする。終了の再現可能な地点、slotと下限、書込み済み範囲を記録する。
   同じdiskコピーを再起動して旧slotが起動し、未確定slotをgoodにせず、下限・lock・mount・readback markerが
   回復可能な状態であることを検査する。必要なら明示的な再installまで確認する。

本番CA・CMS署名の検証と、初回SD imageの認証は別である。
QEMUのslot指定はPi firmwareのtrybootの実機確認ではなく、SIGKILLもSD電源断そのものではない。
LCD・keyboard・I2C・GPU・実機の電源断はこの調査では未確認である。
