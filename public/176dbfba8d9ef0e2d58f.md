---
title: Databricks のバイテンポラル AUTO CDC を試す：SCDタイプ2との違いは、直す前の内容を残すかどうか
tags:
  - Databricks
  - LakeFlow
  - CDC
  - scd
  - データエンジニアリング
private: false
updated_at: '2026-12-22T13:26:31+09:00'
id: 176dbfba8d9ef0e2d58f
organization_url_name: databricks
slide: false
ignorePublish: false
posting_campaign_uuid: null
agreed_posting_campaign_term: false
---
# はじめに

Lakeflow Spark宣言型パイプライン (SDP) の AUTO CDC に、SCDタイプ1、SCDタイプ2に続く3つ目の保存形式として「バイテンポラル」が加わっています。

- [バイテンポラル AUTO CDC](https://docs.databricks.com/aws/ja/ldp/cdc-bitemporal)
- [AUTO CDC APIs: パイプラインによるチェンジデータキャプチャの簡素化](https://docs.databricks.com/aws/ja/ldp/cdc)

ドキュメントには「2つのタイムラインで履歴を記録する」とあります。ただ、SCDタイプ2もすでに履歴を持っています。何が増えるのか、増えたものを何に使うのかが、私は読んだだけでは分かりませんでした。

実際に動かして、ようやく整理できました。違いは1つです。

- SCDタイプ2: 訂正が届いたら履歴を直す。直す前の内容は残らない
- バイテンポラル: 訂正が届いたら履歴を直す。直す前の内容も残す

この記事では、この「直す前の内容も残す」がテーブルの上でどう実現されているのかと、残した内容をどういう場面で使うのかを書いていきます。

# SCDタイプ2は履歴を持つが、訂正が届くと書き換える

SCDタイプ2のテーブルは、`__START_AT` と `__END_AT` の2列で「この値がいつからいつまで有効だったか」を持ちます。役職のテーブルなら、「1月1日からオーナー、3月1日からマネージャー」という変遷が残ります。

イベントが順番どおりに届いている間は、行が後ろに足されていくだけです。過去の行は変わりません。

変わるのは、次のようなイベントが届いたときです。

- 有効日が過去にさかのぼるイベント (2月1日付の異動が、3月15日になって届く)
- すでに取り込んだ値の訂正 (最初からエンジニアではなくアナリストだった)

SCDタイプ2は、こうしたイベントを受け取ると履歴を正しい内容に直します。これ自体は望ましい動きです。ただし、直した後のテーブルには、直す前に何と書いてあったかは残りません。

バイテンポラルは、ここで直す前の行を消さずに残します。そのために、イベントに付いている2種類の日付を両方使います。

| ドキュメントでの呼び方 | 意味 | 指定する句 | 今回の例の列 |
|---|---|---|---|
| ビジネス時間 | その変更が実際に有効になった日 | `SEQUENCE BY` | `effectiveDate` (発令日) |
| システム時間 | システムがその変更を記録した日時 | `SYSTEM SEQUENCE BY` | `recordedAt` (登録日時) |

SCDタイプ2が使うのはビジネス時間だけです。バイテンポラルでは、システム時間が加わります。

# 題材: 登録が漏れた異動

ドキュメントの例と同じデータを使います。人事システムから役職の変更イベントが届く、という設定です。登場するのは Chris と Dana の2人です。

データだけでは使いどころが見えにくいので、ここに私の想定を1つ足します。「役職に応じた手当を、このテーブルを見て計算している」という想定です。

![bitemporal_01_story.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/6dfc5598-44f7-48f7-8f94-e5e7a6d7cab2.png)

Chris の出来事を時間順に並べると、こうなります。

- 2月1日: オーナーからチームリーダーに異動した。人事システムへの登録が漏れた
- 3月1日: マネージャーに昇進した。これは当日に登録された
- 3月10日: 給与担当が2月分の手当を計算した。テーブル上の2月の Chris はオーナーだった
- 3月15日: 人事担当が登録漏れに気づき、2月1日付の異動を登録した
- 6月: 監査で「2月の Chris はチームリーダーなのに、なぜオーナーの手当が支払われているのか」と聞かれた

3月10日の計算は、訂正が届く前のテーブルを使っています。6月の質問に答えるには、3月10日時点のテーブルの内容が必要です。

# バイテンポラルのテーブルを作る

## ソーステーブル

イベントは5件です。Dana については、4月1日に「最初からアナリストだった」という訂正が届きます。カタログ名は自分の環境に合わせて書き換えてください。

```sql
CREATE SCHEMA IF NOT EXISTS takaakiyayoi_catalog.bitemporal_demo;

CREATE TABLE takaakiyayoi_catalog.bitemporal_demo.employees_cdf (
  employeeId INT,
  name STRING,
  role STRING,
  operation STRING,
  effectiveDate DATE,      -- 発令日 (ビジネス時間)
  recordedAt TIMESTAMP     -- 人事システムへの登録日時 (システム時間)
);

INSERT INTO takaakiyayoi_catalog.bitemporal_demo.employees_cdf VALUES
  -- 初期ロード。Dana の役職は誤って登録されている
  (1, 'Chris', 'Owner',     'INSERT', DATE'2025-01-01', TIMESTAMP'2025-01-02 09:00:00'),
  (2, 'Dana',  'Engineer',  'INSERT', DATE'2025-01-01', TIMESTAMP'2025-01-02 09:00:00'),
  -- 昇進。発令日と同じ日に登録された
  (1, 'Chris', 'Manager',   'UPDATE', DATE'2025-03-01', TIMESTAMP'2025-03-01 09:00:00'),
  -- 登録漏れ。発令日は 2/1 だが、登録は 3/15
  (1, 'Chris', 'Team Lead', 'UPDATE', DATE'2025-02-01', TIMESTAMP'2025-03-15 09:00:00'),
  -- 訂正。発令日は初期ロードと同じ 1/1 で、登録は 4/1
  (2, 'Dana',  'Analyst',   'UPDATE', DATE'2025-01-01', TIMESTAMP'2025-04-01 09:00:00');
```

## パイプライン

ETL パイプラインを作り、次の SQL を置いて実行します。

```sql
CREATE OR REFRESH STREAMING TABLE takaakiyayoi_catalog.bitemporal_demo.employees_bitemporal;

CREATE FLOW apply_cdc AS AUTO CDC INTO
  takaakiyayoi_catalog.bitemporal_demo.employees_bitemporal
FROM stream(takaakiyayoi_catalog.bitemporal_demo.employees_cdf)
KEYS (employeeId)
APPLY AS DELETE WHEN operation = 'DELETE'
SEQUENCE BY effectiveDate          -- ビジネス時間
SYSTEM SEQUENCE BY recordedAt      -- システム時間。バイテンポラルで加わる行
COLUMNS * EXCEPT (operation)
STORED AS BITEMPORAL;              -- SCD TYPE 2 の代わりにこう書く
```

SCDタイプ2の定義と違うのは2か所だけです。`SYSTEM SEQUENCE BY` の行が増え、`STORED AS` が `BITEMPORAL` になります。

ドキュメントの手順では、イベントを1件足すたびにパイプラインを実行します。今回は5件を最初に全部入れて、パイプラインを1回だけ実行しました。

## 5件のイベントから7行ができる

できあがったテーブルを見ます。

```sql
SELECT employeeId, name, role, __START_AT, __END_AT, __SYSTEM_START_AT, __SYSTEM_END_AT
FROM takaakiyayoi_catalog.bitemporal_demo.employees_bitemporal
ORDER BY employeeId, __SYSTEM_START_AT, __START_AT;
```

| name | role | __START_AT | __END_AT | __SYSTEM_START_AT | __SYSTEM_END_AT |
|---|---|---|---|---|---|
| Chris | Owner | 2025-01-01 | null | 2025-01-02 09:00 | 2025-03-01 09:00 |
| Chris | Owner | 2025-01-01 | 2025-03-01 | 2025-03-01 09:00 | 2025-03-15 09:00 |
| Chris | Manager | 2025-03-01 | null | 2025-03-01 09:00 | null |
| Chris | Owner | 2025-01-01 | 2025-02-01 | 2025-03-15 09:00 | null |
| Chris | Team Lead | 2025-02-01 | 2025-03-01 | 2025-03-15 09:00 | null |
| Dana | Engineer | 2025-01-01 | null | 2025-01-02 09:00 | 2025-04-01 09:00 |
| Dana | Analyst | 2025-01-01 | null | 2025-04-01 09:00 | null |

ドキュメントに載っている最終結果と同じ7行になりました。SCDタイプ2にもある2列に、2列が加わっています。

- `__START_AT` と `__END_AT`: その役職が有効だった期間
- `__SYSTEM_START_AT` と `__SYSTEM_END_AT`: その行が、直されずにテーブルに載っていた期間

`__SYSTEM_END_AT` が null の行は、今のテーブルの内容です。日時が入っている行が、直す前の内容です。その日時は「この行はここで直された」という印になっています。

# 訂正のたびに、行を閉じて新しい行を足している

Chris の5行を、届いたイベントの順に追います。

![bitemporal_02_history_changes.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/1b654935-e5f9-4d7f-a7e0-ebf1617ece4e.png)

図の3つの段は、それぞれの期間にテーブルに載っていた Chris の履歴です。

- 1月2日に初期ロードが届いた。「1月1日からオーナー」の1行ができた
- 3月1日に昇進が届いた。「1月1日からオーナー (終わりなし)」の行は、3月1日で閉じられた。代わりに「3月1日までオーナー」と「3月1日からマネージャー」の2行が足された
- 3月15日に登録漏れの分が届いた。「3月1日までオーナー」の行は、3月15日で閉じられた。代わりに「2月1日までオーナー」と「2月1日から3月1日までチームリーダー」の2行が足された

パイプラインは、既存の行の役職や期間を書き換えていません。行っているのは、`__SYSTEM_END_AT` に日時を入れて閉じることと、新しい行を足すことだけです。

マネージャーの行は、3月15日のイベントの影響を受けないので閉じられていません。図の2段目と3段目のマネージャーは、テーブル上では同じ1行です。箱を数えると、灰色の4つと紫の1つで5行になります。

SCDタイプ2で同じデータを処理すると、残るのは図の一番下の段だけです。バイテンポラルは、上の2段も残しています。

Dana の訂正も同じ動きです。エンジニアの行が4月1日で閉じられ、アナリストの行が足されています。2行の `__START_AT` と `__END_AT` は同じで、違うのはテーブルに載っていた期間だけです。

# 直す前の内容を取り出す

## 今のテーブルの内容だけを見る

`__SYSTEM_END_AT IS NULL` で絞ると、訂正がすべて反映された履歴になります。

```sql
SELECT employeeId, name, role, __START_AT, __END_AT
FROM takaakiyayoi_catalog.bitemporal_demo.employees_bitemporal
WHERE __SYSTEM_END_AT IS NULL
ORDER BY employeeId, __START_AT;
```

| name | role | __START_AT | __END_AT |
|---|---|---|---|
| Chris | Owner | 2025-01-01 | 2025-02-01 |
| Chris | Team Lead | 2025-02-01 | 2025-03-01 |
| Chris | Manager | 2025-03-01 | null |
| Dana | Analyst | 2025-01-01 | null |

この4行が、SCDタイプ2のテーブルで見られる内容にあたります。普段の分析は、この絞り込みを入れておけばSCDタイプ2と同じ感覚で書けます。

## ある時点でテーブルに載っていた内容を見る

システム時間の2列で絞ると、過去のある時点でテーブルに載っていた内容を取り出せます。3月2日時点を見てみます。

```sql
SELECT employeeId, name, role, __START_AT, __END_AT
FROM takaakiyayoi_catalog.bitemporal_demo.employees_bitemporal
WHERE __SYSTEM_START_AT <= TIMESTAMP'2025-03-02 00:00:00'
  AND (__SYSTEM_END_AT > TIMESTAMP'2025-03-02 00:00:00' OR __SYSTEM_END_AT IS NULL)
ORDER BY employeeId, __START_AT;
```

| name | role | __START_AT | __END_AT |
|---|---|---|---|
| Chris | Owner | 2025-01-01 | 2025-03-01 |
| Chris | Manager | 2025-03-01 | null |
| Dana | Engineer | 2025-01-01 | null |

チームリーダーの行はまだなく、Dana はエンジニアのままです。図の2段目と同じ内容が返っています。

## 2月15日の役職を、2つの時点のテーブルで聞く

監査の質問に戻ります。知りたいのは「3月10日に手当を計算したとき、テーブルは2月15日の Chris の役職を何と答えたか」です。

![bitemporal_03_feb15.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/318dea86-6043-44fb-80bc-7ff81876c1e0.png)

役職の期間と、テーブルに載っていた期間の両方で絞ります。

```sql
SELECT employeeId, name, role
FROM takaakiyayoi_catalog.bitemporal_demo.employees_bitemporal
WHERE __START_AT <= DATE'2025-02-15'                      -- 2月15日に有効だった役職
  AND (__END_AT > DATE'2025-02-15' OR __END_AT IS NULL)
  AND __SYSTEM_START_AT <= TIMESTAMP'2025-03-10 00:00:00' -- 3月10日時点でテーブルに載っていた行
  AND (__SYSTEM_END_AT > TIMESTAMP'2025-03-10 00:00:00' OR __SYSTEM_END_AT IS NULL)
ORDER BY employeeId;
```

| name | role |
|---|---|
| Chris | Owner |
| Dana | Engineer |

システム時間の日時を、訂正がすべて届いた後の `2025-12-31 00:00:00` に変えて同じクエリを実行すると、結果はこう変わります。

| name | role |
|---|---|
| Chris | Team Lead |
| Dana | Analyst |

同じ「2月15日の役職」でも、どの時点のテーブルで聞くかで答えが変わります。3月10日の計算でオーナーの手当が出たのは、その時点のテーブルの内容がオーナーだったからだと、テーブルだけで説明できます。

# 訂正前のデータで出した結果を、後から説明するために使う

6月の監査の場面を、2つの保存形式で比べます。

SCDタイプ2の場合、3月15日の時点でテーブルは「2月はチームリーダー」に書き換わっています。給与担当が「計算したときはオーナーと出ていました」と答えても、テーブルにその痕跡はありません。計算の手順を誤ったのか、計算に使ったデータが後から変わったのか。テーブルからは区別がつきません。

バイテンポラルの場合、先ほどのクエリで次のことが分かります。

- 3月10日時点のテーブルでは、2月の Chris はオーナーだった。計算は当時のデータどおりだった
- オーナーの行は3月15日に閉じられている。原因は登録の遅れだった
- 3月10日時点の内容と今の内容で違うのは、2月1日から3月1日の期間だけ。精算が必要なのは2月分の手当だけ

この機能が役に立つのは、次の3つがそろう業務です。

- 実際に有効になった日と、システムに登録された日がずれる
- ずれている間に、誰かがそのデータを使って何かを決める
- 後から、その決定の根拠を説明するか、やり直す範囲を特定する必要がある

ドキュメントが用途として挙げている監査、規制報告、過去の判断の再現は、どれもこの形をしています。

逆に、3つのどれかが欠けるならSCDタイプ2で足ります。たとえば住所録で、届けが出た日をそのまま `SEQUENCE BY` に使っている場合です。行は後ろに足されるだけで、過去の行は書き換わりません。直す前の内容がそもそも生まれないので、残す仕組みも要りません。

# 使う前に押さえておく点

## システム時間はソースの列で決まる

`__SYSTEM_START_AT` に入るのは、パイプラインがテーブルに書き込んだ時刻ではありません。`SYSTEM SEQUENCE BY` に指定した列の値です。

今回パイプラインを実行したのは2026年12月ですが、`__SYSTEM_START_AT` には2025年の日時が入りました。5件をまとめて1回で処理しても、1件ずつ処理するドキュメントの手順と同じ結果になったのは、このためです。

つまり、「システムがいつ知ったか」を表す列がソース側に必要です。ソースにその列がない場合は、取り込みの段階で作っておくことになります。ドキュメントのスナップショットの例では、Delta のコミット時刻 (`_commit_timestamp`) やジョブの実行時刻 (`current_timestamp()`) をこの列として使っています。

## 要件と制限

- パイプラインは、サーバレスか、Pro または Advanced エディションである必要がある (AUTO CDC 共通の要件)
- `AUTO CDC FROM SNAPSHOT` はバイテンポラルに対応していない。スナップショットしかないソースは、変更フィードに変換してから流す。方法はドキュメントに2つ載っている
- 1つのバイテンポラルのテーブルに、複数の AUTO CDC フローから書き込むことはできない
- `TRACK HISTORY ON`、`COLUMNS TO UPDATE`、`IGNORE NULL UPDATES`、`APPLY AS TRUNCATE WHEN` は使えない

Azure Databricks のドキュメントでは、2026年12月時点でベータと記載されています。利用する際は、お使いのクラウドのドキュメントで状況を確認してください。

# まとめ

バイテンポラル AUTO CDC を動かして分かったことをまとめます。

- **SCDタイプ2との違いは、訂正が届いたときに直す前の内容を残すかどうか**
- 定義の違いは2か所。`SYSTEM SEQUENCE BY` を足し、`STORED AS BITEMPORAL` と書く
- パイプラインは既存の行を書き換えない。`__SYSTEM_END_AT` に日時を入れて閉じ、新しい行を足す
- `__SYSTEM_END_AT IS NULL` で絞ると、SCDタイプ2と同じ内容になる
- システム時間の2列で絞ると、過去のある時点でテーブルに載っていた内容を取り出せる
- **役に立つのは、訂正前のデータで出した結果を、後から説明したりやり直したりする必要がある業務**
- システム時間はソースの列の値で決まる。パイプラインの実行時刻ではない

一番の収穫は、「時間軸が2つある」という説明からいったん離れて、「直す前の内容を残す」と捉え直せたことでした。4つの列も、システム時間で絞るクエリも、そのための手段です。SCDタイプ2で運用しているテーブルで、「訂正前は何と書いてあったのか」を聞かれて困った経験があるなら、試す価値があります。

# 参考リンク

- [バイテンポラル AUTO CDC](https://docs.databricks.com/aws/ja/ldp/cdc-bitemporal)
- [AUTO CDC APIs: パイプラインによるチェンジデータキャプチャの簡素化](https://docs.databricks.com/aws/ja/ldp/cdc)
- [チェンジデータキャプチャとスナップショット](https://docs.databricks.com/aws/ja/data-engineering/what-is-cdc)
- [AUTO CDC INTO (パイプライン)](https://docs.databricks.com/aws/ja/ldp/developer/ldp-sql-ref-apply-changes-into)

### はじめてのDatabricks

[はじめてのDatabricks](https://qiita.com/taka_yayoi/items/8dc72d083edb879a5e5d)

### Databricks無料トライアル

[Databricks無料トライアル](https://databricks.com/jp/try-databricks)
