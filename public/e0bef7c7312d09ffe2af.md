---
title: Claude のカスタムコネクタで Databricks SQL MCP server につなぐ：OAuth アプリのスコープと「常に許可」の設定
tags:
  - Databricks
  - Claude
  - MCP
  - OAuth
  - UnityCatalog
private: false
updated_at: '2026-12-08T11:15:38+09:00'
id: e0bef7c7312d09ffe2af
organization_url_name: databricks
slide: false
ignorePublish: false
posting_campaign_uuid: null
agreed_posting_campaign_term: false
---
# はじめに

Claude のカスタムコネクタを使うと、ブラウザ版の Claude から Databricks のマネージド MCP サーバーを呼び出せます。今回は、Databricks SQL MCP server(`/api/2.0/mcp/sql`)をカスタムコネクタでつなぎ、読み取り専用のツールを承認なしで使えるところまでを手を動かして確かめました。

- [Databricks SQL MCP サーバー](https://docs.databricks.com/aws/ja/agents/mcp-tools/databricks-sql)
- [パートナー OAuth アプリケーションを有効または無効にする](https://docs.databricks.com/aws/ja/integrations/enable-disable-oauth)
- [Get started with custom connectors using remote MCP](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)(Claude のヘルプ)

手順そのものは数分で終わりますが、途中で「なぜつながらないのか」「なぜ毎回承認を求められるのか」で迷いやすいポイントが2つあります。そのしくみも含めて書いていきます。

# 先にしくみを押さえる

カスタムコネクタまわりで決まっていることは、次の2つに分けて考えると見通しがよくなります。

- **つながるかどうかは、OAuth のスコープで決まる**
- **承認を求められるかどうかは、ツールの宣言で決まる**

## つながるかどうか: OAuth のスコープ

カスタムコネクタを追加すると、Claude はサインインの画面を出し、Databricks からアクセストークンを受け取ります。このトークンには「呼んでよい API の範囲」を示すスコープが付きます。付くスコープは、サインインに使った OAuth アプリの設定で決まります。

一方、MCP サーバーの側は、自分が求めるスコープを持つトークンだけを受け付けます。Databricks SQL MCP server が求めるスコープは、次の URL で確かめられます。

```bash
curl -s https://<ワークスペースのホスト名>/.well-known/oauth-protected-resource/api/2.0/mcp/sql
```

```json
{"resource":"https://<ワークスペースのホスト名>/api/2.0/mcp/sql","scopes_supported":["sql","offline_access"],"authorization_servers":["https://<ワークスペースのホスト名>/oidc"]}
```

`sql` が必要だと分かります。

ここが最初のハマりどころです。カスタムコネクタでクライアント ID を入れずに登録すると、Claude は Databricks のアカウントに用意されている公開 OAuth アプリ「Claude」を使います。このアプリに許可されているスコープは `ai-gateway` などで、`sql` は含まれていません。そのため、サインインまでは進むものの、その後で接続できない、という動きになります。公開アプリのほうは Unity Gateway の MCP(`/ai-gateway/mcp-services/...`)向けに用意されているので、当然といえば当然の動きです。

`/api/2.0/mcp/sql` につなぐには、スコープ `sql` を持つ OAuth アプリをアカウントに作り、そのクライアント ID をコネクタに入れます。

![fig1_scope.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/fe21792f-ef53-4ec1-8cad-112ecd74b9b9.png)

## 承認を求められるかどうか: ツールの宣言

MCP サーバーは、ツールの一覧(`tools/list`)を返すときに、ツールごとの性質を宣言します。読み取りだけを行うツールには `readOnlyHint: true` が付きます。Claude はこの宣言を見て、権限の画面でツールを「読み取り専用ツール」と「書き込み/削除ツール」に分けます。

Databricks SQL MCP server の3つのツールは、次のように宣言されています。

| ツール | 宣言 | Claude での分類 |
| --- | --- | --- |
| `execute_sql_read_only` | `readOnlyHint: true` | 読み取り専用ツール |
| `poll_sql_result` | `readOnlyHint: true` | 読み取り専用ツール |
| `execute_sql` | なし | 書き込み/削除ツール |

Claude の組織の設定によっては、書き込み/削除ツールに「常に許可」を選べないことがあります。読み取り専用と宣言されたツールなら、そうした組織でも「常に許可」を選べます。承認なしで使いたい場合は、読み取り専用の2つのツールで完結させるのが素直です。

![fig2_annotation.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/65c6596b-f41c-4e0f-84ae-22815ff602ea.png)

# 手順1: アカウントコンソールで OAuth アプリを作る

OAuth アプリを作れるのは、Databricks のアカウント管理者です。アカウントコンソールの「Settings」→「App connections」→「Add connection」を開きます。

Application Name には分かりやすい名前を、Redirect URLs には Claude のコールバック先を1行ずつ入れます。

```text
https://claude.ai/api/mcp/auth_callback
https://claude.com/api/mcp/auth_callback
```

![01_oauth_form_top.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/c58a6f8e-804c-4cce-8b8b-4ef64b17c1bb.png)

Access scopes には、`sql` と、`openid`・`email`・`profile`・`offline_access` が最初から入っています。`offline_access` はリフレッシュトークンの発行に使うスコープで、これがあると、60分でアクセストークンが切れたあとも、サインインし直さずに使い続けられます。

ここが2つ目のハマりどころです。`sql` の右にある選択肢は、既定で「Read + Restricted query」になっています。

![02_oauth_sql_scope_options.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/43af2c07-fbc8-4b0e-83e4-0b99c18bc918.png)

既定のまま作ると、アプリに付くスコープは `sql:read:restricted-query` になりました。今回試した範囲では、この設定ではサインインの後に接続できませんでした。Databricks SQL MCP server が求めているのは `sql` なので、「Read + Restricted query + Write」を選びます。これでアプリに付くスコープが `sql` になります。

あわせて「Generate a client secret」のチェックを外します。今回はクライアントシークレットなしの構成(公開クライアント)で確かめました。画面にもあるとおり、この設定は作成後に変えられません。

![03_oauth_form_bottom.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/81bd3abc-a7fd-4e8b-83be-9987472a9434.png)

「Add」を押すと、クライアント ID が表示されます。これを控えておきます。

![04_oauth_created.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/c412f406-4889-4bfc-890e-f608d1bb7a6c.png)

作ったアプリのスコープは、CLI でも確かめられます。

```bash
databricks account custom-app-integration get <クライアント ID> -o json
```

`"scopes"` に `sql` が入っていれば、この後の手順に進めます。

# 手順2: Claude にカスタムコネクタを追加する

Claude の左のサイドバーから、コネクタの一覧を開きます。画面の版によって「カスタマイズ」または「プラグイン」という名前になっています。右上の「追加」から「カスタムコネクタを追加」を選び、次のように入れます。

![Screenshot 2026-12-08 at 11.14.54.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/0dab15c2-afa7-4b57-8af0-67a2b84e5cde.png)

- サーバー URL: `https://<ワークスペースのホスト名>/api/2.0/mcp/sql`
- 名前: 分かりやすい名前(今回は `databricks-sql`)
- サインイン方法: OAuth(サーバー URL を入れると自動で検出されます)
- OAuth クライアント: 「独自の OAuth クライアント」を選び、手順1のクライアント ID を入れる。シークレットは空欄のまま

OAuth クライアントの選択肢は、ほかに「Claude の OAuth クライアント(CIMD)」と「自動登録(DCR)」があります。前者が、しくみの節で触れた公開アプリ「Claude」を使う設定です。ここで「独自の OAuth クライアント」を選ぶのがポイントです。

![05_claude_add_connector.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/910185f3-d5ab-4550-8719-9e0fcd28d791.png)

追加したら「連携」を押して、Databricks にサインインします。概要の画面に「接続済み」と出れば成功です。読み取り専用ツールに `execute_sql_read_only` と `poll_sql_result`、書き込み/削除ツールに `execute_sql` が分類されているのが分かります。

![06_claude_connected.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/1cdfcfae-a48f-414e-af52-06a0a0ab19a2.png)

# 手順3: 読み取り専用ツールを「常に許可」にする

権限のタブで、読み取り専用ツールを2つとも「常に許可」にします。書き込み/削除ツールの `execute_sql` は「承認が必要」のままにしておきます。

![07_claude_permissions.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/44c9a516-4981-4c64-9f9e-6ab041e1f3a6.png)

2つとも「常に許可」にするのがポイントです。`execute_sql_read_only` だけを常に許可にした状態だと、クエリの実行に時間がかかって結果を `poll_sql_result` で取りに行くときに、承認を求められます。

設定したら、チャットで試してみます。

```text
databricks-sql で samples.nyctaxi.trips の件数を数えて
```

確認の画面は出ずに、`execute_sql_read_only` で `SELECT COUNT(*)` が実行され、21,932 件という結果が返りました。

![08_claude_chat.png](https://qiita-image-store.s3.ap-northeast-1.amazonaws.com/0/1168882/1a1b7168-36f8-4395-b962-6968d1e968f5.png)

なお、OAuth アプリに付けた `sql` のスコープは、名前のとおり書き込みを含む範囲です。今回の構成では、書き込みができる `execute_sql` は「承認が必要」のままなので、Claude が書き込みを伴う SQL を実行するときは必ず確認が入ります。実際に何を読み書きできるかは、サインインした利用者の Unity Catalog の権限で決まります。

# つながらないときの調べ方

サインインの後に「接続できませんでした」と出る場合は、スコープの食い違いを疑います。ワークスペースの監査ログ(`system.access.audit`)で、サインインのときに何が起きたかを確かめられます。

```sql
SELECT event_time, action_name, response.status_code, response.error_message, request_params
FROM system.access.audit
WHERE event_date >= current_date() - INTERVAL 1 DAY
  -- 認可コードの発行と、利用者が同意したスコープの記録
  AND action_name IN ('mintOAuthAuthorizationCode', 'createOrUpdateOAuthAppUserConsentEvent')
ORDER BY event_time DESC
```

- `mintOAuthAuthorizationCode` が 403 で、`error_message` に `Scopes 'sql' are not assigned to the client ...` とあれば、使った OAuth アプリに `sql` が無いことが原因です
- `createOrUpdateOAuthAppUserConsentEvent` の `user_consented_scopes` で、実際に同意されたスコープが分かります。ここが `sql:read:restricted-query` になっていたら、手順1の選択肢が既定のままです

監査ログへの反映には少し時間がかかるので、数分から十数分待ってから確かめてください。

# まとめ

- Claude のカスタムコネクタが Databricks のマネージド MCP につながるかは、**OAuth のスコープ**で決まります。Databricks SQL MCP server はスコープ `sql` を求めるので、`sql` を持つ OAuth アプリを作り、そのクライアント ID をコネクタに入れます
- クライアント ID を入れずに登録すると公開アプリ「Claude」が使われ、そのスコープは Unity Gateway 向けの `ai-gateway` などです
- アカウントコンソールで OAuth アプリを作るときは、**`sql` の選択肢を「Read + Restricted query + Write」にする**必要がありました。既定の「Read + Restricted query」ではスコープが `sql:read:restricted-query` になり、今回は接続できませんでした
- 承認を求められるかは**ツールの宣言**で決まります。`execute_sql_read_only` と `poll_sql_result` は読み取り専用と宣言されているので、**2つとも「常に許可」に**すると、承認なしで使えます
- つながらないときは、監査ログの `mintOAuthAuthorizationCode` と `createOrUpdateOAuthAppUserConsentEvent` で、拒否されたスコープと同意されたスコープを確かめられます

一番の収穫は、「つながらない」と「毎回承認を求められる」が別の層の話だと整理できたことでした。前者は OAuth アプリとスコープ、後者は MCP サーバーのツールの宣言と Claude の設定です。どちらで止まっているのかを切り分けられれば、見る場所も直す人(アカウント管理者か、Claude の管理者か)も自然に決まります。同じことは、Unity Catalog 関数や Genie のマネージド MCP をつなぐときにも当てはまるので、`/.well-known/oauth-protected-resource` と `tools/list` の2つを最初に確かめる習慣をつけておくと迷いにくくなると思います。

# 参考リンク

- [Databricks SQL MCP サーバー](https://docs.databricks.com/aws/ja/agents/mcp-tools/databricks-sql)
- [パートナー OAuth アプリケーションを有効または無効にする](https://docs.databricks.com/aws/ja/integrations/enable-disable-oauth)
- [Get started with custom connectors using remote MCP](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)

### はじめてのDatabricks

[はじめてのDatabricks](https://qiita.com/taka_yayoi/items/8dc72d083edb879a5e5d)

### Databricks無料トライアル

[Databricks無料トライアル](https://databricks.com/jp/try-databricks)
