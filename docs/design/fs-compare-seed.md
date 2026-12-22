# fs-compare-v2のseed契約

[試験器の使い方](../../board/cardputerzero/tools/bench/fs-compare-v2/README.md)へ戻る。

## 対象と未確認の範囲

seedはPINを設定し、外側の`/data`をLUKS2+Btrfsで初期化した8 GiBのraw imageである。
比較対象のfilesystemやworkloadは、seedの生成時には動かさない。
通常用の`full`と、DTBを加工する`smoke`を分ける。20 base、B5、variantごとには生成しない。
製品のrootfsや更新経路へseed用hookは入れない。検査scriptは生成時にはguestのRAMへ送り、
測定時には従来と同じ使い捨ての実験用rootfsにだけ追加する。

PR3の確認はfake launcher・serial・QMPを使うhost試験までとする。
実QEMUでの初期化、overlay解放、clean unmount、cold bootは未確認である。
実際の生成・起動は利用者が別に指示した後に行う。host試験の成功を、これらの成功と扱わない。
LCD、keyboard、I2C、firmware tryboot、実機の電源断も確認範囲外である。

## 保管

seed storeとcredential storeは、repository、build出力、run、archiveとは別の永続storageに置く。
storeのdirectoryは0700、同じUIDの所有とする。containerを使う場合は別volumeを明示的にmountし、
hostとのUIDを合わせる。暗号化したhost storageでのcredential保管を推奨する。

完成したseedのdirectoryは0500、各fileは0400にする。読取り専用の0444も検証では認める。
内容を変更して同じIDを再発行してはならない。rootや所有者による意図的な権限変更を防ぐ仕組みではない。
その強制が必要な環境ではseed storeをread-only mountする。

master credentialは乱数PINとrecovery keyを含む0600のregular fileで、file名は`ID.json`とする。
manifestの`credential_ref`には不透明なIDだけを書く。値、値のhash、保管先の絶対pathは書かない。
masterは試行後も残し、試行ごとにarchive外の0700 directoryへ0600の作業用copyを作る。
試行の正常終了、失敗、INT・TERM・HUPでは作業用copyだけを削除する。
SIGKILLやhost停止では残る可能性があるため、再利用せず利用者が削除する。
unlinkはstorage上のbyteを物理的に消去する保証ではない。

## buildの由来と承認

`fs-compare-build.sh`はbuild開始時のsource・Buildroot commitを記録し、終了時に変化がないことと、
生成したconfig・kernel・DTB・rootfs・SD・workload・replay-logのhashを記録する。
既存artifactやinstall済みpackageがある出力は、同じsourceの有効なprovenanceがなければ再利用しない。
由来のない既存imageを、後から現在のHEADでbuildしたものとして登録してはならない。
この記録は信頼するlocal buildの証跡であり、第三者による署名付きattestationではない。

新しい入口は`board/cardputerzero/tools/bench/fs-compare-v2/seed.py`である。
以下は承認後の手順であり、PR3で実行するcommandではない。

```sh
python3 "$V/seed.py" plan --output-dir "$OUT" \
  --build-provenance "$OUT/fs-compare/build-provenance.json" \
  --profile full --seed-store "$SEED_STORE" \
  --credential-store "$CREDENTIAL_STORE" --out full-plan.json
python3 "$V/seed.py" create --plan full-plan.json --confirm-plan-sha256 "$APPROVED_PLAN_SHA256"
```

`V`はこの入口のdirectoryである。`plan`はbuildもVMも起動しない。
利用者はplanの入力・保管先・予定する起動を読み、表示されたhashを確認してから`create`へ渡す。
source、tool、artifact、planが変われば、その承認は使えない。`smoke`も別にplanを作り承認する。
生成の承認には通常のpreflight smokeや比較試行の実行を含めない。

## 生成と固定

1. 承認済みSD artifactの独立したcopyを作り、copy元のhashと照合して8 GiBへ拡大する。
2. 共通のSession/Captureで初回PIN設定・再入力・recovery keyの取得と照合を行う。
3. readyとloginを待ち、kernel、LUKS2、Btrfs、mount、版下限、slot、partitionを検査する。
4. `/data`は`etc`と`rauc`だけ、`etc`は空、`rauc`は版下限と既知のbootstateだけを認める。
   `/data/fs-compare`、未知のfile、pending、recovery-only、未知の状態を拒否する。
5. dataを同期し、`/etc`配下のmountを深い順に解除する。その後で`/etc`のbind、overlay、
   `/data`の順に解除し、mapperを閉じる。probeと解除処理は、成功のmarkerと終了値0の両方を
   必須とする。QMP quitだけをclean unmountの証拠にしない。
6. QMP quit・終了0・process回収の後にcandidateをhash化し、読取り専用にする。
7. candidateから別のcopyを作り、同じPINによるcold bootと同じ状態を確認してclean unmountする。
8. manifest・証跡を同期してから、store内でdirectoryをrenameして公開する。

待ち時間は、認証を含む起動900秒、root確認とhelper転送120秒、probe 900秒、解除120秒。
期限切れとprobe・解除処理の異常終了を区別する。
根拠は[seed生成の調査記録](../experiments/2026-12-23-t22-seed-harness.md)を参照。

途中の`.creating-ID`をreadyとして使ってはならない。失敗時はcredentialとimage等を除去し、
検査済みのlogだけを`.failed-ID`へ残す。未認証・中断・秘密の再出力があるtranscriptは非公開にする。
SIGKILLによる残存物は自動的に昇格させない。利用者がprocessを確認してから別途処理する。

## manifestと照合

schemaは`fs-compare-seed/1`である。必須fieldの欠損、重複、型違い、未知schemaを拒否する。

| field | 内容・取得元 |
|---|---|
| `build` | build provenance。source、Buildrootのcommitと版、生成済みconfigと各artifactのhash |
| `harness` | driver、probe、設定表、workload source、QEMU共通helper等のfile別hash |
| `boot` | 実投入DTBのhash、QEMU・fdtput binaryのpathとhash。profileの加工も固定 |
| `image` | 完成seed全体のSHA-256とbyte数。全partitionの内容を対象とする |
| `facts.kernel` | guestの実際のkernel release |
| `facts.partition_table`・`partitions` | MBR識別子、sector size、7 partitionの番号・start・長さ・type |
| `facts.rootfs` | guestで読んだA/B rootfs partition全体のhash |
| `facts.luks` | LUKS2 UUID、ready label、PIN slot 0とrecovery slot 1 |
| `facts.btrfs`・`mount` | Btrfs UUID、xxhash64、Data/Metadata DUP、実際のmount option |
| `facts.version`・`slots` | imageの版、版下限の内容、current/primary、tryboot、A/B状態、bootstate |
| `proofs` | 初回とcold cloneの認証・unmount・QMP終了・回収・logのhashを含む証跡のhash |
| `creator`・`approval` | 生成側commit、UID、作成時刻、承認したplanのhash |
| `credential_ref` | masterを引くためのIDだけ |

manifestはimage hashを持つ。manifest自身のhashは生成結果と別管理のcatalogで固定する。
imageへmanifest hashを書き戻す循環参照にはしない。

```sh
python3 "$V/seed.py" verify --seed "$SEED_DIRECTORY" \
  --expect-manifest-sha256 "$MANIFEST_SHA256" --output-dir "$OUT"
```

`verify`はVMを起動せず、暗号化領域をmount・解錠しない。
seedを認定したguest証跡とimage全体のhashを照合するもので、hostからの独立したguest再検査ではない。
実際の各試行でも、guest側で同じ条件を確認してからworkloadを許可する。

## cloneと試行

`clone`は開始前にmanifestとimageを検証し、可能ならreflinkを使う。
通常copyへfallbackしても、容量の見積りを小さくしない。hardlinkや差分backing fileは使わない。
新規のprivate directory内にしか宛先を作らず、既存宛先、alias、copy不全、hash不一致を拒否する。
`--copy-mode reflink`では未対応filesystemを理由に通常copyへ切り替えず失敗する。

```sh
python3 "$V/seed.py" clone --seed "$SEED_DIRECTORY" \
  --expect-manifest-sha256 "$MANIFEST_SHA256" --output-dir "$OUT" \
  --destination "$PRIVATE_RUN/sdcard.img" --receipt "$PRIVATE_RUN/seed-origin.json"
```

QEMUにはseed原本を渡さず、この独立copyだけを渡す。driveや追加引数の危険なoverrideを拒否する。
LUKS2/Btrfs UUIDはcloneでも保持する。clone同士をhostで同時にmountしない。

catalogには`schema`と`profiles`を書き、`profiles.full`と`profiles.smoke`にそれぞれ
`directory`の絶対pathと`manifest_sha256`を書く。credentialは含めない。
単発・matrixの入口には`--seed-catalog FILE --seed-credentials DIRECTORY`を渡す。
指定したseedが不正でもfreshへfallbackしない。指定のない従来のfresh試験は残す。

runとverifyはどちらもreadyのPIN対話を使う。phaseの意味とは分離し、marker・cut条件は変えない。
T2/T3はcutした同じimageをverifyへ渡し、再cloneしない。verifyではその試行directoryだけを認める。
試行用rootfsの生成・書込みはcloneに対して従来どおり行い、実投入partitionのhashを別に固定する。
seed・catalogのidentityもpreflight coverageへ加えるので、別seedのcoverageを流用しない。

## 拒否と廃棄

拒否は`seed_*`の理由で返す。主な分類はmanifest、source/build、hash、権限、partition、
LUKS2 UUID・label・keyslot、Btrfs UUID・profile、mount、清浄性、credential、版下限・slot、
clone、承認、unmount・process回収である。入力の取得不能を成功にしない。
10回の誤PIN後はlabelがreadyのままでもslot 0を失うため、labelだけでは認めない。

```sh
python3 "$V/seed.py" dispose --seed "$SEED_DIRECTORY" \
  --expect-manifest-sha256 "$MANIFEST_SHA256" \
  --credential-store "$CREDENTIAL_STORE" --confirm-id "$SEED_ID"
```

廃棄はIDの明示承認が必要で、seedの登録を外してから対応するmasterも削除する。
使用中の試行がないことを利用者が先に確認する。`.retiring-ID`が残った場合は再利用せず調べる。

初期化・grow・PIN新規設定はseed生成へ移るが、毎回の解錠・boot・probe・hash・copyは残る。
約123秒は削減を保証する値ではない。実行を承認された段階で、生成時間と試行ごとの時間を分けて測る。
旧ext4の記録や生の値は書き換えない。
