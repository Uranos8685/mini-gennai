"""AIアプリの一覧。

1つのAIアプリは、次の4つを決めれば作れます。

  name / description / howto   源内の登録画面に書く「名前」「概要」「使い方」
  request_format               源内の登録画面に貼る「リクエスト形式」（入力フォームの定義）
  mode                         "sync"（29秒以内に返す）か "async"（受付だけして、あとで結果を返す）
  build(inputs)                受け取った inputs から、生成AIに渡す (system, messages) を作る関数

新しいアプリを足すときは、このファイルに AppDef を1つ追加するだけです。
エンドポイントは main.py が自動で作ります（/apps/<id>/invoke、/apps/<id>/requests/）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .inputs import InputError, file_texts, history_messages, limit, text_of

Messages = list[dict[str, str]]


@dataclass
class AppDef:
    id: str
    name: str
    description: str
    howto: str
    mode: str  # "sync" または "async"
    request_format: dict[str, Any]
    build: Callable[[dict[str, Any]], tuple[str, Messages]]


# ---------------------------------------------------------------------------
# 1. 文書要約（同期）
# ---------------------------------------------------------------------------

SUMMARY_STYLES = {
    "bullets": "箇条書き（5項目以内）でまとめてください。",
    "paragraph": "300字程度の文章でまとめてください。",
    "table": "論点・内容・根拠の3列の表でまとめてください。",
}


def build_summarize(inputs: dict[str, Any]) -> tuple[str, Messages]:
    instruction = text_of(inputs, "instruction")
    body = "\n\n".join(([f"### 本文\n{text_of(inputs, 'text')}"] if text_of(inputs, "text") else []) + file_texts(inputs))
    if not (instruction or body):
        raise InputError("指示、本文、ファイルのどれかを入力してください。")
    style = SUMMARY_STYLES.get(str(inputs.get("style") or ""), "")
    prompt = "\n\n".join(p for p in [
        f"## 指示\n{instruction or '次の文書を要約してください。'}",
        f"## 形式\n{style}" if style else "",
        f"## 文書\n{limit(body)}" if body else "",
    ] if p)
    system = ("あなたは行政文書の要約を手伝うアシスタントです。与えられた文書と指示に従い、日本語のMarkdownで簡潔に答えてください。"
              "文書に書かれていないことは推測で補わず、分からないと書いてください。")
    return system, history_messages(inputs, "instruction") + [{"role": "user", "content": prompt}]


SUMMARIZE = AppDef(
    id="summarize",
    name="文書要約",
    description="貼り付けた文章やテキストファイルを要約します。",
    howto="「本文」に文章を貼るか、テキストファイルを選んで「実行」を押します。続けて質問するときは「会話を続ける」を押します。",
    mode="sync",
    request_format={
        "instruction": {"type": "textarea", "title": "指示", "desc": "何をしてほしいかを書いてください。空欄なら要約します。", "max_length": 2000},
        "text": {"type": "textarea", "title": "本文", "desc": "要約したい文章を貼り付けてください。ファイルでも構いません。", "max_length": 20000},
        "files": {"type": "file", "title": "テキストファイル", "desc": "UTF-8 か Shift_JIS のテキスト（.txt .md .csv）",
                  "accept": ".txt,.md,.csv,text/plain,text/markdown,text/csv", "multiple": True, "max_size": "2MB", "max_file_count": 5},
        "style": {"type": "radio", "title": "まとめ方", "default_value": "bullets", "items": [
            {"title": "箇条書き", "value": "bullets"}, {"title": "文章", "value": "paragraph"}, {"title": "表", "value": "table"}]},
        "conversation_history": {"type": "textarea", "title": "会話履歴", "desc": "このキーがあると「会話を続ける」ボタンが出ます（画面には表示されません）"},
    },
    build=build_summarize,
)


# ---------------------------------------------------------------------------
# 2. 翻訳（同期）：セレクトボックスとチェックボックスの例
# ---------------------------------------------------------------------------

def build_translate(inputs: dict[str, Any]) -> tuple[str, Messages]:
    text = text_of(inputs, "text")
    if not text:
        raise InputError("翻訳する文章を入力してください。")
    target = text_of(inputs, "target") or "英語"
    # チェックボックスは、選んだ値が "a,b,c" のようにカンマでつながって届く
    options = [o for o in str(inputs.get("options") or "").split(",") if o]
    rules = []
    if "formal" in options:
        rules.append("丁寧で公的な文体にしてください。")
    if "keep_terms" in options:
        rules.append("固有名詞、法令名、制度名は、訳語のあとに原文を（ ）で添えてください。")
    if "notes" in options:
        rules.append("訳の後に「訳注」として、訳しにくかった語とその判断を箇条書きで書いてください。")
    system = f"あなたは行政文書の翻訳者です。与えられた文章を{target}に翻訳してください。訳文以外の前置きは書かないでください。"
    prompt = "\n".join([f"次の原文を{target}に翻訳してください。", *rules, "", "## 原文", limit(text)])
    return system, [{"role": "user", "content": prompt}]


TRANSLATE = AppDef(
    id="translate",
    name="翻訳",
    description="文章を、選んだ言語に翻訳します。",
    howto="翻訳したい文章を貼り、言語を選んで「実行」を押します。",
    mode="sync",
    request_format={
        "text": {"type": "textarea", "title": "原文", "required": True, "max_length": 4000},
        "target": {"type": "select", "title": "翻訳先の言語", "required": True, "default_value": "英語", "items": [
            {"title": "英語", "value": "英語"}, {"title": "日本語", "value": "日本語"}, {"title": "中国語（簡体字）", "value": "中国語（簡体字）"},
            {"title": "韓国語", "value": "韓国語"}, {"title": "ベトナム語", "value": "ベトナム語"}, {"title": "ポルトガル語", "value": "ポルトガル語"}]},
        "options": {"type": "checkbox", "title": "オプション", "items": [
            {"title": "公的な文体にする", "value": "formal"}, {"title": "固有名詞を残す", "value": "keep_terms"},
            {"title": "訳注を付ける", "value": "notes"}]},
    },
    build=build_translate,
)


# ---------------------------------------------------------------------------
# 3. 文章の書き直し（同期）：数値、ラジオボタン、hidden のシステムプロンプトの例
# ---------------------------------------------------------------------------

def build_rewrite(inputs: dict[str, Any]) -> tuple[str, Messages]:
    text = text_of(inputs, "text")
    if not text:
        raise InputError("書き直す文章を入力してください。")
    # 源内は hidden の system_prompt の {{tone}} {{chars}} を、ほかの入力値で置き換えてから送ってくる
    system = text_of(inputs, "system_prompt") or "次の文章を、読みやすく書き直してください。"
    chars = inputs.get("chars")  # 数値の入力は、数値（int）で届く
    if isinstance(chars, (int, float)) and chars > 0:
        system += f"（上限の目安：{int(chars * 1.2)}字）"
    return system, [{"role": "user", "content": limit(text)}]


REWRITE = AppDef(
    id="rewrite",
    name="文章の書き直し",
    description="文章を、公用文、やさしい日本語、丁寧なメールのどれかに書き直します。",
    howto="文章を貼り、書き方と字数の目安を選んで「実行」を押します。",
    mode="sync",
    request_format={
        "text": {"type": "textarea", "title": "元の文章", "required": True, "max_length": 3000},
        "tone": {"type": "radio", "title": "書き方", "required": True, "default_value": "公用文", "items": [
            {"title": "公用文", "value": "公用文"}, {"title": "やさしい日本語", "value": "やさしい日本語"},
            {"title": "丁寧なメール", "value": "丁寧なメール"}]},
        "chars": {"type": "number", "title": "字数の目安", "min": 50, "max": 2000, "default_value": 300},
        "system_prompt": {"type": "hidden", "default_value":
            "あなたは文章を書き直す専門家です。ユーザーの文章を「{{tone}}」の書き方で、{{chars}}字程度に書き直してください。"
            "意味は変えず、書き直した文章だけを出力してください。"},
    },
    build=build_rewrite,
)


# ---------------------------------------------------------------------------
# 4. 議事録の作成（非同期）：長い処理を非同期にする例
# ---------------------------------------------------------------------------

def build_minutes(inputs: dict[str, Any]) -> tuple[str, Messages]:
    body = "\n\n".join(([text_of(inputs, "transcript")] if text_of(inputs, "transcript") else []) + file_texts(inputs))
    if not body:
        raise InputError("会議の文字起こしを貼るか、ファイルを選んでください。")
    title = text_of(inputs, "title") or "（会議名なし）"
    detail = {"short": "決定事項とToDoだけを短くまとめてください。",
              "normal": "議題ごとに、議論の要点、決定事項、ToDo（担当・期限）をまとめてください。"}.get(text_of(inputs, "detail"), "")
    system = ("あなたは議事録の作成者です。会議の文字起こしから、日本語のMarkdownで議事録を作ってください。"
              "見出しは「会議名」「議題」「決定事項」「ToDo」「その他」とし、発言にないことは書かないでください。")
    prompt = f"## 会議名\n{title}\n\n## 作り方\n{detail}\n\n## 文字起こし\n{limit(body)}"
    return system, [{"role": "user", "content": prompt}]


MINUTES = AppDef(
    id="minutes",
    name="議事録の作成",
    description="会議の文字起こしから議事録を作ります。長い文章でも扱えるよう、非同期で動きます。",
    howto="文字起こしを貼るかファイルを選んで「実行」を押します。受け付けたあと、しばらくすると結果が出ます。",
    mode="async",
    request_format={
        "title": {"type": "text", "title": "会議名", "max_length": 100},
        "transcript": {"type": "textarea", "title": "文字起こし", "desc": "ファイルでも構いません。"},
        "files": {"type": "file", "title": "文字起こしのファイル", "accept": ".txt,.md,.vtt,.srt,text/plain",
                  "max_size": "5MB"},
        "detail": {"type": "select", "title": "まとめ方", "required": True, "default_value": "normal", "items": [
            {"title": "ふつう", "value": "normal"}, {"title": "短く", "value": "short"}]},
    },
    build=build_minutes,
)


APPS: dict[str, AppDef] = {a.id: a for a in (SUMMARIZE, TRANSLATE, REWRITE, MINUTES)}
