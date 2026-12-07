# 外部署名bundleのQEMU受入れ

`board/cardputerzero/tools/bench/rauc-writer-qemu.py`は、従来の内部fixtureに加え、
外部の署名済みbundleと対応SD imageを受け取る。署名check専用の非互換bundleを製品へinstallする機能ではない。
本番鍵の接続は署名checkで確認し、QEMUのinstall・A/B・中断は使い捨てML-DSA-87 CAを持つ開発imageで確認する。

## 入力と起動

- `--bundle`: 署名済みの`.raucb`。再署名せずに使う。
- `--image`: 同じbuildの`sdcard.img`。bootとrootfsの両slotがbundleのpayloadと一致することを要求する。
- `--build`: 対応するhostのRAUC、OpenSSL、SquashFS、fakeroot、DTB toolを持つBuildroot出力。
  kernelとDTBはこのbuild directoryの別imageではなく、入力SD imageのboot slotから取り出す。
- `--initial-version`: 任意の正の旧内部番号。省略時はbundle番号から1を引く。同版以上は拒否する。
- `--login-mode`: `user`が既定。製品accountのpasswordと都度sudoを使う。
  別に作った開発variantには`root-dev`、従来の空root開発imageには明示的な`legacy-root`を指定する。
  harnessがroot passwordやsudo設定を書き換えることはない。
- `--output-dir`: 存在しない新しい出力先。失敗時も再利用せず、別のrun名で実行する。

```sh
docker/msd-dev python3 board/cardputerzero/tools/bench/rauc-writer-qemu.py \
  --build output-matching-build \
  --bundle downloaded/update.raucb --image downloaded/sdcard.img \
  --output-dir output-external-bundle-qemu-01 --boot-timeout 1800
```

固定SDKの絶対prefixを持つ再利用host toolを使う場合は、同じ開発containerへその元pathもbindする。
具体的な実行条件は[実験記録](../experiments/2026-12-08-external-bundle-qemu.md)に残す。
署名check用の`-signing-check` compatibleや、別CAのbundle、対応しないimageは受入れ前に拒否する。
RAUCの排他検証用にbundleのprivateコピーを`/dev/shm`へ置くため、bundle全体より多い空きRAMを用意する。
containerの既定容量を超えるときは`--shm-size`を増やす。検証をskipするoptionは使わない。

## 検査する遷移

1. imageのrootfsからkeyringとsystem.confを取り出し、そのCAとcodeSigning用途でRAUC検証を行う。
   元のimageとbundleのSHA-256を保存し、両slotのpayloadを照合する。
2. imageのコピーだけから古い番号のseedを作る。health、版下限の実装、RAUC設定、公開CAは保持する。
   seedのrebootを通知に換え、外部bundleをreadonly root内から/dataへ用意する。
   下限fileを直接作ったり、same-version拒否を無効にしたりしない。初回S99が旧番号で下限を初期化する。
3. inactive rootに同じ512 bytesを書き戻す対照で、partition counterが増え、active rootに増分がないことを確認する。
4. 同じ初期化済みseedから通常系と中断系のdiskを分ける。通常系は実際の更新入口からinstallし、
   旧primaryと旧下限、Bのreadback成功とtrial指定を確認する。
5. Bをtrialとして起動し、元のS99 healthがmark-goodを行い、primaryと版下限を上げたことを確認する。
   さらに通常のB起動で状態が保たれることを確認する。更新後のrootは署名payloadのままで加工しない。
6. 中断系では実install中のinactive root counter増分を検知し、RAUC processをSIGSTOPして状態を確認する。
   その後QEMU process groupをSIGKILLし、reapと強制終了値、未完成のroot payloadを確認する。
   Aで再起動し、旧primaryと旧下限が保たれること、同じbundleのretryとBの確定が成功することを要求する。

各phaseのserial log・process JSON・probe JSONと、全体の`acceptance.json`を出力する。
認証値は既存serial-sessionの非表示・漏えい検査を通し、bundleやprivate keyをログへ表示しない。
元のimageとbundleは変更しない。入力と同じCAで拒否された場合に開発鍵へ差し替えるfallbackも設けない。

## 限界

使い捨てCAを最初から持つ既存の開発imageで、通常更新と中断回復の両scenarioを確認した。
CAとsignerはML-DSA-87、CMS digestはSHA-512だった。入力・失敗試行・全結果は実験記録を参照する。
この実測は旧imageの`legacy-root` modeであり、製品accountの`user` modeはhost試験だけで確認している。
本番CAで署名された実artifactはまだ使っていない。

QEMUのroot device・DTB指定がPi firmwareのtrybootを代行する。実firmwareのfallback確認ではない。
SIGKILLはSD controllerの電源断を再現せず、RAUCを停止してからkillすることで書込み途中の観測点を固定する。
時刻の性能評価、実機電源断、LCD・keyboard・I2Cの確認とは分けて扱う。
