# Buildroot保守枝とUnboundの更新

基準はMSD-Linuxの `3973286ce8b1400f062ddee93e11683c0e1c310b`。
Buildrootは2026.11の `fdd5941e9753447802dc5fdcd67da3fc31f86659` から
同系列の保守枝 `1874f50a55379705736b4c26b1d0d3983a156c4d` に進める。
正式版は2026.11のまま。保守枝の先端には依存更新候補の[#410](https://github.com/uist1idrju3i/MSD-Linux/pull/410)を含む。
UnboundはBuildrootのレシピが1.26.1のままなので、製品の上書きで1.26.2から1.26.3に進める。

## 版間の変更と製品での扱い

[Buildrootの固定点間の履歴](https://github.com/buildroot/buildroot/compare/fdd5941e9753447802dc5fdcd67da3fc31f86659...1874f50a55379705736b4c26b1d0d3983a156c4d)は116コミット。
変更されたレシピを更新前の製品・ビルド用パッケージ一覧と照合した。

| 対象 | 変更と判断 |
|---|---|
| curl | 製品のlibcurlは8.23.0から8.24.0。[8.24.0の変更履歴](https://curl.se/changes.html#8_24_0)ではNTLM対応を廃止しており、従来も無効だったので製品の選択は変わらない。上流に入った修正のパッチと再生成をレシピから外す。 |
| GLib・libffi | 製品・ビルド用ともGLibは2.90.1から2.90.2、libffiは3.8.0から3.8.3。保守枝のセキュリティ修正を取り込む。 |
| util-linux | 製品・ビルド用とも2.41.5から2.41.6。修正版に取り込まれたCVE-2026-27456の個別例外を保守枝が削除する。idmapped mountの対応はレシピのビルド修正で、製品に新しいmount設定を加えない。 |
| Python・xz | 製品には追加しない。ビルド用Pythonは3.14.10から3.14.11、xzは5.8.4から5.8.5に更新する。 |
| sudo・wpa_supplicant | 版は1.9.17p2・2.12.2のまま。sudoのレシピの実行ディレクトリー指定は `/var/run/sudo`。wpa_supplicantは既存のHTTPS指定を維持し、同じ配布物・ライセンスhashを使う。 |
| その他の選択肢 | Buildroot内の既定カーネル候補は変わるが、製品はRaspberry Piの固定tarballを使う。SWUpdateのxz対応、TPM FAPIの依存修正、QEMUのXen無効化、ne10の削除は現行構成に適用しない。製品と開発コンテナーのQEMUは別の固定点を使う。 |

[Unbound 1.26.3のリリース記録](https://github.com/NLnetLabs/unbound/releases/tag/release-1.26.3)には11件のCVE修正がある。
現行のDoT転送でも関連する応答処理やTCP処理の修正を取り込む。
DoQ・DNSCryptは引き続きビルドせず、転送設定や既定値を変更しない。
`configure.ac` のlibunbound revisionは9:41:1から9:42:1に変わる。
`doc/unbound.conf.rst`、設定lexer、設定初期値に差分はなく、設定例とman原稿の差分は版・日付に限る。
生成済みconfigureには `--enable-year2038` と逆形が加わった。既定は無効。
製品のAArch64では64 bitの `time_t` を使うため未指定とする。
[全項目表](../research/component-options/unbound.md)を1.26.3の配布物と照合した。

候補tarballのSHA-256は `9a5d920d9bfbfda561a9e14fad286f3d76906d037c5a152c75c895539da5df04`。
UnboundのBSD-3-ClauseのLICENSEは旧版と同じで、SHA-256は
`8eb9a16cbfb8703090bbfa3a2028fd46bb351509a2f90dc1001e51fbe6fd45db`。

## 事前確認と未確認の項目

新しい出力先に製品defconfigを生成し、`make -s -C "$OUTPUT_DIR" printvars` で
`UNBOUND_VERSION=1.26.3`、`UNBOUND_SOURCE=unbound-1.26.3.tar.gz`、
`LIBOPENSSL_VERSION=3.5.10`、`UNBOUND_USERS=` を確認した。
実効configure引数はPIEとRELROを有効にし、DNSCryptを無効にする従来の製品指定を維持する。

ホスト試験にはホスト用のOpenSSL開発ヘッダーが必要で、VM上の初回実行では `openssl/err.h` が見つからなかった。固定開発イメージではDNSホスト試験39件とUnbound関連試験8件が成功した。

初回のRAUC更新試験では、DNS信頼点を実際に保存する2試験の10条件が失敗した。固定開発イメージとマウント先をそろえ、実行UIDだけを変えると、UID 1000で同じ10件が失敗し、UID 0で2試験とも成功した。コンテナー内では基準の `root.key` の所有UIDは0だった。試験器は実行UIDを所有者として検査するため、UID 1000では所有者が一致せず、保存前に処理を省略した。マウント先を変えなくても解消した。修正後の実行条件では54件中、失敗0件、スキップ1件だった。

別の行列試験では、Git管理領域をコンテナーにマウントしなかったため、行列実行器の `git rev-parse HEAD` が終了値128となり、16件中6件がエラーになった。管理領域も読み取り専用でマウントすると16件すべてが成功した。試験コードは変更していない。通信試験は10件中3件が成功し、ネットワーク対応のホストRAUCを指定しなかった7件はスキップした。

この段階では製品ビルド、ELF、legal-info、SBOM/VEX、カーネル強化とA/B初回起動・回復・再起動、
アイドル書き込み増分は未確認。QEMUは実Wi-Fi、物理SDカードのFTL、電断、LCD、キーボード、I2C、
firmware tryboot、Standard/Lite実機受け入れの証拠にはしない。
