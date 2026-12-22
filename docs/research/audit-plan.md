# 2026-12監査後の実装PR計画

[roadmap](roadmap.md) / [残件CSV](pending-work.csv) / [調査索引](../../RESEARCH.md)

## 範囲と現在地

2026-12-07の非公開監査`remaining-and-decisions.md`のA/Bと`pillars-crypto.md`のC1〜C4を、公開できる計画へ反映する。読取り基準は`ee661c7d27392af886367ebb688fdbf40ca63bee`。この文書の追加ではcode、設定、依存、imageは変えず、build・QEMU・実機試験を行わない。監査原本や記憶の私的な場所、過去会話の全文は公開しない。

P0-1は[PR #343](https://github.com/uist1idrju3i/MSD-Linux/pull/343)で台帳と決定を同期済み。実装済みのRAUC・floor・HTTPS入口、LUKS2+Btrfs、built-in zramを再導入する計画にはしない。Q1〜Q3は[暗号の表](security/crypto-strength.md)へ、C1は[検証計画](security/verification.md)、C2は[選定の不足](alternatives/selection-gaps.md)、C4は[compile optionの不足](component-options/audit-gaps.md)へ置く。

認証、fetchの専用UID、firewall、networkの専用UID、NTS、HTTPS同期gate、DNS段3、承認済みのkernel強化を実装した。Wi-Fiの接続・アドレス管理、資格情報の明示保存、有線との併用も実装済み。現在の状態は[実装一覧](../design/product-implementation-status.md)、各PR・file・実験の対応は[残件CSV](pending-work.csv)のR02〜R08/R17を参照する。下表は当初の分割・依存と受入条件の記録であり、実機受入や全経路の隔離が済んだことを示さない。

## 優先順位と依存

規模は小=局所変更、中=複数部品、大=状態機械・複数PR。「host可」は実装とhost回帰までを指し、製品・実機の全受入の完了ではない。PR番号は計画の識別子で、GitHubの番号ではない。

| PR | 対応R・内容 | 先行条件・分割 | 規模・hostで閉じる範囲 |
|---|---|---|---|
| P0-1 | R01/R05/R09〜11/R25/R37/R41/R45。台帳・決定・READMEとwrite記録の同期 | #343で反映済み。本Dは残った計画の記録 | 小・文書のみ |
| P0-2 | R02 PR2とR03。root lock、muromi、初回password、sudo、shadow/home永続化、S03 allowlistと旧dataの拒否・移行 | P0-1。R02/R03を同じ境界設計で進める。一般service分離はP0-4 | 大・実装/host可、製品login・復旧の受入は別 |
| P0-3 | R10/R41。PKI/CMSのhost成立確認と移行契約、旧rootの交換・失効 | Q1のhost署名失敗は保持し、追加決定でRAUC digest指定patchとML-DSA-87/CMS SHA-512への直接移行を実装。root CAも新調し旧端末はSD焼き直し。Q2のTLS設定は別PR、Q3は現状維持 | 中〜大・host可。本番鍵・配布運用は管理者 |
| P0-4 | R04/R08。探索・通信parserと認可writerの分離、専用UID、固定FD/device/argv、profile・capability | P0-2。RAUCのwriterを再実装しない。検証済みbytesと実入力を認可側で結ぶ | 大・実装/host可 |
| P0-5 | R07。通信開始前の既定拒否、IPv4/IPv6、失敗時停止と復旧 | P0-4。policyが読めない時に通信を始めない。R05/R06へ接続 | 中・隔離したhost拒否試験まで可 |
| P1-1 | R05/R06。wpa_supplicant(OpenSSL)+dhcpcd、資格情報・station・再接続、RAM lease/DUID/DNS、RTC/NTPと信頼時刻 | P0-4/P0-5。時刻未確定で更新を許可しない。選定をiwdからやり直さない | 大・実装/host可、Wi-Fi実機接続は別 |
| P1-2 | R09/R10/R11。Release一覧探索・版選択、容量/競合、freeze・鍵交代・失効とmetadata | P0-3/P0-4/P1-1。明示URLとlocal入口を再利用。TUF追加の要否・範囲を先に決める | 大・実装/host可、live保護/Secretは管理者 |
| P1-3 | R03/R13/R16/R36/R37。常時rw・Btrfs transactionのwrite窓、緊急sync/ro・表示、標準RAUC statusの位置付け | P0-2。write規則の判断後に局所実装。任意のRO rootfs読取り検査は別小PR、dm-verity/FEC接続はhashと信頼起点の判断後 | 中〜大・software可、実SD/電断は別 |
| P1-4 | R45。Ruby系対話tool、かなの範囲、font/console、Wi-Fi・設定・検査UI | P0-2と各機能のAPI。runtime最終選定前に比較し、bootのC helperと分離。秘密をlog/stateへ出さない | 大・設計/実装可、実LCD・復旧操作は別 |
| P1-5 | R22/R23/R24/R26/R27。SBOM/実ELF/依存/source/notice、OCI全stage/arm64、Actions dist bundle/runner | 収集→対応付け→未照合/取得失敗→権利確認。P2-1前に現在値を保存。attestation範囲の判断を分離 | 大・主にhost可、法的/live条件は管理者 |
| P2-1 | R24。OpenSSL 3.5.10、Buildroot 2026.11.x→2027.02 LTSを別PRで更新 | 現行固定版の証拠保存後。間の全changelog、新option/既定値の採否、kernel/driver互換を照合 | 中〜大・build/host可。本Dは更新しない |
| P2-2 | R17/R18/R21。compile/不要機能をpackage別に整理・変更 | C4の4段階（棚卸し→[実効引数](component-options/stage2.md)→[削減候補の検証](../experiments/2026-12-18-t57-stage3-reduction.md)→最適化）。LTO/-O2を一括採用しない | 中〜大・静的/host可、速度採用は同条件測定後 |
| P2-3 | R19〜21/R25/R28〜35/R38〜40/R42/R43。共通計測器、必要な代替比較、CI総費用、文書/公開導線、約束監査と振り返り | R30の観測contract→必要な比較→索引→R33最終監査→R34/R35。未採用init/Yocto/SSHを必須に戻さない | 中〜大・主にhost可、外部設定/実機の証拠は別 |

R12〜R16等の実機/QEMU受入をこの実装計画で代用しない。R44は上の機能、鍵/配布運用、完全性監査と実機gateを別々に確認し、hostだけでrelease可とはしない。CSVの`depends_on`はR間の関係、同一PR内の協調や段階依存はこの表と`next_step`に記す。R02/R03の同時設計を循環依存へ変換しない。

## 決定の漏れと履歴の扱い

| 監査Bの論点 | 現行の扱いと残す作業 |
|---|---|
| R02の7決定、LUKS/PIN/RAUCの実装状態、Ruby/かなのID | P0-1で記録済み。R02の製品実装はP0-2、対話toolはR45/P1-4 |
| 暗号強化、DEFAULT groups、ML-DSA移行の順序 | Q1〜Q3で具体化。既承認のPIN、sudo、Wi-Fiを再承認待ちに戻さない。追加の未判断項目は暗号表に分離 |
| Asia/Tokyo、timedatectlなし | 設定済み。[timezone](component-options/timezone.md)を参照。RTC/NTPの信頼初期化はR06に残す |
| zramの=y対=m、seed、entropy | built-in/zstd・遅延起動とseed非保存は実装済み。同等比較・実機entropy/thrashは未確認。hwrngがあるだけで品質確認済みとしない |
| volume key交換と旧passwordless | 2026-11-26の決定で旧方針を廃止。未実装として復活させず、既存PIN/recovery/slot交換を維持する |
| boot画面の英語例外（タスク9） | [write規則](../design/write-policy.md)のboot例外は記録・実装済み。起動後toolの英日併記まで免除しない |
| LUKS+Btrfsと旧ext4、RAUCと旧msd-update | 古い実験を履歴として保持。旧format/fsck/resize/writerの復活を残件にしない。e2fsprogsの残りは依存・救援用途の棚卸しへ |
| SD writeの未対応 | 常時rw、自動transaction、powerfail表示、statusのmkdir、cold/warm/corrupt indexの量を分離。段階progressと真のnetwork/image byte率も区別する |
| rootfs読取り検査 | RAM log/lock、SD write禁止、英日progressと中断、EIO/欠測の失敗化を設計。FEC修復保存やbackground再生成は勝手に追加しない |
| 供給網と公開 | collector/署名jobの存在を全source/権利・実asset・live保護の確認完了とはしない。Cloudflare Analytics/CSP例外は維持し、実配信は別に確認 |
| 全約束・全成果物 | 指定の過去会話と記憶の照合は全session監査ではない。R33/R43/R44を閉じず、出典・名称・引用・licenseと未取得artifactを追跡する |

## 設計の柱との対応

READMEの「すぐ使える」はR17〜20/R29/R30、「電源断で壊れない」はR03/R13/R16/R36、「更新に失敗しても戻れる」はR01/R09〜12/R37へ接続する。「ハードウェアをすべて使える」はR14/R15/R39/R42、「費用に見合うセキュリティ」はR02〜08/R10/R11/R22〜24/R36/R41、「検証できる」はR21〜35/R43/R44で扱う。性能、設定の存在、実効policy、実機動作は別々に証明する。
