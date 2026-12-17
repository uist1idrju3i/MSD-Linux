# task 57: 製品ビルドの実効引数と配布物の照合

- 状態: 製品ビルドと生成物の照合を完了。起動は未確認
- 日付: 2026-12-18
- 関連: [部品監査の計画](../research/component-options/audit-gaps.md)

## 目的と判定条件

製品設定は変えず、構築時に実行された引数と配布物を同じビルドから採る。
hostとtargetの構築を区別し、configure・Meson・CMake、交差ラッパー、
コンパイルとリンク、カーネルのコマンド記録を残す。
対象のELFとイメージのハッシュを照合し、証拠が直接対応しない場合は推測で埋めない。
配布物の照合は欠落と不一致が0件であることを条件とする。
証拠採取のため1回構築し、速さや設定の優劣は評価しない。

## 入力と実行条件

| 項目 | 値 |
|---|---|
| 製品ソース | `b28ee07bc5349c19eef23527d3610fe0609b7b23` |
| Buildroot | 2026.11、`fdd5941e9753447802dc5fdcd67da3fc31f86659` |
| 製品設定 | `msd_cardputerzero_defconfig`、変更なし |
| Linux | Raspberry Pi Linux `a40f735325391b1705161b07f36ed45e1bf04521`、生成した版は `6.18.64-v8` |
| ホスト | Ubuntu 26.04.1 LTS、Linux 7.0.0-48-generic、x86_64 |
| 開発用イメージ | `msd-dev:local`、`sha256:deba513e63d04f6d521ec847e853bf1a46189c559b9bd35aa2a11cef1eeae743`、Debian 13.8 |
| hostのツール | GCC 14.2.0、CMake 3.31.6、readelf 2.44（開発用イメージ内） |
| 交差ツールチェーン | Bootlin aarch64/glibc stable 2026.08-1、GCC 15.3.0 |
| 起動試験 | 未実施（開発用イメージのQEMUは11.1.3） |
| 出力 | `output/component-audit-stage2` を新設、ダウンロードは既存のキャッシュを使用 |
| コンパイルキャッシュ | ccache 4.14.3。設定の `BR2_CCACHE=y` はそのまま。環境変数 `CCACHE_DISABLE=1` で読み書きを迂回 |
| 追跡器 | strace 6.19、Ubuntuの `6.19+ds-0ubuntu5` と `libunwind8` の `1.8.3-0ubuntu1` |

## 再採取

入力コミットの作業ツリーで、次の手順を実行する。採取では開発用イメージに
straceを追加せず、Ubuntu上のバイナリーを読み込んだ。
同等のstraceを開発用イメージ内で直接使える場合はローダーの指定は不要。
生ログにはビルド時の引数が入るため、外部署名用の入力を渡さない。

~~~sh
mkdir -p output/component-audit-stage2-tools
install /usr/bin/strace output/component-audit-stage2-tools/strace
cp -L /usr/lib/x86_64-linux-gnu/libunwind.so.8 \
  /usr/lib/x86_64-linux-gnu/libunwind-ptrace.so.0 \
  /usr/lib/x86_64-linux-gnu/libunwind-x86_64.so.8 \
  output/component-audit-stage2-tools/
mkdir output/component-audit-stage2
docker/msd-dev bash -ec '
o=/work/output/component-audit-stage2
tool=/work/output/component-audit-stage2-tools
tracer=(/lib64/ld-linux-x86-64.so.2 --library-path "$tool" "$tool/strace"
  --seccomp-bpf -f -ttt -yy -s 131072
  -e trace=execve,execveat,clone,clone3,fork,vfork,chdir,fchdir,exit,exit_group)
"${tracer[@]}" -o "$o/probe.trace" sh -c "cd /usr; /bin/true"
make -C vendor/buildroot BR2_EXTERNAL=/work O="$o" msd_cardputerzero_defconfig > "$o/configure.log" 2>&1
make -s -C "$o" show-info > "$o/show-info.json"
CCACHE_DISABLE=1 "${tracer[@]}" -o "$o/exec.trace" make -C "$o" -j6 > "$o/build.log" 2>&1
printf "0\n" > "$o/build.exit"
'
~~~

## 計測器の予備試行

- 追跡器だけを持ち込んだ初回は `libunwind-ptrace.so.0` を読めず、終了コード127。
  依存ライブラリーを一部追加した2回目も `libunwind-x86_64.so.8` を読めず、終了コード127。
  いずれも製品ビルドは起動していない。
- 3ライブラリーを揃えた後の予備採取では、`chdir("/usr") = 0` の次に
  子プロセスの `execve("/bin/true", ["/bin/true"], ...) = 0` を記録した。
  解析器の試験では親子の作業ディレクトリーの継承と、失敗したexecおよび切れた引数の扱いも確認する。

## 結果

新設した出力先での製品ビルドは終了コード0。SDイメージの生成時検査では
`OK: 7 partition entries; all starts align to 8192 sectors.` を確認した。
RAUCバンドルは開発用署名で生成した。

集計対象30区分で欠落・余分な区分・不一致は0件。SquashFS内のELFは
1,280件、hostの導入記録にあるELFは275件。うち1,032件はカーネルモジュール、
270件はリンク出力とビルドIDが一致、132件は導入コマンドの転送元で対応、
105件は導入記録による部品単位の対応、
16件は外部SDKの既成ELFだった。別に `vmlinux` とファームウェアのELF各1件、
カーネルの `.cmd` 10,427件、イメージ出力378ファイルを採った。

件数、区分ごとのSHA-256、主要イメージのSHA-256は
[集計結果](../research/component-options/stage2-summary.json)に保存した。
同じトレースから、ボードの `.dtbo` 3件について前処理と `dtc` の
引数を出力先でつなぎ、各ファイルのSHA-256に対応付けた。
生の `exec.trace` は571,188,934バイト、`build.log` は10,250,725バイト。
どちらも出力先に残し、SHA-256を集計結果に記録した。
時刻、プロセスID、開発用署名などは再構築で変わるため、別の試行とハッシュが
一致することは合格条件にしない。QEMU、実機、性能は未確認。
