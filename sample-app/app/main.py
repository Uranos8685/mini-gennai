"""サンプルAIアプリ集。源内のAIアプリAPI仕様に沿っています。

アプリの中身は apps.py にあります。ここでは、源内とのやりとり（エンドポイント）だけを扱います。

  POST /apps/{id}/invoke             同期実行。{"outputs": "..."} を返す（mode が sync のアプリ）
  POST /apps/{id}/requests/          非同期実行の受付。202 と status_url を返す（どのアプリでも可）
  GET  /apps/{id}/status/{request}   非同期実行の状態
  GET  /catalog                      アプリの一覧（ポータルが自動登録に使う）
  GET  /health                       動作確認用（APIキー不要）

  旧版との互換：POST /invoke、POST /requests/、GET /status/{id} は「文書要約」として動きます。

APIキーは x-api-key ヘッダーで受け取り、環境変数 APP_API_KEY と照合します。
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from . import llm
from .apps import APPS, AppDef
from .inputs import InputError

app = FastAPI(title="源内サンプルAIアプリ集")

API_KEY = os.getenv("APP_API_KEY", "")

# 非同期ジョブ（メモリ上。再起動で消えます）
JOBS: dict[str, dict[str, Any]] = {}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def check_key(x_api_key: str | None) -> None:
    if not API_KEY:
        raise HTTPException(500, detail="サーバーに APP_API_KEY が設定されていません。")
    if not x_api_key or not secrets.compare_digest(x_api_key, API_KEY):
        raise HTTPException(401, detail="APIキーが正しくありません。")


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    # 源内は error か message を文字列で読むので、両方入れておく
    return JSONResponse(
        status_code=exc.status_code,
        content={"outputs": str(exc.detail), "error": str(exc.detail), "message": str(exc.detail)},
    )


def get_app_def(app_id: str) -> AppDef:
    a = APPS.get(app_id)
    if not a:
        raise HTTPException(404, detail=f"アプリ {app_id} はありません。")
    return a


async def read_inputs(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except ValueError:  # JSON の誤りと、UTF-8 でない本文の両方
        raise HTTPException(400, detail="UTF-8 の JSON で送ってください。")
    inputs = body.get("inputs") if isinstance(body, dict) else None
    if not isinstance(inputs, dict):
        raise HTTPException(400, detail='"inputs" がありません。')
    return inputs


def prepare(a: AppDef, inputs: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
    """入力の誤りは、生成AIを呼ぶ前に 400 で返す。"""
    try:
        return a.build(inputs)
    except InputError as e:
        raise HTTPException(400, detail=str(e))


async def generate(a: AppDef, system: str, messages: list[dict[str, str]], inputs: dict[str, Any],
                   progress=lambda _msg: None) -> str:
    # 開発用：hidden 項目 _simulate で遅延やエラーを再現できます
    sim = inputs.get("_simulate")
    if sim == "error":
        raise llm.LLMError("_simulate=error によるテスト用のエラーです。")
    if isinstance(sim, (int, float)) and not isinstance(sim, bool) and sim > 0:
        await asyncio.sleep(min(float(sim), 600))
    if a.run:   # 検索などの処理を挟むアプリ
        return await a.run(inputs, progress)
    return await llm.chat(messages, system=system)


# ---------- 同期 ----------

async def invoke_app(a: AppDef, request: Request, x_api_key: str | None):
    check_key(x_api_key)
    inputs = await read_inputs(request)
    system, messages = prepare(a, inputs)
    try:
        text = await generate(a, system, messages, inputs)
    except llm.LLMError as e:
        raise HTTPException(502, detail=str(e))
    return {"outputs": text}


@app.post("/apps/{app_id}/invoke")
async def invoke(app_id: str, request: Request, x_api_key: str | None = Header(None)):
    return await invoke_app(get_app_def(app_id), request, x_api_key)


# ---------- 非同期 ----------

async def worker(a: AppDef, job_id: str, system: str, messages: list[dict[str, str]], inputs: dict[str, Any]) -> None:
    job = JOBS[job_id]
    job.update(status="IN_PROGRESS", progress="生成AIに問い合わせています…", updated_at=now())

    def progress(msg: str) -> None:
        job.update(progress=msg, updated_at=now())

    try:
        text = await generate(a, system, messages, inputs, progress)
    except llm.LLMError as e:
        job.update(status="ERROR", updated_at=now(),
                   error={"message": "処理中にエラーが発生しました。", "details": str(e)})
        return
    except Exception as e:  # 思わぬ失敗でも、IN_PROGRESS のまま残さない
        job.update(status="ERROR", updated_at=now(),
                   error={"message": "処理中に思わぬエラーが発生しました。", "details": repr(e)[:300]})
        return
    job.update(status="COMPLETED", progress="完了しました。", outputs=text, updated_at=now())
    # 開発用：hidden 項目 _artifact が真なら、結果を成果物（ファイル）としても返す。
    # 源内Webの画面は content を読みます（仕様書の例は contents）。
    # 本物の源内は成果物をすべて <img> で表示するため、画像以外を返すと壊れた画像になります。
    if inputs.get("_artifact"):
        job["artifacts"] = [{"display_name": "result.md",
                             "content": base64.b64encode(text.encode("utf-8")).decode("ascii")}]


async def accept(a: AppDef, request: Request, background: BackgroundTasks, x_api_key: str | None, status_prefix: str):
    check_key(x_api_key)
    inputs = await read_inputs(request)
    system, messages = prepare(a, inputs)
    job_id = str(uuid.uuid4())
    JOBS[job_id] = {"request_id": job_id, "status": "PENDING", "progress": "受け付けました。",
                    "created_at": now(), "updated_at": now()}
    background.add_task(worker, a, job_id, system, messages, inputs)
    # status_url は同じオリジンの相対パスにする（源内はそれ以外を拒否します）
    return JSONResponse(status_code=202, content={
        "outputs": "リクエストを受け付けました", "request_id": job_id,
        "status": "PENDING", "status_url": f"{status_prefix}/status/{job_id}"})


@app.post("/apps/{app_id}/requests")
@app.post("/apps/{app_id}/requests/", include_in_schema=False)
async def create_request(app_id: str, request: Request, background: BackgroundTasks, x_api_key: str | None = Header(None)):
    return await accept(get_app_def(app_id), request, background, x_api_key, f"/apps/{app_id}")


def job_status(job_id: str, x_api_key: str | None):
    check_key(x_api_key)
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, detail="そのリクエストIDは見つかりません。")
    return job


@app.get("/apps/{app_id}/status/{job_id}")
async def status(app_id: str, job_id: str, x_api_key: str | None = Header(None)):
    get_app_def(app_id)
    return job_status(job_id, x_api_key)


# ---------- 旧版との互換（文書要約） ----------

@app.post("/invoke", include_in_schema=False)
async def legacy_invoke(request: Request, x_api_key: str | None = Header(None)):
    return await invoke_app(APPS["summarize"], request, x_api_key)


@app.post("/requests", include_in_schema=False)
@app.post("/requests/", include_in_schema=False)
async def legacy_request(request: Request, background: BackgroundTasks, x_api_key: str | None = Header(None)):
    return await accept(APPS["summarize"], request, background, x_api_key, "")


@app.get("/status/{job_id}", include_in_schema=False)
async def legacy_status(job_id: str, x_api_key: str | None = Header(None)):
    return job_status(job_id, x_api_key)


# ---------- 一覧と動作確認 ----------

@app.get("/catalog")
async def catalog(x_api_key: str | None = Header(None)):
    """源内の登録画面に書く内容を、アプリごとに返す。endpoint はこのサーバーからの相対パス。"""
    check_key(x_api_key)
    return [{
        "id": a.id, "name": a.name, "description": a.description, "howto": a.howto, "mode": a.mode,
        "endpoint": f"/apps/{a.id}/invoke" if a.mode == "sync" else f"/apps/{a.id}/requests/",
        "request_format": a.request_format,
        "system_prompt_key": "system_prompt" if "system_prompt" in a.request_format else "",
    } for a in APPS.values()]


@app.get("/health")
async def health():
    s = llm.settings()
    return {"ok": True, "apps": list(APPS), "provider": s["provider"],
            "model": s["gemini_model"] if s["provider"] == "gemini" else s["ollama_model"]}
