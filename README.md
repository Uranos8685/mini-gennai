# ミニ源内

デジタル庁の生成AI基盤「源内」の、**AIアプリを登録してフォームから呼び出す部分**を、家のPCで動くように小さく作り直したものです。源内向けのAIアプリを、ほぼ0円で作って試せます。

- 生成AIは **Ollama**（ローカルLLM。別のPCのGPUも使えます）と **Gemini API** を切り替えられます
- **AIアプリを5つ組み込んであります**（ウェブ検索して答えるものも含みます）。最初に起動したとき、ポータルに自動で登録されます
- AIアプリのやりとり（送ったJSONと受け取ったJSON）を画面で確かめられます

> ミニ源内は個人の試作で、デジタル庁とは関係ありません。源内の公開ドキュメントとソースコード（[genai-web](https://github.com/digital-go-jp/genai-web)、[genai-ai-api](https://github.com/digital-go-jp/genai-ai-api)）を読んで、AIアプリの呼び出し方を真似したものです。**ログイン機能がないので、家のLANの中だけで使ってください。**

## 構成

```
ブラウザ ──> ポータル（:8300）  画面、AIアプリの登録と実行、チャット、実行履歴（SQLite）
                │
                └──> サンプルAIアプリ集（:8301）  源内のAIアプリAPI仕様どおりのREST API
                         │
                         ├──> 生成AI：Ollama（:11434）か Gemini API
                         └──> SearXNG（検索エンジン。外には公開しない）──> インターネット
```

| フォルダー | 中身 |
|---|---|
| `portal/` | ポータル（FastAPI ＋ 素のJavaScript） |
| `sample-app/` | サンプルAIアプリ集（FastAPI）。アプリの中身は `sample-app/app/apps.py` |
| `sample-app/request-formats/` | 各アプリの「リクエスト形式」。本物の源内に登録するときに貼るJSON |
| `searxng/` | ウェブ検索アプリが使う SearXNG の設定 |
| `scripts/` | Mac、Linux の起動スクリプトが使う共通の関数 |

## 組み込みのAIアプリ

| アプリ | 実行 | 試せる入力の種類 |
|---|---|---|
| 文書要約 | 同期 | テキストエリア、ファイル（複数）、ラジオボタン、会話を続ける |
| 翻訳 | 同期 | セレクトボックス、チェックボックス（カンマ区切りで届く） |
| 文章の書き直し | 同期 | 数値、ラジオボタン、hidden のシステムプロンプト（`{{tone}}` の置き換え） |
| 議事録の作成 | 非同期 | 長い文章、ファイル。受付のあと、状態を確かめて結果を受け取る |
| ウェブ検索して答える | 非同期 | 検索して上位のページを読み、その内容だけを根拠に答える。出典の一覧はプログラムが付ける。処理の途中経過（progress）も返す |

ウェブ検索して答えるアプリは、質問をそのまま外部の検索エンジン（SearXNG がまとめて問い合わせる Google、Bing、DuckDuckGo など）に送ります。個人情報や秘密は書かないでください。ページを読みに行くのはインターネット上のアドレスだけで、LAN内の機器（ルーター、NASなど）には行きません。

## 必要なもの

- Docker（Windows と Mac は Docker Desktop。Linux は Docker Engine と Compose）
- 生成AIのどちらか
  - **Ollama**：同じPCか、LANの別のPC（GPU付きなら速い）。小さいモデル `gemma4:e2b` から試すのがおすすめです
  - **Gemini API**：[Google AI Studio](https://aistudio.google.com/apikey) で取得したキー

## 1. 設定ファイルを作る

`.env.example` を `.env` という名前でコピーして、次を書きます。Mac と Linux では、起動スクリプトが `.env` を作り、`SAMPLE_APP_API_KEY` も自動で作ります。

- `SAMPLE_APP_API_KEY`：長いランダムな文字列（必須）
- `OLLAMA_BASE_URL`：Ollama の場所。同じPCならそのまま。別のPCなら `http://（そのPCのIPアドレス）:11434`
- `GEMINI_API_KEY`：Gemini を使うときだけ。キーはご自身で書いてください
- `OLLAMA_THINK`：考えてから答えるモデル（gemma4:26b など）で、考える処理を止めるなら `false`。速くなりますが、書き直しなどで読み違いが増えることがあります。考えさせると29秒を超えやすいので、そのときはAIアプリを非同期（`/apps/{id}/requests/`）で登録してください

## 2. 起動する

### Windows

1. 管理者の PowerShell で、このフォルダーに移動して次を実行します。Hyper-V の仮想マシンの自動開始の確認、Ollama の疎通確認、ファイアウォール（同じLANからだけ許可）、WSL2 のメモリ上限、Docker Desktop のインストールを順にします。

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup-windows.ps1
   ```

   別のPCの Ollama を使うときは `-OllamaUrl http://192.168.1.20:11434` のように付けます。
2. Docker Desktop を入れたときは、PCを再起動します。Docker Desktop を起動して利用条件を確認し、Settings → General で「Start Docker Desktop when you sign in to your computer」をオンにします。
3. 普通の PowerShell で次を実行します。中身を書き換えたあとに作り直すときも、これを実行します。

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start-mini-gennai.ps1
   ```

### Mac

1. ターミナルで、このフォルダーに移動して次を実行します。`.env` を作り（`SAMPLE_APP_API_KEY` とウェブ検索の秘密鍵は自動で作ります）、Ollama の疎通を確かめ、Docker Desktop がなければ Homebrew で入れます。Homebrew がないときは、[Docker Desktop](https://www.docker.com/products/docker-desktop/) を自分で入れてから、もう一度実行します。

   ```sh
   bash ./setup-mac.sh
   ```

   別のPCの Ollama を使うときは `bash ./setup-mac.sh http://192.168.1.20:11434` のように付けると、`.env` の `OLLAMA_BASE_URL` に書きます。Gemini を使うときは、`.env` の `GEMINI_API_KEY` をご自身で書きます。
2. Docker Desktop を起動して利用条件を確認し、Settings → General で「Start Docker Desktop when you sign in to your computer」をオンにします。同じ Mac で Ollama も動かすなら、Settings → Resources → Memory を4GBくらいにして、残りを Ollama のモデルに回します。
3. 次を実行します。中身を書き換えたあとに作り直すときも、これを実行します。

   ```sh
   bash ./start-mini-gennai.sh
   ```

Mac のファイアウォールをオンにしているときは、最初の起動で受け入れるかを聞かれるので、許可します。

### Linux

Docker Engine と Compose を入れてから、次を実行します。`.env` がなければ `.env.example` から作り、APIキーと秘密鍵も自動で作ります。

```sh
bash ./start-mini-gennai.sh
```

ブラウザで `http://localhost:8300` を開きます。LANの他のPCからは `http://（このPCのIPアドレス）:8300` です。

## 3. 別のPCの Ollama を使う（GPU付きのPCがあるとき）

Ollama には認証がないので、**ミニ源内を動かすPCからだけ**受け付けるようにします。以下は Ollama を動かす Windows のPCでの例です。

1. 管理者の PowerShell で、Ollama がLANからの接続を受け付けるようにします。設定したあと、Ollama を終了して起動し直します。

   ```powershell
   [Environment]::SetEnvironmentVariable('OLLAMA_HOST', '0.0.0.0', 'Machine')
   ```

2. ファイアウォールで、ミニ源内のPC（例 `192.168.1.10`）からだけ許可します。

   ```powershell
   New-NetFirewallRule -DisplayName 'Ollama from mini-gennai' -Direction Inbound -Protocol TCP -LocalPort 11434 -RemoteAddress 192.168.1.10 -Action Allow -Profile Private
   ```

3. ミニ源内のPCから届くか確かめます。モデルの一覧が出れば成功です。

   ```powershell
   curl.exe http://192.168.1.20:11434/api/tags
   ```

Ollama のPCの電源が切れていると使えません。そのときは `.env` で Gemini に切り替えます。

同じPCで Ollama を動かすときは、`OLLAMA_BASE_URL` は既定のままで届くはずです（`host.docker.internal` はコンテナから見たこのPCです。作者は別のPCの Ollama でだけ確かめています）。Linux では Ollama がDockerのネットワークから届くよう、`OLLAMA_HOST=0.0.0.0` にする必要があるかもしれません。

## 4. 使ってみる

1. トップに、組み込みの5つのAIアプリが並びます。開いて入力し、「実行」を押します。
2. 結果の下の「送ったJSON」「受け取ったJSON」で、源内とAIアプリの間のやりとりを確かめられます。
3. 「チャット」では、Ollama と Gemini、モデルをその場で切り替えられます。

自動登録は、アプリごとに1回だけです。消したり書き換えたりしたアプリを、もう一度足すことはありません。止めるときは `.env` で `SEED_APPS_BASE_URL=off` にします。

## 5. 自分のAIアプリを作る

### いちばん簡単な方法：apps.py に1つ足す

`sample-app/app/apps.py` に `AppDef` を1つ足して、`start-mini-gennai.ps1`（Mac、Linux は `start-mini-gennai.sh`）を実行し直すと、ポータルに自動で登録されます。決めることは4つです。

```python
def build_keigo(inputs):
    text = text_of(inputs, "text")
    if not text:
        raise InputError("文章を入力してください。")
    return "次の文章を、丁寧な敬語に直してください。直した文章だけを出力してください。", [{"role": "user", "content": text}]

KEIGO = AppDef(
    id="keigo",                         # URL になる（/apps/keigo/invoke）
    name="敬語に直す",
    description="文章を丁寧な敬語に直します。",
    howto="文章を貼って「実行」を押します。",
    mode="sync",                        # 29秒以内に終わるなら sync、長いなら async
    request_format={                    # 源内の「リクエスト形式」と同じJSON
        "text": {"type": "textarea", "title": "文章", "required": True, "max_length": 3000},
    },
    build=build_keigo,                  # 入力から、生成AIへの (システムプロンプト, 会話) を作る
)

APPS = {a.id: a for a in (SUMMARIZE, TRANSLATE, REWRITE, MINUTES, WEBSEARCH, KEIGO)}
```

検索のように、生成AIを呼ぶ前に別の処理が要るアプリは、`AppDef` に `run=`（`async def run(inputs, progress) -> str`）を渡します。`run` があれば、`build` は入力の確認にだけ使われます。例は `WEBSEARCH` と `sample-app/app/websearch.py` です。

### 別の言語やサーバーで作る

AIアプリは、決まった形のJSONを受け取って返すだけのREST APIです。守ることは次だけです。

| 項目 | 決まり |
|---|---|
| リクエスト | `POST`。本文は `{"inputs": {...}}`。キーは「リクエスト形式」のJSONのキー |
| 認証 | `x-api-key` ヘッダー（ほかに `x-user-id` も届きます） |
| 同期の応答 | `{"outputs": "Markdownの文章"}`。**29秒以内** |
| 非同期の応答 | 受付で `202` と `{"request_id", "status": "PENDING", "status_url": "/…/status/<id>"}`。状態の確認では `status` が `PENDING`、`IN_PROGRESS`、`COMPLETED`、`ERROR` のどれか。終わったら `outputs`（と `artifacts`） |

ポータルの「AIアプリを登録」で、エンドポイント、APIキー、リクエスト形式を入れて登録します。ホスト名は `.env` の `EXAPP_ALLOWED_HOSTS` に入れておきます。

開発用に、サンプルAIアプリ集は hidden 項目 `_simulate` を読みます。数値なら、その秒数だけ待ちます（29秒の打ち切りを試せます）。`"error"` なら、エラーを返します。
`_artifact` を `true` にすると、非同期の結果を成果物のファイル（`result.md`）としても返します。

### 源内に合わせてあるところ

源内Webのコードを読んで、次の動きを合わせています。

- 入力値の変換。数字だけの文字列は数値になり（テキスト欄でも）、`"true"` と `"false"` は真偽値になります。チェックボックスはカンマでつなぎます
- ファイルは `files: [{"key", "files": [{"filename", "content"}]}]` の形のBase64で送ります。大きさは、Base64にした後で確かめます
- 「会話を続ける」は、リクエスト形式に `conversation_history` があると出ます。実際に送るのは `conversation_histories` です（過去の入力と出力の配列）
- システムプロンプト（キー名の既定は `system_prompt`）の中の `{{キー}}` を、ほかの入力値で置き換えます
- `status_url` は「/」で始まる同じオリジンの相対パスだけ受け付けます。リダイレクトはたどりません

### 本物の源内との違い（登録前に確かめること）

- 本物の源内は、**HTTPSで公開されたエンドポイントだけ**を呼びます。`localhost`、プライベートIPアドレス、Docker内の名前は使えません。ミニ源内は、このときに警告を出します
- 本物の源内は、成果物（`artifacts`）を**すべて画像として表示します**。画像以外のファイルを返すと、壊れた画像になります。仕様書の例は `contents` ですが、画面は `content` を読みます
- 本物の源内の同期の打ち切りは29秒で、変えられません。ミニ源内の `EXAPP_TIMEOUT_SECONDS` は試すためのものです
- 本物の源内は、非同期の状態を30秒ごとから始めて間隔を延ばしながら、最長96時間確かめます。ミニ源内は既定で5秒ごとです
- チーム管理、ログイン、利用料金の表示、監視はありません

## 注意

- **ログインがありません。** LANの中だけで使い、ルーターのポート転送に 8300番と8301番を加えないでください
- APIキーは `data/portal.db` に平文で保存されます。`data/` と `.env` は人に渡さないでください
- Gemini API の無料枠では、入力が学習に使われることがあります。個人情報や秘密は入れないでください
- 画面のMarkdown表示に、jsDelivr（CDN）の marked と DOMPurify を使っています。インターネットに出られないときは、結果を文字のまま表示します

## Dockerを使わずに試す

Python 3.12以降で、次のようにします（Windows の PowerShell の例。キーは例です）。

```powershell
python -m venv .venv
.venv\Scripts\pip install -r portal\requirements.txt
$py = (Resolve-Path .venv\Scripts\python.exe).Path
$env:OLLAMA_BASE_URL = 'http://localhost:11434'
$env:APP_API_KEY = 'change-me'; Start-Process $py -ArgumentList '-m uvicorn app.main:app --port 8301' -WorkingDirectory (Resolve-Path sample-app)
$env:SAMPLE_APP_API_KEY = 'change-me'; $env:SEED_APPS_BASE_URL = 'http://127.0.0.1:8301'; $env:EXAPP_ALLOWED_HOSTS = '127.0.0.1,localhost'
Start-Process $py -ArgumentList '-m uvicorn app.main:app --port 8300' -WorkingDirectory (Resolve-Path portal)
```

## ライセンス

MIT License（`LICENSE`）。元にした genai-web（MIT）の表示は `NOTICE` にあります。
