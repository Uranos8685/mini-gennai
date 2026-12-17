# ミニ源内：setup-mac.sh と start-mini-gennai.sh が使う共通の関数（直接は実行しません）
# Mac の bash 3.2 と、BSD 版のコマンドでも動くように書いています（sed -i は使わない）。

cyan()   { printf '\033[36m%s\033[0m\n' "$*"; }
green()  { printf '\033[32m%s\033[0m\n' "$*"; }
yellow() { printf '\033[33m%s\033[0m\n' "$*"; }
red()    { printf '\033[31m%s\033[0m\n' "$*" >&2; }
step()   { echo ''; cyan "=== $*"; }

# .env から値を読む。空白、Windows の改行（CR）、前後の引用符を取り除く
get_env() {
    [ -f .env ] || return 0
    grep -E "^[[:space:]]*$1[[:space:]]*=" .env | head -n 1 | cut -d= -f2- | tr -d '\r' |
        sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\\(.*\\)'\$/\\1/"
}

# .env の値を書き換える。行があればその場所で置き換え、なければ最後に足す。コメントはそのまま残す
set_env() {
    tmp="$(mktemp .env.tmp.XXXXXX)" || return 1
    awk -v k="$1" -v v="$2" '
        BEGIN { done = 0; re = "^[ \t]*" k "[ \t]*=" }
        { sub(/\r$/, "") }
        $0 ~ re { if (!done) { print k "=" v; done = 1 }; next }
        { print }
        END { if (!done) print k "=" v }
    ' .env > "$tmp" && cat "$tmp" > .env
    rm -f "$tmp"
}

# .env がなければ .env.example から作り、空の APIキーと秘密鍵を作って書く（人に教える必要のない値）
prepare_env() {
    if [ ! -f .env ]; then
        if [ ! -f .env.example ]; then
            red '.env.example がありません。ミニ源内のフォルダーで実行しているか確かめてください。'
            return 1
        fi
        cp .env.example .env
        chmod 600 .env
        green '.env.example をコピーして .env を作りました。'
    fi
    if ! command -v openssl >/dev/null 2>&1; then
        red 'openssl が見つかりません。'
        return 1
    fi
    if [ -z "$(get_env SAMPLE_APP_API_KEY)" ]; then
        set_env SAMPLE_APP_API_KEY "$(openssl rand -hex 20)"
        echo '.env に SAMPLE_APP_API_KEY を作りました。'
    fi
    if [ -z "$(get_env SEARXNG_SECRET)" ]; then
        set_env SEARXNG_SECRET "$(openssl rand -hex 32)"
        echo '.env に SEARXNG_SECRET を作りました。'
    fi
}
