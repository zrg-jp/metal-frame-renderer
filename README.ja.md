# Metal Frame Renderer

macOS の Metal で三角形メッシュを描画し、連番の PNG を出力するコマンドラインツールです。
カメラや物体の動きに合わせて、柔らかな影、光沢のある反射、被写界深度、モーションブラーを計算します。

[English](README.md) · [シーン形式](docs/scene-format.md) · [MIT ライセンス](LICENSE)

[Apple M3での実測比較](docs/benchmark.ja.md)では、BlenderのEEVEE・Cycles、Mitsuba 3と
同じ天体模型を描き、連番の所要時間、仕上がり、発光や再開時の挙動を比較しています。

![真鍮の軌道を色とりどりの惑星が巡る天体模型のレンダリング例](docs/orrery.png)

## 最初の1枚を描く

Metal のコンピュートシェーダーでレイトレーシングが使える Mac に、
Xcode Command Line Tools、libpng 1.6、pkg-config、Python 3.9 以降を用意します。
Homebrew を使う場合は `brew install libpng pkgconf` でライブラリとビルド用ツールを導入できます。
作例の生成とテストは Python の標準ライブラリで動きます。

リポジトリの直下で次のコマンドを実行します。

```sh
make demo
open build/frames/0000.png
```

`make demo` は実行ファイル `build/mfr` をビルドし、天体模型のシーンを生成して
1280×720 の画像を1枚描きます。上の見本は同じシーンを 960×540、96 サンプルで描いたものです。

## 6秒のアニメーションを作る

```sh
python3 examples/orrery.py build/orbit --frames 180
build/mfr --check --exposures 3 build/orbit 0:180
build/mfr --size 1280x720 --samples 12 --exposures 3 --shutter 0.35 \
    --resume build/orbit build/movie 0:180
```

`0:180` は0番から179番までです。`0:180:15` で15枚ごとのプレビューも作れます。
`--check` は GPU を使わずに入力を検査します。libx264 に対応した FFmpeg があれば、
30 fps の MP4 にまとめられます。

```sh
ffmpeg -n -framerate 30 -i build/movie/%04d.png -frames:v 180 \
    -c:v libx264 -pix_fmt yuv420p -movflags +faststart build/orbit.mp4
```

**シーンや設定を変えたときは新しい出力先を指定してください。**
`--resume` は読み込めて寸法の合う PNG を飛ばします。元の設定やシーンの一致までは調べません。
破損や寸法違いで停止した場合は、該当する画像を別の場所へ移してから再開してください。
`--resume` を付けない場合は、同名ファイルがあると上書きせずに停止します。

出力先には APFS などハードリンク対応のファイルシステムが必要です。PNG の権限は実行時の umask に従います。
同時に同じ画像を描いた場合は、先に保存したファイルを保持します。`--resume` では後続の処理がその画像を検査してからスキップします。
並列実行時はフレームの範囲を分けると重複を防げます。強制終了で残った `*.png.part.*` を削除するときは、
出力先を使うすべての処理が終わっていることを確認してください。

## 構図と動きの調整

- `--size 1080x1920 --gate 0,0,0.46` で中央に寄った縦長の構図になります。
  `--gate X,Y,S` の単位はセンサーの幅です。X は右、Y は下への画角の移動量で、S を小さくすると拡大します。
- `--samples` は各露光で画素ごとに計算するサンプル数です。
  `--exposures` を2以上にすると、前後フレームの姿勢を補間します。
  `--shutter` で露光時間をフレーム単位で決めます。
- `--cut 90` で89番と90番の間の補間を止められます。複数回指定できます。

自分のシーンを作るには [三角形1枚の例](docs/scene-format.md#one-triangle) と
[天体模型のコード](examples/orrery.py) を参照してください。
照明は固定です。画像テクスチャ、ボーンによる変形、CPU での描画には対応していません。

全オプションは `build/mfr --help` で確認できます。オプションはシーンのパスより前に置きます。
入力先や出力先の名前が `-` で始まるときは、シーンのパスの直前に `--` を挟んでください。
`make test` で入力検査とカメラの計算を、`make test-gpu` で実際の描画をテストできます。

ソース、作例、見本画像は [MIT ライセンス](LICENSE) です。
[libpng](https://www.libpng.org/pub/png/src/libpng-LICENSE.txt) はローカル環境のものを利用します。
