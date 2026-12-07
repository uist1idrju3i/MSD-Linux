# Buildroot 2026.11更新候補のWIP引継ぎ

## 最新checkpoint：override撤去の採用後

OpenSSL 3.5.10とcryptsetup 2.8.9のrecipeへの移行、
外部override/hashの撤去はbuild・試験を根拠とするagentの判断で採用した。
利用者の承認と記載した以前の説明は誤り。network実binary未指定のskipは追加実行不要。
以前の区間の未受入れ記述は過去の状態である。
両build、legal-info、暗号host suite、QEMU A/B、成果物、同一NVD比較は再実行不要。

- `buildroot-202611-sdk.md`へ26件中23件の変更範囲とlicense差を記録した。
  14のNEWS原文と固定SDK archiveのmemberをbyte照合した。
- 新旧licenseの宣言と原文を比較した。glibc・binutilsの宣言拡張、
  readline新規、headersの欠測解消を「すべて不変」と扱わない。
- SDK残件はPython、Linux headers、builder。
  ncursesの20250726〜20251231、autoconf-archiveの旧版以後のChangeLogを読了。
  MPC 1.4.0の欠けた節は公式siteのNewsで補完した。
  Pythonは取得済みMisc/NEWSの先頭から432947文字が3.14系列で、
  各最終版・rc・beta・alphaの全項目が未読。小分けに読む必要がある。
  Buildroot本体のhost package履歴も最終照合が残る。
- CSV33行・metadata・SDK証拠archiveを追加。失敗試行4件とskipを保持した。
- R24は実施済みと残件を分離した。全体の完了扱いとHANDOFF撤去はまだしない。

最後にSDK監査、固定版本文の同期、全体検査を完成し、このfileと台帳の参照を削除する。
非WIPの日本語commitを追加して通常pushする。CIは監視しない。

[監査本文](buildroot.md) / [実験記録](../../experiments/2026-12-07-buildroot-202611.md)

採用完了ではない。コンテキストを切り替えても継続できるよう、更新候補と確認済み範囲を保存する。
branchは`devin/1796651421-buildroot-2026.11`。
最新main `e120b6b05f0887ce6da42558d4e4f84d4f466794`はcommit前に取り込んだ。
rebase・force pushは行っていない。追跡差分の保全stashは削除していない。

## 最新checkpoint

既存containerは両方とも終了した。watcher `04f3e4`も終了済みであり、もう待たない。
baselineは終了0。candidateはcompile完了後、post-buildの開発鍵保護で終了2だった。
実験用出力先がGitのignore対象でなかったためで、旧baseline sourceにも同じ保護がある。
ローカルの`.git/info/exclude`へ`/output-buildroot-202611/`を追加し、
既存出力から再開した結果は`candidate-build-resume-01.exit`の0。
保護・製品設定・本番PEMは変更していない。
以降のmakeでは共有cacheを明示する。
`BR2_DL_DIR="$PWD/dl" BR2_CCACHE_DIR="$PWD/.ccache" docker/msd-dev make -C output-buildroot-202611/candidate ...`

- candidate legal-infoは02試行で終了0、hash errorなし。初回は共有download先の
  環境変数を引き継がずarchiveを見つけられず終了2。部分出力も保存した。
- candidate collectorは終了0、新gitlink、26 component、48 license fileを照合。
  24 source archive・patch・builder treeはcollectorでは未収集と明示。
- host signing-digestは14件、失敗0、1 skip。指定した旧比較binaryに0002 patchがなく、
  任意のbaseline digest比較だけskip。署名・検証の拒否試験は成功した。
- PKIは42件、release-signingは46件で成功。初回はPATH内のBuildroot Pythonに
  `_ssl`がなくimport失敗。固定imageの`/usr/bin/python3`で両suiteを実行した。
  OpenSSL・RAUCはcandidate host/binを指定している。
- candidateのQEMU 11.1.3はA/Bとも成功。Aはfresh 422秒・再起動52秒、
  Bはfresh 420秒・再起動51秒。実機確認ではない。
- `comparison-01`は終了0。Imageは19,286,528から19,220,992 bytes、
  rootfsは26,898,432から27,058,176 bytes、sdcardは双方1,241,513,984 bytes。
  rootfs 256 MiB、boot 64 MiBの予算内。
- kernel全差分はcompiler/assembler/linkerの版とGCCの能力検出だけ。
  targetは双方2,645 path、版付きlibraryの10追加・10削除、symlink先10変更。
  種別・modeの変化なし。共通pathのhash変化1,251件はELF 196、module 1,047、
  その他8。全一覧・manifest差分は比較出力にある。
- 同じ新NVDと同じ判定器でSBOM/VEX生成・state・PR gateが終了0。
  VEXのexploitableは149から148、in_triageは4から2。新規findingは0、
  解消findingはhost python-setuptoolsのCVE-2026-59890の1件。
  CPE照合の結果であり、実到達性やSDK内包物の網羅を証明しない。

rawは[checkpoint証拠](../../experiments/2026-12-07-buildroot-202611-checkpoint-03.tar.gz)へ保存した。
次はSDK全中間履歴・license監査の残り、network実binary試験の未指定分、
最終experiment metadata・CSV・台帳・全体検査、override撤去の採否判断である。
受入れは未完了なのでHANDOFFとWIPを残す。compileやQEMUを再実行する必要はない。
以前のSDK資料は一部だけ読んだ状態であり、全件読了として扱わない。

## 以下は03c802f時点の記録

### 当時のbuild状態

| 対象 | container | log |
|---|---|---|
| baseline | `b8285cf67b7d` | `output-buildroot-202611/baseline-02.log` |
| candidate | `d0ebc9739c25` | `output-buildroot-202611/candidate-build.log` |

baselineは終了0を取得した。candidateは引き続きkernelをcompile中である。
どちらも再起動していない。終了event監視のtool shell IDは`04f3e4`。
終了時に同directoryの`baseline-02-docker-exit.json`と`candidate-docker-exit.json`へ
保存する。実際の終了値は`Actor.Attributes.exitCode`を読む。
古いbuildの成功を推定せず、この値と最終logを確認する。

## 次の区間で追加確認したこと

- baselineの実際の終了値は`baseline-02-docker-exit.json`の`exitCode=0`。
- baselineのlegal-infoは`baseline-legal-info-02.log`、終了0。
  hash errorはなく、Buildroot sourceと外部SDK licenseの標準warningは残った。
- baselineの補足collectorは`baseline-collector-01.log`、終了0。
  旧Buildroot `bbbdab36565d4941b6b0449a0eedb5aac8a10c2e`、
  25 component、41 license fileを照合した。
  23 source archive・patch・builder tree・旧Linux headers licenseは未収集のまま明示する。
- baseline legal-infoの初回はrootless DockerのUID指定を誤り、終了2。
  `baseline-legal-info-01.log`に保存した。環境診断でrootlessを確認し、
  wrapperと同じcontainer内UID 0へ直した。product設定を変更した回避ではない。
- baselineの生成済みMakefileはhost絶対pathを持つ。同じ開発image・rootless UID・
  security設定でrepoを元のpathと`/work`の両方へbindするDocker実行を使用した。
  imageは`sha256:b6518c02d3f8f84f45ecbca805b649632ba5687a50a86a6d6b8fb2b6e1c54483`のまま。
- [比較script](../../experiments/2026-12-07-buildroot-202611.py)を追加した。
  自己試験は正常・変更・空・欠落・形式不正・容量超過の3試験で成功した。
  実成果物への実行はまだ行っていない。rootfsの256 MiBだけを機械判定し、
  boot partitionの64 MiBは別途照合する。

candidateの終了値、legal-info、補足collectorはまだない。
以降はcandidate完了を待ち、そのlegal-infoと補足を収集してから、
host-rauc、QEMU、成果物比較、同一NVD、SDK監査の順に進める。
既存raw資料を取得しただけでSDKの全中間履歴を読了したとはしない。

baselineのsourceはa063ec6の独立worktreeである。
新mainとの製品入力差分はなく、開発imageも両者共通なので再buildしない。
candidateはdirty入力で開始し、その後mainを取り込んだ。最終のversion記録と混同しない。

## この段階で確認したこと

- Bootlin 2026.08-1の48 license file・24 source archiveの本文hash照合。
- pins consistency、pinsのhost試験、legal-info補足13試験、rauc-buildroot 33試験。
- main取込み後のpins試験は終了0。OpenSSL採用系列とQEMU known-heldを両方保持。
- 独立出力`hash-check-02`で選択構成の`source`は終了0。rawは`forced-hash-02-tool-output.log`。
- backend/update runnerは終了0。network実binary未指定の7 skip等があり、全実binary試験の完了ではない。
- host OpenSSL 3.5.10にML-DSA-87とSecP384r1MLKEM1024が存在。`openssl-features-03.log`に検査件数2を明記。
- host probe初回のrg欠落と、次のheredoc空実行は失敗・無効試行として保存した。空実行の終了0を成功としない。

SDK sourceから取り出した`toolchain-*`、`review-toolchain-*`はraw資料であり、全部の読了を意味しない。
特にSDK全内包物の中間履歴とlicense宣言の差分の最終監査は未完了。
glibcのlicense宣言が詳しくなり、readline追加、binutilsの宣言にも差がある。
これらを「license変更なし」と一括処理しない。

## 残る受入れ

full buildの終了値、legal-infoとmanifest比較、host-rauc 3.5.10の
signing-digest/PKI/release-signing、実network binary指定の試験、
QEMU test-boot/test-ab、Image/rootfs/sdcardのサイズ、正規化kernel全設定、
全target file一覧、同一の新NVDによるSBOM/VEX比較が残る。
raw CSV・evidence archive・全監査記録の確定、最終版の文書検査も必要である。
OpenSSL/cryptsetup override・hash削除はこの段階では未受入れである。

新NVDは`output-buildroot-202611/nvd/current`。
snapshotは`279868d56a4fb01f19387afe98e643b18c56dba233e1e5995994750f9aec34ab`、
439,995件。古い`dl/buildroot-nvd/current`を現行CVE件数に流用しない。
新snapshotの検証と両側の同一DB利用を確認してから件数を記録する。

legal-info補足collectorはHEADのgitlinkを読む。
新gitlinkを含むWIP commitの後、実際のlegal-info成功後に新SDKの補足を収集する。
過去の出力・core file・無関係なevidenceはstageしない。本番公開PEM・秘密鍵は変更しない。
CIは監視せず、製品判断が必要な失敗ではgateを緩めず報告する。
