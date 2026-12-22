# Task 22：fs-compareの1 workerと4 workersの比較

## 目的と判定

同じ開発用ビルド、seed、派生rootfsと試験器で、小規模試行の資源制限と後片付けを確認する。
これが通ってから、同じ48ケースを1 workerと4 workersで各1回実行する。採用条件は各側で
期待した判定と経路が全件一致し、安全に停止・回収でき、欠損、重複、想定外の失敗が0件
であること。所要時間、容量、カウンターの差は生の値を残し、同じであることは求めない。
反復は機能を確認するための1回で、性能の結論には使わない。

## 条件

- 試験器はPR #440の `92a6d44a6620a72d46e094c5105f04ebdb992431`。
- 開発用成果物は `0589d4480c601b4b5bd9097e746ed576a8e5d830`、
  Buildroot 2026.11の `fdd5941e9753447802dc5fdcd67da3fc31f86659` で作ったものを
  由来記録と照合して再利用する。比較する二つの実行に暗黙の再ビルドを許さない。
- 開発用イメージは `sha256:65bf99ae5cfff341fbb65599515a7b60f35be62c2094f9fb86ec50202b534b28`。
  QEMU 11.1.3（`2eff884d459da3b0253f5dd066736f9a07adbcfba725c5c276f0eb247268c936`）で
  AArch64をamd64ホスト上でTCG実行する。ホストは Ubuntu 26.04.1 LTS、Linux `7.0.0-48-generic`、
  rootless Dockerのcgroup v2。ゲストは `6.18.64-v8`、開発ビルドのGCCは15.3.0。
  `O=` は専用の `build-output`。ビルドは先行作業で新規作成し、両側で再利用する。
- worker 1個にCPU 1つ、RAM 3 GiB、作業先と保管先に各14 GiBを予約する。
  host用にCPU 0、5とRAM 3 GiBを別に予約する。ディスクのquotaは設定しない。
- 小規模試行は E1/T4-idle-control、F1/T4-sync、B1/T1-negative-final、I1/smoke の4件。
  アイドル、同期書き込み、負対照、通常mountを含め、設定ごとにworkerを割り当てる。
- 48件は E1/E2/F1/B1/B2/I1 と `smoke`、`T1-negative-final`、`T2`、`T3`、
  `T4-idle-control`、`T4-sync`、`T6`、`T7` の組合せを各1回。最初に全件の期待判定を通過とする。

QEMUでの書き込み・破損・停止は、使い捨ての検査用イメージに限る。物理SDやFTL、実際の
電源断、LCD、キーボード、I2C、Wi-Fi、firmware tryboot、Standard/Lite実機の受入れは確認しない。
製品の書き込み方針は変更せず、アイドル対照は製品の無操作時の書き込みゼロを示さない。

## 固定した入力と承認

`fs-compare-build.sh --reuse-only` で由来を照合し、`rootfs_cache.py prepare` で6構成の
キャッシュを用意した。その後、各プロファイルについて `seed.py plan`、`create --confirm-plan-sha256`、
`verify --expect-manifest-sha256` の順に実行した。両seedは生成、初回・複製起動、公開後の
再検証を通過した。資格情報、seed原本、シリアル生ログは公開しない。

| 入力 | SHA-256 |
| --- | --- |
| ビルド由来記録 | `8ad1778e92bd6d8db9d608226931a915a60bcc5b3689acd8f39f0f0fb8ac6b22` |
| 48件の入力TSV | `f06e0aa4bb7f15580d7bf4c8a06d07291ff0fa3bf65628ee5f699edaed6a9e50` |
| 小規模4件の入力TSV | `c9032eab915587829dd78ad688acd342f96ed288b01ef1428b975b752ba675e3` |
| full seed生成計画 | `fac32c21d724230d040abbbda8bc050d916448c87a45ebc6135096b90b927e59` |
| full seedイメージ | `93a161e9189b37bd3bf6d11dd5277abc667c8eeb9a7e18273206ede7640cf6aa` |
| full seed manifest | `93c8866e78fc6cb62a7c7dbbbabd5158529394863796a723cb7163b6ca90f286` |
| smoke seed生成計画 | `b4db066cff40e319e481dfe6d60ef0ca4ac1d72581dd91467b35b238e06c31e5` |
| smoke seedイメージ | `a1554bc4e4baa6560e35c60fb615e3ac747f96af682278c2e19b3439bf5c00b9` |
| smoke seed manifest | `de181e2a9611126f4dabea8a226963ff1b42a0f908f41ad24eb599c2c3f2c9b9` |

`preflight.py smoke-plan --plan CASES --resources RESOURCES --jobs N --out APPROVAL` で承認用計画を
作った。`OUTPUT_DIR`、`FSCMP_SEED_CATALOG`、`FSCMP_SEED_CREDENTIAL_STORE` は専用領域を指す。
各件数で1 workerと4 workersの計画に含まれる入力の同一性と、同じケースを承認していることを照合した。

| 承認用計画 | 承認SHA-256 | JSONのSHA-256 |
| --- | --- | --- |
| 小規模・1 worker | `c59893c4c840f4cdd912e81b737fcb84a6a9f7aab616056d69b4d1a8bba5297a` | `e27d9857d43d889db552e182e8d8830caa0cbcdf49fba2529ce5514d499f3bb6` |
| 小規模・4 workers | `86fccb361d15529c70021667e44805f3ca68540b4b5c32bded093d35b2dcdfc3` | `3a37de2afc46b197c9532a93183603ba6ebbceeafbc0392575fa0b185eaad69c` |
| 48件・1 worker | `6e81dfe23677e87e3118e6f717b759970234485c66856e665dac4d49ffbdd4ba` | `e7683f7de96a69a2169883088c621e017343cc60869363b7c94783241ec93197` |
| 48件・4 workers | `caf84a7ce0951f7af8990d3d94dd11ec67048731de00876615dba48d4d070e0a` | `aa524a005d3ea1df4fb94aec51db9d347578977e091e5582c6d7c368d21504f9` |

実行は `preflight.py gate CASES RESULT --smoke-only --jobs N --approved-plan APPROVAL
--confirm-plan-sha256 SHA256`。出力先、作業先、保管先を実行ごとに分離する。

seedカタログJSONのSHA-256は
`029e99c79bcc78e22dba52db88f65262ce7db0877ed2c6ad4f355e8ed34d28bd`。
初回の小規模試行で `run-qemu.sh` が出したSHA-256を、ファイル名とともに示す。
ここでのSDイメージは試行用の複製で、seed原本ではない。

```text
run-qemu: sha256 2eff884d459da3b0253f5dd066736f9a07adbcfba725c5c276f0eb247268c936  qemu-system-aarch64
run-qemu: sha256 df5faa353f6f68432eb78ab2b15fc3fe299af5bf8957e3f155ffcc19a147cc1c  Image
run-qemu: sha256 7d9c8c5048a2bc01ccabefee398e1713bca0001d1ef10ac783966b54040708ce  qemu.dtb
run-qemu: sha256 1db53708053ef40f4d6d76eee92f7794f5af7b4903403e67e73b1d8418200589  sdcard.img
```

## 結果

| 実行 | 対象 | 結果 | 経過秒 |
| --- | ---: | --- | ---: |
| 小規模・1 worker | 4 | 初回のE1/T4-idle-controlが `fail:final_judge`。残り3件は未実行 | 733.61 |
| 小規模・4 workers | 4 | 先行試行が不合格のため未実行 | - |
| 48件・1 worker | 48 | 未実行 | - |
| 48件・4 workers | 48 | 未実行 | - |

最初のケースは575秒。QEMUは終了値0、QMP quit成功、プロセス回収済み。
実コンテナー内でCPU 1、`memory.max=3221225472`、`memory.swap.max=0`、ホスト側で
作業ディレクトリーの権限0700を観測した。同じデバイスへの作業先・保管先の合算予約は
30,064,771,072バイト。ホスト用の予約とあわせて存在を確認し、失敗後は台帳が空になり、
試行用コンテナーも残っていない。

アイドル測定窓ではloop、dm、SDパーティション、SD全体のいずれも書き込み回数と
セクター数の増分が0だった。直前の静定区間ではloopで4回、32,760セクターの書き込みを
記録した。計測値は期間によって変化しているが、意図した同期書き込みと負対照は未実行。
容量サンプルは3,261件、作業先・出力先・一時領域を合わせた観測最大割当は
129,163,264バイト。途中停止で `complete=false` のため、
`storage.py capacity-report` は `incompatible or incomplete capacity measurement` として拒否した。
この値を必要容量の上限や4 workersの予約根拠には使わない。

### 停止理由

`summary.pending.csv` は `ok`、`capture.json` の試験ドライバー終了値は0だった。
しかし `supervisor.evaluate` の診断集約は、シリアルの次の4行を未許可として扱った。
ドライバー終了値0を指定して保存済み原本を読み取り専用で再判定しても、同じ4行で不合格となった。
したがって、QEMUの停止失敗やアイドル中の書き込みが最初の不合格の原因ではない。

```text
pinctrl core: failed to create debugfs directory
pinctrl core: failed to create debugfs directory for 3f200000.gpio
faux_driver regulatory: Direct firmware load for regulatory.db failed with error -2
cfg80211: failed to load regulatory.db
```

開発用カーネルでは `CONFIG_DEBUG_FS_DISALLOW_MOUNT=y` で、ビルドの対象ツリーに
`regulatory.db` はなかった。固定された起動診断規則にこの4行の一致条件はない。
まず開発用ゲストの設定と起動診断の契約を見直す必要がある。今回は検査を緩めず、再試行も
しなかった。48件の判定・経路・安全条件の一致は未確認で、`compare.py` は未実行。

### 証拠

最初の1件の集計原本は[同名CSV](2026-12-23-t22-fs-compare-parallel.csv)に収録した。
失敗した試行の原本（段階時間、容量サンプル、台帳観測、シリアル、診断）と承認JSONは
非公開で保管した。ファイル一覧 `evidence.sha256` のSHA-256は
`04628b03e18f54c77935152253484be84eb389a9c0442fc73e4108de1a78446c`。

| 原本 | SHA-256 |
| --- | --- |
| `summary.csv` | `9f97dcd3d41e587c8ba1d15afd581dc833eeb34817039e4a5c9b75bd1bd346b6` |
| `errors.jsonl` | `7fa879f7ec820b8487b138a76ed16dde96564255cd59bf3ff5c9f8799790c1dc` |
| `phase-run.json` | `529ef7221ca8af89c14a96e569d2c653abb22e017060738031f11aef1a2b3d1e` |
| `qemu-run.log` | `8d11d710ff9c8229d9b75480dbf9bec1c8fc6afc652f32cdd8eb2b54fb686b47` |
| 資源と予約の観測JSON | `70a7f9bf17e92706991315b6b7b65216cfd5f4ff98f75d26ae573d5135a105a9` |
| worker容量サンプルJSON | `5a520253b56b371acef729eee72c71b57ab76071f261dabd1e136b9aaa810ebb` |

ホスト試験の再確認では、読取り専用のソースを渡したため、一時出力の作成が41件失敗した。
既定どおり書込み可能な作業ツリーで同じ固定イメージから再実行し、209件が通った。
これはホスト試験であり、不合格だった実QEMU試行はやり直していない。
