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

## 製品ビルドと監査

固定開発イメージで前回の構築を `make -C output -j6` から再開し、終了値0で完了した。空き容量は構築再開前180,536,336,384バイト、構築後173,651,439,616バイト、QEMU後171,126,759,424バイト。カーネル設定は基準と同じで、A/Bとも強化検査は186成功・85失敗、新規失敗0件だった。完成SquashFS内の `wpa_supplicant`、`msd-wifi`、`msd-network-launch`、`msd-firewall-monitor` はAArch64 PIE、RELRO、即時束縛、実行不可スタックを確認した。

`make -C output legal-info` は成功した。既存のローカルパッケージのhash警告2件、BuildrootソースとBootlinライセンスの未回収警告は残った。初回の補完は製品コミットを固定する前に行ったため、`HEAD` から旧Buildrootのgitlinkを選んだ。初回を保存し、製品変更を `b00ad33bb1a52697d79fce03e2f8b5dac42a4c24` に固定して作った複製で補完をやり直した。新しいgitlinkを収録し、Bootlin 26部品のライセンス48ファイルを照合した。Bootlinのソース24件、パッチ、ビルダーは未回収。

`show-info`、`generate-cyclonedx` と `set-kernel-version.py` でSBOMを生成した。SBOMの製品識別子は構築時の基準HEADで、収録部品は候補の `show-info` と照合した。NVDスナップショット `4cc669dc5d2f12cb2322f67e123e99bccd1cf8c02bed058c6ddc468c669e283b` を使い、`fetch-nvd.py --filter-only` と `cve-monitor.py cve-check --no-nvd-update --include-resolved` でVEXを生成した。スナップショットの親ディレクトリーを指定した試行はmanifestがなく失敗したため、`nvd-api/current` を指定し直した。基準のVEXと部品名・CVE・状態で比較すると、新規の影響あり・未評価は0件。Unboundの9件が `exploitable` から `resolved` に変わり、util-linuxとhost-util-linuxの1件ずつが `resolved_with_pedigree` から `resolved` に変わった。候補は `exploitable` 149件、`in_triage` 2件、`resolved` 17,176件、`resolved_with_pedigree` 6件。CPEのない部品を含む安全性全体の判定ではない。

| 生成物 | バイト | SHA-256 |
|---|---:|---|
| `Image` | 19,257,856 | `61db5fe64f06715feb658f7ad735e896a5633cad3a1f281011582b8c644e99d0` |
| `rootfs.squashfs` | 26,550,272 | `d9c4e58bde786aeade7cdd1ffe71a86c1aa217ff03ad2ae33af8b283ec165e08` |
| `sdcard.img` | 1,241,513,984 | `272ad65a69b8deedfac36d9db5e760d26073e266427296c3ea52bd0be9e0a819` |
| `legal-info/manifest.csv` | | `c394af7b3d47e11c0dc57ededd09684afc20bab41ad630a1cb99e836088456cf` |
| 再採取した補完manifest | | `0c4b9ee66924826d84b36f40058a11e51655142bfcdb7ed38afc42e7a7813b5b` |
| SBOM | | `78109c4b797f7f52096ab09687b8880a03a18d329cf4bfdc4cfb83c65266bf4c` |
| VEX | | `6fee95ca36d9aa9f3500d3ad13540f4b4e2302e586c2f6b689e4e5a866f2fa63` |
| 構築ログ | | `24343ae078d8c8a887f2eb6df8b80699ee31c99e5cbc54f04e7f88113ed202fb` |

## QEMU

`no-bluetooth-qemu.py --build output --out DIR --slot A` と `--slot B` を、QEMU 11.1.3で各1回実行した。QEMU実行ファイルのSHA-256は `2eff884d459da3b0253f5dd066736f9a07adbcfba725c5c276f0eb247268c936`。初回・回復・再起動は両slotとも終了値0。所要秒数はAが468・80・117、Bが471・78・121だった。アイドル60秒の書き込み増分は両slotで `[0, 0, 0, 0]`、書き込み対照は `[856, 0, 0, 856]` セクター。[生CSV](2026-12-23-buildroot-unbound-refresh.csv)に記録した。同時に走った別の構築と資源を共有しており、性能比較には使わない。

QEMUは実Wi-Fi、物理SDカードのFTL、電断、LCD、キーボード、I2C、
firmware tryboot、Standard/Lite実機受け入れの証拠にはしない。
