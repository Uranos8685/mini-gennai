#!/bin/bash
# ミニ源内：Mac の下準備（1回だけ実行）
# ターミナルで、このフォルダーに移動してから実行します:
#   bash ./setup-mac.sh
# 別の PC の Ollama を使うときは、その URL を付けます:
#   bash ./setup-mac.sh http://192.168.1.20:11434
# 次の3つをして、最後に次にやることを表示します。
#   1. .env を作る（.env.example をコピーし、APIキーと秘密鍵を自動で作る）
#   2. Ollama に届くか確かめる
#   3. Docker Desktop を入れる（Homebrew があれば）

cd "$(dirname "$0")" || exit 1
. ./scripts/env-lib.sh

if [ "$(uname)" != "Darwin" ]; then
    red 'これは Mac 用です。Linux では Docker Engine と Compose を入れてから bash ./start-mini-gennai.sh を実行してください。'
    exit 1
fi
OLLAMA_URL_ARG="$1"

# 1. .env
step '1/3 設定ファイル（.env）'
prepare_env || exit 1
if [ -n "$OLLAMA_URL_ARG" ]; then
    set_env OLLAMA_BASE_URL "$OLLAMA_URL_ARG"
    green ".env の OLLAMA_BASE_URL を $OLLAMA_URL_ARG にしました。"
fi

# 2. Ollama に届くか（コンテナから見た host.docker.internal は、この Mac から見た localhost）
OLLAMA_URL="$(get_env OLLAMA_BASE_URL)"
[ -n "$OLLAMA_URL" ] || OLLAMA_URL='http://host.docker.internal:11434'
CHECK_URL="$(printf '%s' "$OLLAMA_URL" | sed 's#//host\.docker\.internal#//localhost#')"
CHECK_URL="${CHECK_URL%/}"
step "2/3 Ollama（$CHECK_URL）に届くか"
TAGS="$(curl -fsS --max-time 5 "$CHECK_URL/api/tags" 2>/dev/null)"
if [ -n "$TAGS" ]; then
    NAMES="$(printf '%s' "$TAGS" | grep -o '"name":"[^"]*"' | cut -d'"' -f4)"
    green "OK：モデル $(printf '%s\n' "$NAMES" | grep -c .) 個"
    # .env の OLLAMA_MODEL が入っているか（タグのない名前は :latest として探す）
    MODEL="$(get_env OLLAMA_MODEL)"
    [ -n "$MODEL" ] || MODEL='gemma4:e2b'
    case "$MODEL" in *:*) FULL="$MODEL" ;; *) FULL="$MODEL:latest" ;; esac
    if printf '%s\n' "$NAMES" | grep -qxF "$FULL"; then
        green ".env のモデル $MODEL があります。"
    else
        yellow ".env のモデル $MODEL が、この Ollama にありません。入っているモデル:"
        printf '%s\n' "$NAMES" | sed 's/^/    /'
        yellow "  .env の OLLAMA_MODEL= を上のどれかに直すか、Ollama の PC で ollama pull $MODEL を実行してください。"
    fi
else
    yellow 'Ollama に届きません。Ollama の起動と、相手の PC のファイアウォールを確かめてください（Gemini だけでも動きます）。'
fi

# 3. Docker Desktop
step '3/3 Docker Desktop'
NEED_FIRST_LAUNCH=0
if command -v docker >/dev/null 2>&1 || [ -d /Applications/Docker.app ]; then
    green 'すでに入っています。'
elif command -v brew >/dev/null 2>&1; then
    echo 'Homebrew で Docker Desktop を入れます（パスワードを聞かれたら、この Mac のパスワードを入力します）。'
    if ! brew install --cask docker-desktop; then
        red 'Homebrew で入りませんでした。https://www.docker.com/products/docker-desktop/ から入れてください。'
        exit 1
    fi
    NEED_FIRST_LAUNCH=1
else
    red 'Docker Desktop が見つかりません。https://www.docker.com/products/docker-desktop/ から'
    red '「Download for Mac」で、お使いの Mac（Apple シリコンか Intel）に合うものを入れてから、もう一度実行してください。'
    exit 1
fi

echo ''
cyan '---------------------------------------------'
cyan '次にやること:'
if [ "$NEED_FIRST_LAUNCH" = 1 ]; then
    echo '  1. Docker Desktop を起動します（open -a Docker）。利用条件を読んで同意します。'
else
    echo '  1. Docker Desktop を起動します（open -a Docker）。'
fi
echo '  2. Docker Desktop の Settings → General で「Start Docker Desktop when you sign in to your computer」をオンにします。'
echo '  3. 同じ Mac で Ollama も動かすなら、Settings → Resources → Memory を 4GB くらいにして、'
echo '     残りのメモリを Ollama のモデルに回します。'
echo '  4. このフォルダーで次を実行します（中身を直したあとに作り直すときも、これです）:'
echo '       bash ./start-mini-gennai.sh'
echo ''
echo 'Mac のファイアウォールをオンにしているときは、最初の起動で「受け入れますか」と聞かれたら許可します。'
