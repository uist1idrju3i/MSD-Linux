# BusyBoxの秘密入力のhost試験

```sh
python3 tests/busybox-noecho/run.py
```

LinuxのPTY、C compiler、`patch`を使う。`bb_askpass.upstream.c`はBusyBox 1.38.0の
`libbb/bb_askpass.c`を改変せず抜き出したfixtureで、元のGPLv2以降の条件を維持する。
SHA-256は`9c94a211f65e7daf3fd17429b705b09e0db65a4389a202be9b5e9cd089db2d33`。
repoのBuildroot patchをfixtureの写しへ適用し、同じshimで修正前後をcompileする。
shimはtermios・fd flagの故障、入力flush、read回数を注入し、秘密の値は出力しない。
通常入力、空入力、EOF、事前入力の破棄、設定失敗、timeout、signal、復元失敗を検査する。
QEMU runnerのhost試験はbootをstubに置き換え、20回の計画・即時停止・証拠保護を検査する。
POLLIN直後のflushとSIGINT、IXONによるCtrl+S相当の出力停止もPTYで検査する。
負の対照はreadのO_NONBLOCKを外す故障注入と、上流binaryの停止中の改行出力である。
stdoutを別のopen file descriptionにした場合も、flagの復元とsignalを検査する。
これは実QEMUの試験とは別であり、製品のprivacy監視を無効にはしない。

送信待ちの試験では、PTY上の出力を止め、TCSAFLUSHにだけ再開待ちを注入する。
TCSAFLUSHを戻した負の対照はSIGINT・SIGALRMをpendingにしたまま5秒を超えて待ち、
再開通知で戻る。修正後のTCIFLUSHとTCSANOWはその待ちに入らない。
setupとrestoreの両方、input flush失敗時のfail closedとTTY復元を検査する。
実UARTの送信queueはPTYで再現できるとは限らず、この試験はその故障modelである。

```sh
docker/msd-dev python3 tests/busybox-noecho/qemu.py \
  --build output-rauc-tls-product --out output/noecho-qemu-01 --restarts 20
```

QEMUはfresh 1回の後、同じdisk・RAM内の試験資格情報で再起動とloginを行う。
既定は20回。最初の受入れは20回以上、review後の追加検査は`--restarts 5`以上とする。
既存の`boot-test.py`と`capture_diagnostics.py`を使い、秘密の検出時には停止する。
認証を迂回せず、各回でguest BusyBoxのhashも確認する。既存の証拠先へは上書きしない。
起動後のuser操作だけの試験であり、実機のLCD・keyboard・I2C・電源断は未確認である。
