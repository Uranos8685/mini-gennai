"""生成AIの呼び出し（Gemini API と Ollama を切り替え）。

sample-app/app/llm.py と同じ内容です。片方を直したら、もう片方にもコピーしてください。

環境変数:
  LLM_PROVIDER     gemini | ollama（既定 ollama）
  GEMINI_API_KEY   Gemini を使うときに必要
  GEMINI_MODEL     既定 gemini-2.5-flash
  OLLAMA_BASE_URL  既定 http://host.docker.internal:11434（Docker を動かしている PC の Ollama）
  OLLAMA_MODEL     既定 gemma4:e2b
  OLLAMA_KEEP_ALIVE  モデルをメモリに残す時間。既定 30m（初回の読み込み待ちを減らす）
  OLLAMA_THINK     考える処理（thinking）の指定。false で止める（速くなる）。true / low / medium / high も可。
                   空ならモデルの既定のまま
  LLM_TIMEOUT      秒。既定 300
"""

from __future__ import annotations

import os
from typing import Any

import httpx

GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta"


class LLMError(Exception):
    pass


def settings() -> dict[str, Any]:
    return {
        "provider": os.getenv("LLM_PROVIDER", "ollama").strip().lower(),
        "gemini_model": os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
        "ollama_base_url": os.getenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434").rstrip("/"),
        "ollama_model": os.getenv("OLLAMA_MODEL", "gemma4:e2b"),
        "ollama_keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "30m"),
        "ollama_think": os.getenv("OLLAMA_THINK", "").strip().lower(),
        "timeout": float(os.getenv("LLM_TIMEOUT", "300")),
    }


async def list_models(provider: str | None = None) -> list[str]:
    s = settings()
    provider = (provider or s["provider"]).lower()
    async with httpx.AsyncClient(timeout=10) as client:
        if provider == "ollama":
            r = await client.get(f"{s['ollama_base_url']}/api/tags")
            r.raise_for_status()
            return [m["name"] for m in r.json().get("models", [])]
        if provider == "gemini":
            key = os.getenv("GEMINI_API_KEY")
            if not key:
                return []
            r = await client.get(f"{GEMINI_ENDPOINT}/models", headers={"x-goog-api-key": key})
            r.raise_for_status()
            return [
                m["name"].removeprefix("models/")
                for m in r.json().get("models", [])
                if "generateContent" in m.get("supportedGenerationMethods", [])
            ]
    raise LLMError(f"不明なプロバイダです: {provider}")


async def chat(
    messages: list[dict[str, str]],
    *,
    system: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    think: bool | None = None,
) -> str:
    """messages: [{"role": "user"|"assistant", "content": "..."}]。応答のテキストを返す。

    think を True/False で渡すと、この呼び出しだけ OLLAMA_THINK より優先する（Ollama のときだけ）。
    検索語を作るなど、考えなくてよい短い処理を速くするために使う。
    """
    s = settings()
    provider = (provider or s["provider"]).lower()
    try:
        async with httpx.AsyncClient(timeout=s["timeout"]) as client:
            if provider == "ollama":
                return await _ollama(client, s, messages, system, model or s["ollama_model"], think)
            if provider == "gemini":
                return await _gemini(client, messages, system, model or s["gemini_model"])
    except httpx.HTTPStatusError as e:
        raise LLMError(f"{provider} がエラーを返しました（HTTP {e.response.status_code}）: {e.response.text[:300]}") from e
    except httpx.HTTPError as e:
        raise LLMError(f"{provider} に接続できませんでした: {e!r}") from e
    raise LLMError(f"不明なプロバイダです: {provider}")


async def _ollama(client, s, messages, system, model, think_override: bool | None = None) -> str:
    msgs = ([{"role": "system", "content": system}] if system else []) + messages
    body: dict[str, Any] = {"model": model, "messages": msgs, "stream": False, "keep_alive": s["ollama_keep_alive"]}
    think = s["ollama_think"]
    if think in ("true", "false"):
        body["think"] = think == "true"
    elif think in ("low", "medium", "high"):
        body["think"] = think
    if think_override is not None:
        body["think"] = think_override
    r = await client.post(f"{s['ollama_base_url']}/api/chat", json=body)
    r.raise_for_status()
    return r.json()["message"]["content"]


async def _gemini(client, messages, system, model) -> str:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise LLMError("GEMINI_API_KEY が .env に設定されていません。")
    body: dict[str, Any] = {
        "contents": [
            {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
            for m in messages
        ]
    }
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    r = await client.post(
        f"{GEMINI_ENDPOINT}/models/{model}:generateContent",
        headers={"x-goog-api-key": key},
        json=body,
    )
    r.raise_for_status()
    data = r.json()
    try:
        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError) as e:
        raise LLMError(f"Gemini の応答を読めませんでした: {str(data)[:300]}") from e
