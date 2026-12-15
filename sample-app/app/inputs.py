"""源内から届く inputs を読むための道具。"""

from __future__ import annotations

import base64
import binascii
import json
import os
from typing import Any

MAX_TEXT_CHARS = int(os.getenv("MAX_TEXT_CHARS", "60000"))


class InputError(Exception):
    """入力の誤り。400 で利用者に返す。"""


def text_of(inputs: dict[str, Any], key: str) -> str:
    """文字の入力を取り出す。源内は数字だけの文字列を数値にして送るので、文字に戻す。"""
    v = inputs.get(key)
    return "" if v is None or isinstance(v, bool) else str(v).strip()


def limit(text: str) -> str:
    if len(text) > MAX_TEXT_CHARS:
        return text[:MAX_TEXT_CHARS] + "\n\n（長すぎるため、ここで切りました）"
    return text


def decode_text(b64: str) -> str:
    try:
        raw = base64.b64decode(b64)
    except (binascii.Error, ValueError):
        raise InputError("ファイルの中身（Base64）を読めませんでした。")
    for enc in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise InputError("テキストファイル（UTF-8 か Shift_JIS）を指定してください。")


def collect_files(inputs: dict[str, Any]) -> list[tuple[str, str]]:
    """ファイルを (ファイル名, Base64) の一覧にする。

    源内Webの実装は [{"key", "files": [{"filename", "content"}]}] で送ります。
    仕様書の非同期の例は [{"key", "filename", "contents"}] なので、両方受け付けます。
    """
    result: list[tuple[str, str]] = []
    for entry in inputs.get("files") or []:
        if not isinstance(entry, dict):
            continue
        inner = entry.get("files")
        for f in inner if isinstance(inner, list) else [entry]:
            data = f.get("content") or f.get("contents")
            if data:
                result.append((f.get("filename", "file"), data))
    return result


def file_texts(inputs: dict[str, Any]) -> list[str]:
    return [f"### {name}\n{decode_text(b64)}" for name, b64 in collect_files(inputs)]


def history_messages(inputs: dict[str, Any], question_key: str) -> list[dict[str, str]]:
    """「会話を続ける」で送られてくる過去のやり取りを、会話の形にする。

    源内Webが実際に送るのは conversation_histories（配列）。
    仕様書にある conversation_history（文字列）も受け付ける。
    """
    msgs: list[dict[str, str]] = []
    hist = inputs.get("conversation_histories")
    if isinstance(hist, list):
        for h in hist:
            if not isinstance(h, dict):
                continue
            try:
                past = json.loads(h.get("input", "{}"))
            except (TypeError, json.JSONDecodeError):
                past = {}
            question = past.get(question_key) if isinstance(past, dict) else None
            msgs.append({"role": "user", "content": str(question or h.get("input", ""))})
            msgs.append({"role": "assistant", "content": str(h.get("output", ""))})
    elif isinstance(inputs.get("conversation_history"), str) and inputs["conversation_history"].strip():
        msgs.append({"role": "user", "content": "これまでの会話:\n" + inputs["conversation_history"]})
        msgs.append({"role": "assistant", "content": "了解しました。"})
    return msgs
