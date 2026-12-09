# RAUC導入のPR分割と確認範囲の履歴

[親文書へ戻る](rauc-update-contract.md)。条件・理由・失敗記録を含め、本文を節単位で移しました。

## 範囲と状態

利用者が承認したRAUC導入計画を、後続PR②〜⑦の受入条件として固定する。
PR①で固定した契約に観測結果と利用者判断を追記した文書である。
②ではRAUCとhost-rauc、必要なkernel設定、RO設定の配置を実装した。
③ではcustom backend、read-back helper、S99のhealth連携を実装した。通常起動とshutdownからRAUCは呼ばない。
④aではP-256のoffline発行script、dev/releaseのCA配置、dev署名bundleと週次の期限通知を実装した。
④bで公開証明書とproductionのSecretを接続し、release workflowをRAUC署名だけにした。旧版の端末はSD imageを焼き直す。
⑤aで内部版・永続下限・読取り専用boot情報のhelperとhost試験を追加した。
⑤bでローカルbundle用の更新入口を有効にし、RAUCを唯一のwriterとした。
旧msd-update・Ed25519公開鍵・旧version path・tar生成・S99旧経路は撤去した。
S98、S99、初回/data初期化の下限initも接続した。⑥aで公開Release assetのHTTPS入口を追加した。性能・故障注入の行列は⑥bで利用者の確認後に別PRとする。
現在の入口は`msd-rauc-update install <local .raucb | https URL>`である。
入力の制限・同意・通信・中断は[更新入口の契約](rauc-update-entry.md)に従う。
⑤bのdev署名による受入範囲は[writer切替えの記録](../experiments/2026-11-29-rauc-writer-switch.md)を参照する。
固定対象はBuildrootが収録するRAUC 1.15.2である。
既存の[framework比較](../research/alternatives/updates.md)、
[配信比較](../research/alternatives/update-delivery.md)、
[adaptive調査](../research/alternatives/update-delta.md)を根拠として再利用する。
②の検証条件と結果は[Buildroot統合の記録](../experiments/2026-11-28-rauc-buildroot.md)を参照する。
③の新規target buildと、計測用DTBによるA通常・B確定・B通常・health失敗の結果は、[backendの記録](../experiments/2026-11-29-rauc-backend.md)を参照する。
通常起動のS99とget操作はSD書込み増分0 bytesだった。mark-good時のSD合計は349,184 bytesで、既存bootstateは23から22 bytesへ変わり、新規fileはなかった。
これはinstall履歴のない測定用状態の結果であり、以後のinstallがRAUCのstatusやindexを作らないという保証ではない。実firmwareのtryboot・実SD電断・表示は未確認である。
それ以外の計画を、build・QEMU・実機で合格した結果とは扱わない。

## 配信・adaptive・Phase A

GitHub Releasesへbootとrootfsを含むfull `.raucb`を置き、
⑥aではRAUC自身のstreamingで必要部分を取得する。targetのinstall・adaptive再利用の受入は⑥bに残す。
RAUCへ渡す前にcurlで全量downloadする構成を、streamingの合格と数えない。
署名CAとHTTPSのTLS CAを分け、redirect先へ認証情報を漏らさない。

Phase A PoCは⑤の最初に行い、**実RAUC 1.15.2**で次を確かめる。

| 条件 | 必須の観測と判定 |
|---|---|
| Release assetのredirect | 初期URLからassetまでの経路、TLS検証、Rangeと再要求、headerの伝播を記録 |
| HTTP 206 | 実際のRAUC要求と応答範囲・byte数を取得。以前のcurl観測で代用しない |
| signed URLの期限切れ | 転送途中で失効させ、再解決・再接続又は明示失敗を観測。壊れた候補をactivateしない |
| 429 | Retry-After、再試行の回数と上限、中断表示を記録。無限retryや黙った成功は禁止 |
| 切断・再接続 | 認証・入力verityを維持した再開又は明示失敗を観測。再起動後の再開と同じ保証にしない |
| Range拒否・200応答 | 既定は失敗。full-downloadへ自動変更しない |

full-download fallbackは、全量と一時領域の容量検査、保存先の書込み規則、
利用者の明示同意、異常時の非activateを満たす別経路としてだけ許す。
現時点でfallbackを実装済みとは扱わない。

### Phase Aの観測済み事項と残件

[2026-11-23のstreaming PoC](../experiments/2026-11-23-rauc-streaming-poc.md)では、
host上の実RAUC 1.15.2の`info`とlocalhostの模擬HTTP serverを使い、各条件を5回試した。
`install`は実行していないため、製品のinstall経路全体の合格とは扱わない。

| 条件 | 観測した事実 | Phase Aの状態 |
|---|---|---|
| Range拒否・200 | RAUCは非0で失敗し、full-downloadで成功するfallbackは行わなかった | 既定失敗の契約に適合。server側の送信量は0ではない。RAUC側の受信量は集計が得られず未計測 |
| redirect・206 | 302後に206を取得し、CMS検証済みで終了0 | 模擬serverで確認済み。実GitHub assetの観測とは分ける |
| 切断・再接続 | 一度の切断後に再接続し、同じ8-byte Rangeを再要求して検証成功。毎回切断では上限後に失敗 | 確認済み。残り4 bytesからのresumeや再起動後の再開は未確認 |
| 429・Retry-After | 指定3秒に対し次要求は約1.0秒後。一度だけなら回復、継続時は5回retry後に失敗 | OPEN。Retry-Afterを遵守していない |
| 期限切れsigned URL・403 | 同じobject URLを5回retryして失敗。元URLの再解決や新しい署名queryの取得は観測せず | OPEN。再解決による回復は未実装 |
| activation | 全試行でbackendのset-primary/set-state呼出し0、架空slot・状態fileのhash不変 | `info`試験で確認。実slotや実/dataへのwrite量の証明ではない |

429への対応は、wrapperによるbackoff、RAUCへのpatch、現挙動を制約として受容する案から選ぶ。
403への対応は、wrapperがURLを再解決してRAUCを再実行する案と、RAUCへのpatchを比較する。
いずれも未決定であり、wrapperの停止・再実行やpatchの安全性を確認済みとはしない。

Phase Aには`install`、adaptiveのblock再利用、端末側index生成・再生成のwrite量、
実GitHub Release assetのredirect・206・期限切れ挙動の観測が残る。
bundle作成時のindex生成を、端末での再利用やwrite量の測定に読み替えない。

hash indexは4 KiB blockごとのSHA-256を持ち、RAUCの
`data-directory`配下、すなわち`/data/rauc`内へ置く。
index生成・再利用・破損時の再生成に伴うread/write量を別々に測る。
hash一致の候補blockも読取り検証し、古いindexだけを根拠に信用しない。
backgroundのindex再生成や起動ごとの再生成は行わず、同意された更新のprogress区間内に限る。
adaptiveは転送を減らす仕組みであり、SD writeも同率で減ると仮定しない。

## PR②〜⑦の範囲と受入条件

④cのwriter切替え・排他と、⑦の移行後の整理は⑤bへ統合する。④cと⑦を独立したPRには分けない。

| PR | 範囲 | 受入条件 |
|---|---|---|
| ② Buildroot統合 | 固定RAUC、host-rauc、network・streaming・JSON、非常駐構成、必要kernel設定、RO設定と公開CAの配置準備 | Meson最終値・依存・uid・NBDのconfigを採否表と照合。vendorを編集せずbuild。license/SBOM、常駐なし、defaultのidle writeを確認。ENGINE強制はOpenSSL削減と別件 |
| ③ custom backendとhealth | slot三者照合、read-back gate、trying、mark-good、bootstate、電断後の読取り解釈、S99連携 | get-primary/get-state/get-pendingのwrite 0、照合異常の拒否、各保存失敗、冪等な再実行、health失敗時非確定をhost試験。実firmware trybootは実機待ちと明示 |
| ④a PKIの準備 | offline CAの手動発行、P-256評価、dev署名bundle、公開CA配置と週次期限通知 | hostの正負対照とtarget info、容量・生成時間を検証。本番鍵は未登録、writerは旧方式のまま |
| ④b release署名 | 公開証明書・productionのSecretとRAUCだけの署名workflow。旧版はSD焼き直し | root秘密鍵を渡さず、公開CAとleafの対応、秘密鍵の保管境界を検証。端末の旧経路は残す |
| ⑤a 版下限の部品と試験 | RO内部版の新path、永続下限とboot情報のhelper、host試験 | S02・S98・S99・boot coordinator・更新入口には未接続。msd-updateと旧公開鍵を残す。無書込み照会・単調な下限・中断境界をhost試験 |
| ⑤b ローカル更新入口と旧経路の撤去 | ローカルbundle用の更新入口、RAUCだけのwriter、排他・下限・回復・表示の接続。旧command・公開鍵・S99旧経路と残るtar・CI経路・操作文書を整理 | 旧版・同版・旧入力の拒否、中断と復旧、RAUCだけがwriterであることを検査。旧版はSD焼き直し。tryboot・実SD電断の実機証拠をQEMU結果で代用しない |
| ⑥a HTTPS入口・streaming・表示 | Phase Aに続く公開assetのRange取得、二段階同意、manifest固定、英日progress/cancel。製品buildと容量比較 | hostでHTTP異常と非activateを検証。無断fallbackなし。QEMUはtest-bootだけとし、installの受入とLCDは未確認 |
| ⑥b QEMU測定 | 利用者の確認後、別PRで下表の比較と故障注入、証拠保存 | baselineと候補の同条件・各5回・A/A、生値と失敗を実験記録へ保存。容量・RAM・時間・取得量・write量を比較し、未測定を埋めず利用者へ報告 |

### QEMU測定の試験行列

| 条件 | 必須の測定・不変条件 |
|---|---|
| full対adaptive | 同じboot/rootfs、配信経路、圧縮、機種・版で各5回。変更なしA/Aを含める。順序・cache条件を記録 |
| index cold / warm / corrupt | create・reuse・破損拒否又は再生成を分け、index自身とslot/statusのwrite byte数を測る |
| 悪署名・誤CA | p1、p2/p3、p5/p6、p7 `/data`のwriteが全て0。RAUC service起動など事前writeと混ぜず、認証開始前からblock traceを採る |
| 境界ごとの中断 | 認証前後、index保存、各image write中・同期後、両read-back間、trying保存、tryboot要求、health前後、p1と/dataそれぞれの確定直前直後を注入点にする |
| HTTP異常 | redirect、206、期限切れURL、429、切断・再接続、Range拒否・200をRAUC自身で再現。取得byte・再試行・非activateを記録 |
| 状態異常・領域不足 | bootstate/status/index破損、p7満杯、fsync/rename失敗、slot容量不足、cmdline/DT/root不一致。曖昧な成功を返さない |
| 費用とidle | binary・image・依存容量、peak RAM、起動時間、経過時間、読取り・取得・block writeを分ける。background writerの有無も観測 |

QEMUのblock traceとprocess停止による故障注入は、実SDのFTL・flush・物理電断ではない。
GPU firmwareのtryboot、LCD、実SDでの電源断・復旧は実機専用の受入試験とする。
実験は[experiment-record手順](../../.agents/skills/experiment-record/SKILL.md)に従い、
commit・設定・入力hash・binary・反復・失敗試行・証拠取得方法を保存する。
