# 接続管理の実装順・受入条件と確認範囲

[元の文書](network.md)へ戻る。

比較の結論から実装へ進む順序と受入条件です。検査で確認した範囲は、計画と分けて記載します。

## 実装順と完了条件

以下は未実装機能の計画です。daemonの選定・製品設定・鍵や資格情報の導入は、この比較だけで実施していません。

| 順 | 成果物 | 完了条件 |
|---|---|---|
| 1 | device/firmware/regulatoryの実機記録 | 固定image・module・firmware hash、probe、interface、rfkill、countryと合法なchannelを保存。未確認の無線IC機能を対応済みと言わない |
| 2 | 最小station構成の比較 | 採用方針のwpa_supplicant（OpenSSL）+ dhcpcd(privsep)を基準、udhcpc構成を対照に、依存・license・最終option・size/RAM・CPU・起動を測る。iwdは不採用のため対照から外す。採用方針は決定済みだが、実装・実機確認は未実施 |
| 3 | local登録・保存・復旧手順 | SSID/鍵のlocal入力、所有者・0600等のmode、secret非表示、削除・再設定・電源断・A/B rollbackを確認。永続化は必要pathに限定し、`/data/etc`全体のoverlayでtrust anchorやpolicyを隠さない設計を評価 |
| 4 | 起動順・firewall・権限制限 | 通信前のpolicy強制、profile/filterのattach、非root parserと限定helper、誤設定でもoffline起動・local復旧が可能。既定で不必要な待受なし |
| 5 | IP/DNS/時刻と再接続 | IPv4/v6、lease renew、RA、切断、Ethernet併用、DNSの優先度と消去、RTC不正・時刻同期失敗を確認。daemon二重管理・root hookの入力注入を拒否 |
| 6 | HTTPSと更新取得の独立試験 | 不正CA/hostname/期限、HTTP fallback、悪いredirect、巨大・中断応答、metadata rollback/expiry、間違うboardを拒否。download processはactive slotやselectorへ書けない |
| 7 | 統合試験と公開手順 | 同一の最終revision・binaryで5回以上反復。QEMU/host network namespaceのpacket・負の試験と、実機SD/Wi-Fi/AP・電断試験を分け、基準・失敗・raw結果を保存。オフラインの通常利用とA/B復旧も壊さない |

これらが済むまで「Wi-Fi利用可能」「firewall保護済み」「AppArmorで制限済み」とは記載しません。networkの有効化とGitHub Releasesからの自己更新は別の完了条件です。

## 根拠の保存範囲

URL・固定ref・bytes/hash・失敗試行は[sources.json](sources.json)に保存します。wpa_supplicant 2.12とiwd 3.12の配布tarは、固定Buildrootの`.hash`とSHA-256が一致しました。配布物の照合は、署名の検証・本機互換性・実行確認の代わりではありません。upstream defconfigとBuildrootによる編集後の設定も区別します。

iwd wikiの取得は失敗し、配布tar内のREADME・`src/iwd.config.rst`・`doc/main.conf`で該当設定を確認しました。取得した開発masterのmain.confは固定3.12の証拠に混ぜません。ifupdown-ngのlatest Release API失敗は、保守終了やrelease不存在を意味しません。chronyのsecurityページも取得失敗として残し、文書の取得成功をsecurity監査完了とは扱いません。OpenBSDの設計思想からLinuxのruntime policyへ具体化する検討、全周辺機能・開発CIの代替比較は引き続き残っています。

### 今回実施した検査

出典93件を追加し、取得済みraw bytes・長さ・SHA-256と、記録されたGit blob IDを照合しました。配布tarからの4 memberも元archiveと照合し、既存312件のsource recordが不変であることを検査しています。取得失敗3件を成功へ書き換えていません。

リンク、JIS文字集合、文書サイズ、スキル、サイトの検査と各回帰試験、既存`tests/msd-update/run.sh`のhost試験が通りました。固定開発コンテナーのShellCheck・actionlintとoffline zizmorも通っています。yomiyasuの候補は本文・出典・差分と読み比べて判断しました。既存のサイズ・JIS警告は残ります。これらは文書と既存処理の検査であり、上表のnetwork構成、代替downloader、新規policyの試験ではありません。
