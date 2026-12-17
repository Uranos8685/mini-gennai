#!/bin/bash
# ミニ源内：起動（Mac と Linux）
# このフォルダーで、ターミナルから実行します:
#   bash ./start-mini-gennai.sh
# 中身を直したあとに作り直すときも、これを実行します。
# .env がなければ .env.example から作り、APIキーとウェブ検索の秘密鍵も自動で作ります。

cd "$(dirname "$0")" || exit 1
. ./scripts/env-lib.sh

# Docker Desktop を入れた直後は、docker コマンドにパスが通っていないことがある
for d in /usr/local/bin /opt/homebrew/bin "$HOME/.docker/bin" /Applications/Docker.app/Contents/Resources/bin; do
    case ":$PATH:" in *":$d:"*) ;; *) [ -d "$d" ] && PATH="$PATH:$d" ;; esac
done
export PATH

IS_MAC=0
[ "$(uname)" = "Darwin" ] && IS_MAC=1

if ! command -v docker >/dev/null 2>&1; then
    if [ "$IS_MAC" = 1 ]; then
        red 'docker が見つかりません。先に bash ./setup-mac.sh を実行してください。'
    else
        red 'docker が見つかりません。Docker Engine と Compose を入れてください。'
    fi
    exit 1
fi
if ! command -v curl >/dev/null 2>&1; then
    red 'curl が見つかりません。'
    exit 1
fi

prepare_env || exit 1
PORTAL_PORT="$(get_env PORTAL_PORT)";     [ -n "$PORTAL_PORT" ] || PORTAL_PORT=8300
SAMPLE_PORT="$(get_env SAMPLE_APP_PORT)"; [ -n "$SAMPLE_PORT" ] || SAMPLE_PORT=8301

echo 'Docker の起動を待っています（最大3分）…'
READY=0
i=0
while [ $i -lt 36 ]; do
    if docker info >/dev/null 2>&1; then READY=1; break; fi
    if [ $i -eq 0 ] && [ "$IS_MAC" = 1 ]; then open -a Docker 2>/dev/null; fi
    sleep 5
    i=$((i + 1))
done
if [ "$READY" != 1 ]; then
    red 'Docker が起動しません。'
    if [ "$IS_MAC" = 1 ]; then
        yellow 'Docker Desktop を開いて、利用条件の確認やエラーが出ていないか見てください。'
    else
        docker info 2>&1 | tail -n 3
        yellow 'permission denied と出るときは、sudo usermod -aG docker $USER を実行し、ログインし直してください。'
    fi
    exit 1
fi

echo 'ミニ源内を作って起動します（初回は数分かかります）…'
if ! docker compose up -d --build; then
    red 'docker compose が失敗しました。上のエラーを確かめてください。'
    exit 1
fi

echo '起動を確かめています…'
OK=0
i=0
while [ $i -lt 20 ]; do
    INFO="$(curl -fsS --max-time 3 "http://localhost:$PORTAL_PORT/api/llm" 2>/dev/null)"
    HEALTH="$(curl -fsS --max-time 3 "http://localhost:$SAMPLE_PORT/health" 2>/dev/null)"
    if [ -n "$INFO" ] && [ -n "$HEALTH" ]; then OK=1; break; fi
    sleep 2
    i=$((i + 1))
done
if [ "$OK" != 1 ]; then
    red '応答がありません。docker compose logs で中身を確かめてください。'
    exit 1
fi

# JSON から "キー":"値" の値だけ取り出す（jq や python を使わない）
json_value() { printf '%s' "$1" | grep -o "\"$2\":\"[^\"]*\"" | head -n 1 | cut -d'"' -f4; }

echo ''
green "OK：ポータル（生成AI: $(json_value "$INFO" provider)）、サンプルAIアプリ（$(json_value "$HEALTH" provider) / $(json_value "$HEALTH" model)）"
echo "この PC では http://localhost:$PORTAL_PORT を開いてください。"
if [ "$IS_MAC" = 1 ]; then
    IPS="$(for n in en0 en1 en2 en3; do ipconfig getifaddr "$n" 2>/dev/null; done)"
else
    IPS="$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$' | grep -v -E '^(127\.|169\.254\.|172\.17\.)')"
fi
for ip in $IPS; do echo "LAN の他の PC からは http://$ip:$PORTAL_PORT （候補）"; done
echo 'サンプルAIアプリは、最初の起動のときにポータルへ自動で登録されます。'
