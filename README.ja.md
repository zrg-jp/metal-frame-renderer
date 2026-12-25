<h1 align="center">Metal Frame Renderer</h1>

<!-- ADR-20261220-2329 -->

<p align="center">
  macOS の Metal で三角形メッシュを描画し、<br>
  連番の PNG を出力するコマンドラインツールです。
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT ライセンス"></a>
  <img src="https://img.shields.io/badge/platform-macOS-lightgrey.svg" alt="対応環境: macOS">
  <img src="https://img.shields.io/badge/GPU-Metal%20ray%20tracing-8a63d2.svg" alt="GPU: Metal レイトレーシング">
</p>

<p align="center">
  <a href="#特長">特長</a> •
  <a href="#最初の1枚を描く">最初の1枚</a> •
  <a href="#6秒のアニメーションを作る">アニメーション</a> •
  <a href="#構図と動きの調整">構図と動き</a> •
  <a href="#制限">制限</a> •
  <a href="#ドキュメント">ドキュメント</a><br>
  [<a href="README.md">English</a>]
  [日本語]
</p>

![真鍮の軌道を色とりどりの惑星が巡る天体模型のレンダリング例](docs/orrery.png)

## 特長

- カメラや物体の動きに合わせて、柔らかな影、光沢のある反射、被写界深度、モーションブラーを計算します。
- 既定のスタジオ照明に加え、`--lighting night` で発光する物体だけが灯りになる夜の照明を使えます。
- 横長、縦長、中心をずらした構図を `--size` と `--gate` で切り替えます。縦横比を変えても水平画角は変わりません。
- `0:180:15` のような範囲でフレームを選べます。`--check` は GPU を使わずに入力を検査し、`--resume` は中断した描画を続けます。既存の画像は上書きしません。
- シーンは数値を並べたバイナリファイルです。シーン内のコードは実行しません。付属の [Python スクリプト](examples/scene.py)で書き出せます。
- `make` で実行ファイルが1つできます。追加で導入するライブラリは libpng だけです。

## 最初の1枚を描く

Metal のコンピュートシェーダーでレイトレーシングが使える Mac に、
Xcode Command Line Tools、libpng 1.6、pkg-config、Python 3.9 以降を用意します。
Homebrew を使う場合は `brew install libpng pkgconf` でライブラリとビルド用ツールを導入できます。
作例の生成とテストは Python の標準ライブラリで動きます。

リポジトリの直下で次のコマンドを実行します。

```sh
make demo
open out/frames/0000.png
```

`make demo` は実行ファイル `build/mfr` をビルドし、天体模型のシーンを生成して
1280×720 の画像を1枚描きます。上の見本は同じシーンを 960×540、96 サンプルで描いたものです。

## 6秒のアニメーションを作る

```sh
python3 examples/orrery.py out/orbit --frames 180
build/mfr --check --exposures 3 out/orbit 0:180
build/mfr --size 1280x720 --samples 12 --exposures 3 --shutter 0.35 \
    --resume out/orbit out/movie 0:180
```

`0:180` は0番から179番までです。`0:180:15` で15枚ごとのプレビューも作れます。
`--check` は GPU を使わずに入力を検査します。

libx264 に対応した FFmpeg があれば、描いた画像を 30 fps の MP4 にまとめられます。

```sh
ffmpeg -n -framerate 30 -i out/movie/%04d.png -frames:v 180 \
    -c:v libx264 -pix_fmt yuv420p -movflags +faststart out/orbit.mp4
```

### 出力と再開

**シーンや設定を変えたときは新しい出力先を指定してください。**
`--resume` は読み込めて寸法の合う PNG を飛ばします。元の設定やシーンの一致までは調べません。
破損や寸法違いで停止した場合は、該当する画像を別の場所へ移してから再開してください。
`--resume` を付けない場合は、同名ファイルがあると上書きせずに停止します。

作例のシーン、連番の PNG、MP4 は `out/` に書き出し、実行ファイルのある `build/` と分けています。
`mfr` は描いた PNG を削除しません。再開や再エンコードに使えるよう残るので、
不要になったら `out/movie` などのディレクトリごと削除してください。

出力先には APFS などハードリンク対応のファイルシステムが必要です。PNG の権限は実行時の umask に従います。
同時に同じ画像を描いた場合は、先に保存したファイルを保持します。`--resume` では後続の処理がその画像を検査してからスキップします。
並列実行時はフレームの範囲を分けると重複を防げます。強制終了で残った `*.png.part.*` を削除するときは、
出力先を使うすべての処理が終わっていることを確認してください。

## 構図と動きの調整

- `--size 1080x1920 --gate 0,0,0.46` で中央に寄った縦長の構図になります。
  `--gate X,Y,S` の単位はセンサーの幅です。X は右、Y は下への画角の移動量で、S を小さくすると拡大します。
- `--samples` は各露光で画素ごとに計算するサンプル数です。
  `--shutter` で露光時間をフレーム単位で決めます。露光時間が正で `--exposures` が2以上のとき、
  [補間できる前後フレーム](docs/specification.ja.md#露光とカット)の姿勢を使います。
- `--cut 90` で89番と90番の間の補間を止められます。複数回指定できます。

- `--lighting night` で夜の照明になります。暗い夜空の下、発光強度が 0.5 以上の物体が灯りとなって周囲を照らします。
  詳しくは[夜の照明](#夜の照明)を参照してください。

全オプションは `build/mfr --help` で確認できます。オプションはシーンのパスより前に置きます。
入力先や出力先の名前が `-` で始まるときは、シーンのパスの直前に `--` を挟んでください。

### 夜の照明

`--lighting night` は、スタジオ照明の代わりに暗い夜空とシーン自身の発光体で照らします。
発光強度が 0.5 以上の物体は灯りになります。形状を囲む球を作り、その球から柔らかい影つきで周囲を照らします。
灯りの色は線形のアルベドに発光強度を掛けたものです。1 フレームに置ける灯りは 4 つまでで、
5 つ目があると停止します（`--check` でも同じです）。発光強度が 0.5 未満の物体は自分の色で光るだけで、
他の物体は照らしません。灯りは物体の変換に従うので、動く灯りでもモーションブラーを使えます。
灯りは白熱した見た目になります。縁は材質の暖色のままで、中心にかけてクリーム色へ明るくなり、
明るい部分は柔らかい光の滲み（ブルーム）となって暗い周囲へ広がります。ブルームは画像の幅に比例した大きさで、
960×540 では数十ミリ秒の追加です。夜の照明のときだけ働きます。
指定しなければ従来と同じ出力で、発光は物体を明るくするだけです。

作例の天体模型には夜版があります。中央の球が灯りで、カメラと形状は昼版と同じです。

```sh
python3 examples/orrery.py --night out/orbit-night
build/mfr --lighting night --size 960x540 --samples 96 out/orbit-night out/night 0
```

夜のシーンでは、灯りの光だけを受ける地面（作例は中間の灰色）にし、灯り以外の自己発光を避けるのが基本です。球でない灯りも、形状を囲む球として扱います。

## シーンを作る

自分のシーンを作るには [三角形1枚の例](docs/scene-format.md#one-triangle) と
[天体模型のコード](examples/orrery.py) を参照してください。

## 制限

照明は固定のスタジオ照明か、`--lighting night` の夜空と最大 4 つの球状の発光体だけです。画像テクスチャ、ボーンによる変形、CPU での描画には対応していません。

## ドキュメント

| 文書 | 内容 |
| --- | --- |
| [仕様書](docs/specification.ja.md) | 実行モード、入力の検査、露光とカット、カメラ、既存 PNG の判定、終了状態 |
| [実測比較](docs/benchmark.ja.md) | Apple M3 で Blender の EEVEE・Cycles、Mitsuba 3 と同じ天体模型を描き、連番の所要時間、仕上がり、発光や再開時の挙動を比べた結果 |
| [シーン形式](docs/scene-format.md)（英語） | 三角形1枚の例、バイナリの配置、時刻とメッシュの再利用 |
| [決定の記録](docs/adr/README.md) | カメラとシーン形式、仕様書の書き方、CI の構成を決めた経緯 |
| [English README](README.md) | 英語版。全オプションの表があります |

## テスト

[GitHub Actions](.github/workflows/ci.yml) は push とプルリクエストのたびに macOS で
`make test` を実行します。実行ファイルをビルドし、GPU を使わずに天体模型の全 180 フレーム、
入力や PNG の再開条件、カメラの計算を検査します。

- `make test-core` は設定、補間、シーンの書き出しとバイナリ形式を検査します。
  この検査は `make test` にも含まれます。macOS と Linux で C++17 コンパイラ、Make、
  Python 3.9 以降があれば実行できます。GCC を使う場合は `make test-core CXX=g++` とします。
- `make test-gpu` はレイトレーシング対応の Mac でシェーダーをコンパイルし、
  実際の描画結果と再開処理を検査します。

## ライセンス

ソース、作例、見本画像は [MIT ライセンス](LICENSE) です。
[libpng](https://www.libpng.org/pub/png/src/libpng-LICENSE.txt) はローカル環境のものを利用します。
