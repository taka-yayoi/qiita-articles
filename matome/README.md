# まとめページの分類ルール

Databricks記事のまとめページ(その1〜その4)に、記事をどの見出しで載せるかを決めるためのルールです。

## ファイル

- `assignments.json`: 記事ID → ページと見出しの対応表。`scripts/update_matome.py` がこのとおりに4ページを直す
- `config.json`: 新しく作る見出し (`sections`) と、4ページの冒頭に出す「定期的に更新しているページ」の枠 (`quick_links`)

## assignments.json の書き方

```json
"記事ID": {
  "page": "matome4",
  "section": "## Genie Code",
  "date": "2026-11-18",
  "title": "記事タイトル"
}
```

- `page`: `matome1`〜`matome4`。まとめページに載せない記事は `null`
- `section`: 見出しの行をそのまま書く (`# ` や `## ` を含む)。載せない記事は `null`
- `locked`: `true` の行は人が決めた分類。自動で書き換えない
- 分類を直すときは `section` (と `page`) を書き換えて push する。次の実行で記事の行が移動する

## 見出しを足すとき

`config.json` の `sections` に、ページ、見出し、どの見出しの前に置くかを足す。ページに見出しがなければスクリプトが作る。

## 分類のルール

1. 1つの記事は1つの見出しにだけ入れる
2. 記事の題材で決める。タグの並び順や、タイトルに含まれる語だけで決めない。判断がつかないときは `public/<記事ID>.md` の本文を読む
3. 製品や機能の見出しがあれば、そこを優先する (例: Genie Code の記事は「AIエージェント開発」ではなく「Genie Code」)
4. ハンズオンやワークショップの資料は、題材の見出しに入れる (例: Genie Code ワークショップ → Genie Code)
5. ジョブのタスク種別の記事は「ジョブ管理」に入れる
6. 合う見出しがない記事は、無理に近い見出しへ入れない。対応表に足さず、実行結果で報告する
7. Databricks と関係のない記事は `page` と `section` を `null` にする

## 2026年12月に足した見出しの定義

| ページ | 見出し | 入れる記事 |
|---|---|---|
| その1 | 登壇・コミュニティ | 登壇の報告、JEDAI やもくもく会の開催レポート、アドベントカレンダー |
| その1 | 振り返り・見解 | 年や入社年数の振り返り、製品の歴史、機能検証を伴わない考えを述べる記事 |
| その3 | AI関数 | ai_query、ai_embed、ai_decide などの AI 関数 |
| その4 | LLMジャッジ | LLM ジャッジの作り方、確かめ方、使い分け。判定モデル (Jev など) を含む |
| その4 | Unity Gateway | Unity Gateway (統合トレーステーブル、Insights、サービスポリシー) |
| その4 | Omnigent・ハーネス | Omnigent、ハーネス、メタハーネス、関連書籍 |
| その4 | Genie | Genie 全体の話、ZeroOps など小見出しに入らないもの |
| その4 | Genie Agent | Genie Agent (旧 Genie スペース)、ベンチマーク、サブエージェント |
| その4 | Genie One | Genie One |
| その4 | Genie Code | Genie Code、Genie Code CLI |

MLflow の機能 (トレース、評価の API、レビューキューなど) の記事は「MLflow」に入れる。LLM ジャッジそのものを扱う記事だけを「LLMジャッジ」に入れる。
