# tochi-sagashi（土地探しアプリ）

駅からの距離とハザード情報などを AND/OR で組み合わせ、条件を満たす**候補エリア（100mメッシュ）**を地図に表示する Web アプリです。
売出物件の集約は行いません。表示する場所は売出中ではなく、売却意思も不明です。

- 要件定義書: https://claude.ai/artifact/CZDc6ryEidpMmh1GK57eEU
- 技術設計書: https://claude.ai/artifact/H3Vo7EkX6M91T4Dg55FXGP

## 構成（サーバーなし）

```
batch/   月次バッチ（Python）: 取得 → 100mメッシュ判定 → Arrow 書き出し → 検査
web/     画面（Vite + React + MapLibre）。絞り込みはブラウザの Web Worker で実行
wrangler.jsonc  Cloudflare Workers 静的アセット配信の設定（workers.dev）
```

配信データ（`web/public/data/`）:

| パス | 中身 |
|---|---|
| `manifest.json` | 版、列の定義、出典、市区町村の一覧 |
| `v{版}/mesh/{市区町村コード}.arrow.gz` | OSM 由来以外の列 |
| `v{版}/osm/{市区町村コード}.arrow.gz` | OSM 由来の列（ODbL 1.0） |
| `v{版}/area/`・`v{版}/poi/` | 町丁目・集落、駅・施設の名称 |

列は `batch/landbatch/schema.py` が唯一の定義元です。1行足せば manifest 経由で画面の条件項目にも出ます。

## 現在の状態

東京都の区市町村（島しょ部を除く）を、国土数値情報・ハザードマップポータル・OpenStreetMap・e-Stat・警視庁のデータで判定し、
https://tochi-sagashi.sys-tile.workers.dev で公開しています（main への取り込みで Cloudflare が自動で公開）。
取引価格（不動産情報ライブラリ API）と長野県は未対応です。

区市町村の判定は `.github/workflows/build-pref.yml`（`python -m landbatch.many`）で、4つに分けて並列に動かします。

毎月2日 3:00（日本時間）に `.github/workflows/monthly-batch.yml` が東京都→長野県の順に build-pref を呼び出し、判定結果を main に積みます。埼玉県・神奈川県は3か月に1回（1・4・7・10月）、続けて神奈川県→埼玉県の順に判定します（両県とも住める土地だけ）。公開ページは Cloudflare Workers Builds が main への push を拾って更新します。

### 近所の施設（神社・寺・喫茶店・本屋・図書館）

OpenStreetMap のタグから施設を拾い、徒歩分と半径1km以内の数を列にしています（タグの対応は `batch/landbatch/osm.py` の `SPOTS`）。
毎月の判定で一緒に更新されます。施設を増やしたときなど、施設の列だけをすぐ入れ直したい場合は `.github/workflows/spots.yml` を動かします
（公開済みの版を読み、ほかの列はそのまま残します）。集計は `reports/spots.md` に出ます。

### 不動産情報ライブラリ API の差し替えやすさ

API 利用約款の確認（加工値を静的ファイルで公開してよいか）が未了のため、取得元は差し替え式にしています。

- `batch/landbatch/sources/reinfolib.py` … API から XYZ タイル（z=14）で取得。1秒1件、生データはキャッシュ
- `batch/landbatch/sources/geojson_dir.py` … 国土数値情報の一括 DL を GeoJSON にしたものを読む
- `batch/landbatch/layers.py` … 列ごとに、どの取得元のどのデータを使うか

約款上使えない場合は、`layers.py` の対応を国土数値情報に寄せ、取得元を `geojson_dir` にするだけで判定処理と画面は変わりません。

## 開発

```bash
# バッチ
python -m venv .venv && . .venv/bin/activate
pip install -r batch/requirements.txt   # 版とハッシュを固定したもの
cd batch && python -m pytest -q tests
python -m landbatch demo --out ../web/public/data   # デモデータを作り直す

# 画面
cd web && npm install
npm run dev          # http://localhost:5173
npx vitest run       # 絞り込みエンジンのテスト
npm run build
```

### 依存とセキュリティ

- Python の依存は `batch/requirements.in` に書き、次のコマンドで `batch/requirements.txt`（版とハッシュを固定）を作り直します。
  `cd batch && uv pip compile requirements.in -o requirements.txt --generate-hashes --python-version 3.13 --python-platform linux`
- GitHub Actions はコミット SHA で固定し、更新は Dependabot が月1回 PR にします（`.github/dependabot.yml`）。
- 書き込み用のトークンは、結果をコミットする手順（`.github/scripts/commit-and-push.sh`）にだけ渡します。
- 画面のセキュリティヘッダーは `web/public/_headers` にあります。地図タイルなど外部の取得先を増やすときは、CSP の `img-src` と `connect-src` にも足してください。

## ライセンス

ソースコードは MIT（`LICENSE`）。データは各出典の条件に従います。OSM 由来の `osm/` 以下は ODbL 1.0 です。
