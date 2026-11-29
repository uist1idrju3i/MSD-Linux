# RAUC backendの測定証拠

2026-11-29の新規target buildと、計測用DTBによるA通常・B確定・B通常・health失敗の証拠を保存する。
実装・手順・生の値は、[実験記録](https://github.com/uist1idrju3i/MSD-Linux/blob/devin/1795946610-rauc-backend/docs/experiments/2026-11-29-rauc-backend.md)と同名CSVを参照する。

- 実装の構築開始: `63ab54b`、helper修正: `497ef4d`
- overlay配置時のHEAD: `b285f1b`、測定script: `21502fa`
- archive: `2026-11-29-rauc-backend-evidence.tar.gz`、754,670 bytes
- SHA-256: `6f04a055d2e2920675f214b12cfb690194c4685e00d5cc2ca0c4c410bdf16037`
- 38 memberの長さとhashを、元のfileと圧縮後の読戻しで照合済み。個別の値は`manifest.json`に収録する。

`metadata/`はtool版・設定・native binaryの同一性、`qemu/`は全4条件の生ログ・result.json・測定用DTB、`logs/`は中断したbuildと再開後のbuild、`host-info/`はRAUC infoの副作用の対照を収録する。
SD image、rootfs、秘密値は収録しない。元SD imageの実行前後のSHA-256一致はresult.jsonに残す。
測定hookは製品のtargetには入れず、測定用の写しだけに配置した。

```sh
sha256sum -c SHA256SUMS
tar -tzf 2026-11-29-rauc-backend-evidence.tar.gz
```

通常起動のS99とget操作はSD増分0 bytes、B確定は349,184 bytesだった。
mark-good前はbootstateだけが23 bytes、後は同じfileが22 bytesで、central.raucs等の新規fileはなかった。
これはinstall履歴のない測定用状態の結果であり、実firmwareのtryboot・実SD電断・LCD等の実機動作は未確認である。
