# Boot Naked Linuxの記事と製品への適用条件

[元の文書](fastboot-and-cpu-tuning.md)へ戻る。

x86_64の仮想環境で行った第三者の測定を扱います。[調査範囲](fastboot-and-cpu-tuning.md#調査範囲)と[出典と抜粋](fastboot-and-cpu-tuning.md#出典と抜粋)も参照してください。

## 「Linux boots in 1 second」記事

TechFeedの見出しは「Linuxを1秒で起動させる — たった1個のファイルで実現する最小構成システム」です。紹介ページは原著者をNick Thomas氏と記します。原文の見出しは「Boot Naked Linux」、日付欄は`2026-05-19 — 2026-06-18 c / linux`と表示されます。欄の意味は判別できません。TechFeedは原記事を2026年6月15日公開としています。記事本文は取得でき、ペイウォールはありません。原文には「Building a tiny Linux from scratch」という別記事の紹介がありますが、この実験用のリポジトリやスライドは本文から確認できません。

記事はhostのx86_64向けLinux `6.8.0-111-generic`をKVMで起動します。CPU型番・周波数は記載されません。コマンドは`-m 1G`、`-kernel vmlinuz`、gzip cpio形式の`-initrd`、`console=ttyS0`を渡します。静的リンクした単一の`/init`が実行され、QEMU仮想ATAディスク上のファイルも読みます。掲載ログでは`Run /init as init process`が0.805419秒、読み出し例が0.816634秒、電源停止ログが0.819849秒です。記事は「電源投入からプログラムとディスク読み出しまで1秒未満」と表現しますが、時刻はKVMゲスト内のカーネルログです。hostがカーネルとinitrdを用意した後の実行であり、実機の電源投入、VideoCore firmware、SD初期化を含む実測とは確認できません。

| 技法 | 記事での実施状況 | BCM2837とRPi firmwareへの適用 | origin/mainでの採用状態 | 期待効果【推測】・コスト・6観点へのリスク | 検証案 |
|---|---|---|---|---|---|
| ROM、bootloader、firmwareを飛ばす | KVMがカーネルを直接ロード。Pi実機のfirmware計測なし | RPiのVideoCore firmware段階を置き換えたり丸ごと省いたりはできません。選択可能なfirmware設定の範囲に限られます | `config.txt:17,19`は`start_cd.elf`と`fixup_cd.dat`を指定。ただしRPi公式文書はcut-down版の選択に`gpu_mem=16`を必要とするとし、現設定にはその行がありません。実機での選択結果は未確認 | ①に効き得るが、firmwareとの不整合は起動不能につながる。②③の初期化も変わり得る | firmwareログ、実機UART、冷起動の電源投入からloginまでを測る |
| 最小カーネル、カーネル設定 | hostの一般的な`vmlinuz`を使用。自前で最小化する案は任意の提案 | Pi用カーネルを置き換える話とは別。対応するrootfs・ドライバーを落とす変更は限定して評価 | `bcm2711_defconfig`と追加fragmentを使用。周辺機能用設定を含む | 小さくなる可能性はあるが、未使用判定を誤ると②③④を損なう。ビルド時間と保守負担が増える | `Image`、モジュール、rootfsサイズ、QEMU機能試験 |
| 圧縮 | initrdをgzipで作成。kernel圧縮方式の比較なし | firmwareが読み込む`kernel8.img`の圧縮と、Linuxが後段で展開するinitrd/rootfsは別 | `post-image.sh:15-21`で`Image`をgzip化して`kernel8.img`にする。rootfsはSquashFS | SD読出し量を減らせる一方、A53の展開時間が増える【推測】。⑤と起動時間の測定が必要 | `kernel8.img`サイズ、QEMU `-icount`、実機の読出し時間 |
| initramfs対直接root | 小さなgzip cpio initrdを使う。kernelはcpioをRAM上のinitramfsへ展開して`/init`を実行 | Pi firmwareからLinuxへinitramfsを渡す構成は可能だが、記事の仮想環境とfirmware時間は同一視できない | `cmdline_rootfs_a.txt:1`と`cmdline_rootfs_b.txt:1`はrootデバイスを直接指定し、initramfsなし | 小initramfsなら初期処理を集約できる可能性。現在のA/B・mount・更新経路を移すと④⑤にリスク | `initramfs`のサイズ、root選択ログ、A/B試験 |
| initの置き換え | 1ファイルの静的`/init`がPID 1。devtmpfsをmountして仮想ディスクを読む | 可能だが、CardputerZeroのサービスを丸ごと置換できるわけではない | `configs/msd_cardputerzero_defconfig:13,15`でBusyBox initとmdevを採用し、起動スクリプトで機能を開始 | 立ち上がりは短くなる可能性があるが、②③④⑤⑥に高い影響。記事の単一initをそのまま移植しない | 各サービスの依存・起動時間、ホストテスト、実機全機能試験 |
| デバイス探索・ドライバー | devtmpfsを使い、QEMUのATA diskを認識してから読む。Piのprobe時間を測っていない | Pi用のprobe停止・削減は可能でも、対象デバイスの機能を失うおそれ | カーネルはCM0向けDTSと周辺機能を含む。`initcall_debug`による実機内訳は未取得 | ①の改善候補だが、②③への回帰リスクが大きい | `initcall_debug`ログ、QEMU機能、実機UART |
| 非同期probe・非同期起動 | 記事本文から使用を確認できず | 対応ドライバー単位で評価する必要 | 採用状況は未監査。設定だけで全probeの並列化を保証しない | 待ち時間を重ねる可能性【推測】。依存順の誤りは②③④の起動失敗につながる | boot traceで依存とクリティカルパスを確認 |
| XIP、hibernate、snapshot boot | 記事本文から使用を確認できず | SD（block device）はメモリマップできず XIP は適用不能。CONFIG_XIP_KERNEL は 32bit ARM+NOR 専用で arm64 対象外。AXFS は Buildroot が廃止【一次】 | その採用を示す設定は確認できない | 対応ストレージ・firmware・RAM保存経路の追加コストが大きい。⑤に強い影響 | 除外確定。[cramfs と XIP の調査](cramfs-xip.md) |
| CPU周波数・時計 | 記事はKVM実行環境を指定するが、CPU型番・周波数・固定設定を報告しない | firmwareの設定範囲内で比較できるが、過電圧・overclockは別のリスク | `arm_boost=1`を指定。カーネルbase configはCPUFreqとondemand governorを有効にする | 高い周波数ならCPU-bound処理が短くなる可能性【推測】。熱・電力・安定性を損なうと⑤⑥に影響 | 周波数・温度・消費電力と起動区間を同時採取 |
| ストレージの読み出し | 1 KiB block×1,024のrandom disk imageをQEMU仮想ATA diskとして読む。SDカード測定なし | SD速度・firmware・カード内部の挙動は再現しない | rootfsと`/data`はSD上。記事の速度値を転用できない | 低レイテンシ媒体なら記事と近づく可能性はあるが未測定。⑤の耐久性も別評価 | 実カードでcold/warm boot、読出しと同期書込みを測定 |
| 実機手順 | UEFI boot用USBを作る説明はあるが、1秒の実機測定結果はなし | 対象機器はCM0ではない | 本リポジトリの実機測定なし | 記事のheadlineを性能目標の根拠にしない | 電源投入からUART、login、各機能readyの複数endpointを記録 |
