# 外部署名bundleのQEMU更新受入れ

## 事前計画

目的は外部の署名済みbundleと対応SD imageを、再署名やkeyringの交換なしで受け入れられるかの確認である。
実装の基準はmain `e120b6b05f0887ce6da42558d4e4f84d4f466794`。
`rauc-writer-qemu.py`の外部modeからwriter・streamingの既存supervisorを使う。

仮説は、同じimageのコピーからrootの内部番号だけを1下げた隔離seedを作れば、
版判定を緩めずにinstallとS99の確定を検査できる、というものである。
seedではrebootだけを既存writer同様の通知へ置き換える。入力bundleをseedに置くが、
health、版下限、RAUC設定、CAは変更しない。更新後のslotは署名済みpayloadをそのまま起動する。

採否の条件:

- 対応image内のCAで署名を検証し、bundleのboot/rootfsがimageの両slotと一致すること。
- 別diskの通常系でinstall後も旧primaryと旧下限を保持し、Bのtrial起動後にprimaryと下限が新しくなること。
- 中断系でinactive rootの書込み増分を観測し、RAUC writerを停止してQEMUをSIGKILLすること。
  inactive rootの内容が完成payloadと異なり、再起動ではAと旧下限を保持すること。その後のretryとBの確定が成功すること。
- 元imageとbundleのSHA-256が実行前後で一致すること。
- 署名不一致、image不一致、不正な初期番号はhost負対照で拒否すること。

各scenarioは1回の構築・受入れ試験とする。性能比較ではないため中央値や実機性能の結論は出さない。
同じ初回準備済みseedを通常系と中断系へコピーし、認証済み/dataの初期条件をそろえる。
出力は新しい`output-external-bundle-qemu-*`へ保存し、失敗した出力を上書きしない。

## 入力候補と固定条件

PR #352のBuildroot比較で作成済みの`output-buildroot-202611/baseline-02`を候補とする。
この出力はOpenSSL 3.5.9とML-DSA-87開発CAを持つ。再compileや鍵の作り直しはしない。
開発CAを最初から持つimageと、そのbuildで作ったbundleを使う。本番CAへの交換ではない。
この旧imageは空のroot passwordを持つ従来の開発用出力なので、login modeは明示的に`legacy-root`を選ぶ。
新しい製品用の`user` modeはpasswordと都度sudoを使い、既存の制限付きserial APIの既定動作は維持する。

実行前の照会では、`rauc --keyring=... info`だけではcodeSigning用途を指定できず、
`unsuitable certificate purpose`で拒否された。専用host設定にimage自身のCAと`check-purpose=codesign`を指定する。
実行にはこのbaselineの対応bundleとimageを使った。candidateの再buildはしていない。
imageの`BUILD_ID`は`a063ec6bcf149944497b55dbdb6dd71f65985d31`である。
従来の空root認証を持つimageなので、`legacy-root`を指定する。製品accountの`user` modeはhost試験だけで確認する。

## 実行条件と手順

Buildroot出力はwarmな既存buildを読み、reconfigureやcompilerの再実行はしない。
seedのSquashFSだけを作り直す。抽出から再packまでを同じfakeroot sessionで実行し、所有者とmodeを保持する。
新しいS99や下限fileを注入せず、元の初回initを使う。通常系と中断系は初期化済みseedから分ける。

| 条件 | 実際の値 |
| --- | --- |
| 開発container | Debian 13 / image `sha256:b6518c02d3f8f84f45ecbca805b649632ba5687a50a86a6d6b8fb2b6e1c54483` |
| host kernel | Linux 7.0.0-44-generic、x86_64 |
| QEMU | 11.1.3 |
| Buildroot | 2026.08.2、gitlink `bbbdab36565d4941b6b0449a0eedb5aac8a10c2e` |
| target GCC | 14.3.0 |
| guest kernel | 6.18.64-v8 |
| host OpenSSL / RAUC | 3.5.9 / 1.15.2 |
| 元bundle番号 / seed番号 | 1796647307 / 1796647306 |

```sh
b="$PWD/output-buildroot-202611/baseline-02"
docker run --rm --init --name msd-external-qemu-04 --user 0:0 \
  --security-opt no-new-privileges --cap-drop ALL \
  -v "$PWD:/work" -v "$PWD:$PWD" -w /work \
  -e PATH="$b/host/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
  --entrypoint /usr/bin/python3 msd-dev:local \
  board/cardputerzero/tools/bench/rauc-writer-qemu.py \
  --build "$b" --bundle "$b/images/msd-update.raucb" \
  --image "$b/images/sdcard.img" --output-dir output-external-bundle-qemu-04 \
  --boot-timeout 1800 --login-mode legacy-root
```

RAUCがpayloadを検証するときは、privateなtmpfs上のコピーを使う。
元のimageから取り出したCAと`check-purpose=codesign`を指定し、`--trust-environment`や検証skipは使わない。
35 MiBのbundleなのでcontainerの既定64 MiBの`/dev/shm`に収まる。
より大きなbundleでは空き容量を確認し、containerの`--shm-size`を増やす。

## 失敗した試行と負対照

| run | 結果 | 理由・次の変更 |
| --- | --- | --- |
| 01 | host準備で中止、終了137、QEMU未起動 | fakerootのstate保存待ちが、PID 1でreapされないfakedのzombieを待ち続けた。停止して出力を保存した |
| 02 | host準備で終了1、QEMU未起動 | bind mount上のbundleにRAUCが排他的なpayload検証を行えなかった。検証を緩めず、private tmpfsコピーへ変更した |
| 03 | 通常系は成功、中断probeは終了1 | B trialで下限1796647307とprimary Bを確認した。中断probeは約233秒で失敗し、SIGKILLには達しなかった |
| 04 | 終了0、両scenario成功 | 中断の待機上限を固定180秒からCLIの1800秒へ変更して再実行した |

01の見直しでは、抽出・再packを単一fakeroot sessionへまとめ、未対応の`-no-specials`指定を外した。
その後はPID 1にもinitを置いた。再利用hostのmksquashfs wrapperは、usr移動前のmodule sort pathに警告を出した。
wrapperが指定するsort listと抽出先のpathの違いであり、packの終了値は0だった。警告は生ログに保持する。
metadata照会では誤ったcompiler prefixとcontainer UIDでも失敗し、`.config`のprefixとUID 0で取り直した。
03の通常install logではboot.1を書いた後にrootfs.1を書いていた。
中断probeの失敗までの約233秒は、通常起動と固定180秒の待機枠の合計に近い。
inactive rootのheaderはまだ新payloadと異なった。失敗時のcounter値は保存していないため、
直接の原因は確定せず、04では待機枠をCLIとそろえ、失敗箇所とcounterも表示する。
SIGSTOPの完了も待ってから状態を読む。seedのreboot置換先には親directoryの脱出拒否を追加した。

負対照は同じrunnerを使い、空bundle、末尾のCMS長fieldの改変、CMS署名の改変、bundleと同じseed番号、
imageのB boot slot内1 byteの変更、別CAのcandidate bundleをそれぞれ与えた。
6件とも終了1で、QEMU process logを作らずに拒否した。
CA、版下限、署名済み入力は変更していない。変更した入力は別の派生fileである。

初回seedでは既知の512 bytesの同一内容を書き戻す対照を行い、inactive rootのcounterは4096 bytes増えた。
active rootは増分0だった。counterは要求byte数ではなくblock layerのsector数なので、この差を成功の条件には使わない。
判定はinactiveだけに正の増分があることとする。

## 結果と証拠

04の結果は次のとおりである。S99、更新入口、版下限の実装は入力imageのものを使った。

| 観測点 | primary | 下限 | 結果 |
| --- | --- | --- | --- |
| 初回seed | A | 1796647306 | 元の初回initで作成 |
| 通常install後 | A、trying B | 1796647306 | readback成功後にtrybootを要求 |
| 通常B trial / 通常B起動 | B | 1796647307 | health確定と状態保持を確認 |
| 中断後のA起動 | A | 1796647306 | 旧primaryと下限を保持 |
| retry後のB trial / 通常B起動 | B | 1796647307 | install、health確定、状態保持に成功 |

中断時のinactive rootの書込み増分は2,097,152 bytesで、元payloadの26,898,432 bytesより小さかった。
RAUCの停止状態を確認してQEMUをSIGKILLし、終了値-9、reap済み、fallbackなしを確認した。
hostでもroot payload全体が未完成であることを照合した。
元のimageとbundleのSHA-256は実行前後で一致した。CAとsignerはML-DSA-87、CMS digestはSHA-512だった。

```text
EXTERNAL_PHASE=seed STATUS=passed
EXTERNAL_PHASE=normal-install STATUS=passed
EXTERNAL_PHASE=normal-trial-mark-good STATUS=passed
EXTERNAL_PHASE=normal-normal STATUS=passed
EXTERNAL_PHASE=midwrite STATUS=injected
EXTERNAL_PHASE=recovered-old-primary STATUS=passed
EXTERNAL_PHASE=interrupted-install STATUS=passed
EXTERNAL_PHASE=interrupted-trial-mark-good STATUS=passed
EXTERNAL_PHASE=interrupted-normal STATUS=passed
EXTERNAL_ACCEPTANCE=passed
EXTERNAL_RUN_04_EXIT=0
```

QEMU起動logから抜き出したbinary hashは次のとおりである。

```text
run-qemu: sha256 2a08672a2d96c736dfdd748cf70ae55fdda50dd6f0d07b4efdba799c5ced8867  /usr/local/bin/qemu-system-aarch64
run-qemu: sha256 3aa75b690cf09fc2e1d4a5d4eca864f4024936768fdf2554590c1584d2137a2b  /work/output-external-bundle-qemu-04/platform/images/Image
```

- [CSV](2026-12-08-external-bundle-qemu.csv): 26行。失敗した01〜03も保持した。`valid`は受入れ条件の成否を示す。
- [metadata](2026-12-08-external-bundle-qemu.meta.json): 入力・binary・実行source 7 fileのhash、toolの版、negative control。
- [証拠archive](2026-12-08-external-bundle-qemu.tar.gz): 生logとJSON 74 file、内部SHA-256一覧。
  SHA-256は`548f45747f77a2e038eb99ed0d65ade493101f7258e23528b787bdb0dbdf4a83`。
  展開後の`trial-04/acceptance.json`とphase JSON、`checks/negative-*.log`を照合できる。

04を実行したsourceは基準commitに未commit差分を加えた状態であり、metadataのfile hashで識別する。
失敗した試行のsource全体のhashは未収集である。実行したguest commandはphase JSONに残っている。
同版拒否と下限検査は変更せず、古い番号の隔離seedで両scenarioを通せたため、構築・受入れの仮説を採用する。
性能や実機の安全性を示す反復実験ではない。

## 範囲

QEMUが指定するslotとtrial DTBはfirmware trybootの代用であり、実機の確認ではない。
SIGKILLはQEMU processの強制終了で、SD cardの実電源断やcontroller内部のwrite順序は再現しない。
本番鍵の証拠はPR #353の非install用署名checkへ分離し、生成bundleは公開しない。
