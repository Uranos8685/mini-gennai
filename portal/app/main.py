"""ミニ源内ポータル。

源内Webのうち、AIアプリの登録・フォームの自動生成・実行（同期と非同期）・履歴と、
汎用のチャットだけを再現した開発用の画面です。ログインはありません。家のLAN内だけで使ってください。

AIアプリの呼び出し方は、源内Web（genai-web）の invokeExApp.ts と pollExAppStatus.ts に合わせています。
"""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import ipaddress
import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import llm

DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))
TIMEOUT = float(os.getenv("EXAPP_TIMEOUT_SECONDS", "29"))  # 源内の既定値
POLL_INTERVAL = float(os.getenv("POLL_INTERVAL_SECONDS", "5"))  # 源内は30秒
POLL_MAX_HOURS = float(os.getenv("POLL_MAX_HOURS", "96"))  # 源内は最長96時間
ALLOWED_HOSTS = [p.strip().lower() for p in os.getenv("EXAPP_ALLOWED_HOSTS", "sample-app,localhost,127.0.0.1").split(",") if p.strip()]
USER_ID = hashlib.sha256(os.getenv("PORTAL_USER", "local-user").encode()).hexdigest()
STATIC = Path(__file__).parent / "static"

# ---------- データベース（SQLite） ----------

_lock = threading.Lock()
_db: sqlite3.Connection | None = None


def db() -> sqlite3.Connection:
    global _db
    if _db is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        _db = sqlite3.connect(DATA_DIR / "portal.db", check_same_thread=False)
        _db.row_factory = sqlite3.Row
        _db.executescript("""
            CREATE TABLE IF NOT EXISTS apps (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT DEFAULT '',
              howto TEXT DEFAULT '', endpoint TEXT NOT NULL, api_key TEXT DEFAULT '',
              request_format TEXT NOT NULL, system_prompt_key TEXT DEFAULT '',
              created_at REAL, updated_at REAL);
            CREATE TABLE IF NOT EXISTS runs (
              id TEXT PRIMARY KEY, app_id TEXT NOT NULL, session_id TEXT,
              inputs TEXT, status TEXT, http_status INTEGER, status_url TEXT,
              result TEXT, error TEXT, created_at REAL, updated_at REAL);
            CREATE INDEX IF NOT EXISTS runs_app ON runs(app_id, created_at);
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
        """)
    return _db


def q(sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    with _lock:
        cur = db().execute(sql, args)
        db().commit()
        return [dict(r) for r in cur.fetchall()]


def app_public(row: dict[str, Any]) -> dict[str, Any]:
    """APIキーは画面に返さない。"""
    out = {k: v for k, v in row.items() if k != "api_key"}
    out["request_format"] = json.loads(row["request_format"])
    out["has_api_key"] = bool(row.get("api_key"))
    out["warnings"] = compat_warnings(row["endpoint"])
    return out


def run_public(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for k in ("inputs", "result"):
        out[k] = json.loads(row[k]) if row.get(k) else None
    return out


def get_app(app_id: str) -> dict[str, Any]:
    rows = q("SELECT * FROM apps WHERE id=?", (app_id,))
    if not rows:
        raise HTTPException(404, "AIアプリが見つかりません。")
    return rows[0]


def save_run(run_id: str, **fields: Any) -> None:
    fields["updated_at"] = time.time()
    for k in ("inputs", "result"):
        if k in fields and not isinstance(fields[k], str):
            fields[k] = json.dumps(fields[k], ensure_ascii=False)
    cols = ", ".join(f"{k}=?" for k in fields)
    q(f"UPDATE runs SET {cols} WHERE id=?", (*fields.values(), run_id))


# ---------- エンドポイントの確認 ----------

def host_allowed(host: str) -> bool:
    host = host.lower()
    return any(p == "*" or fnmatch.fnmatchcase(host, p) for p in ALLOWED_HOSTS)


def check_endpoint(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise HTTPException(400, "エンドポイントは http:// か https:// で始まるURLにしてください。")
    if parts.username or parts.password or parts.fragment:
        raise HTTPException(400, "エンドポイントに認証情報や # は含められません。")
    if not host_allowed(parts.hostname):
        raise HTTPException(
            400,
            f"ホスト {parts.hostname} は許可されていません。.env の EXAPP_ALLOWED_HOSTS に追加してください"
            "（源内の exAppInvokableHostnames に当たります）。",
        )


def compat_warnings(url: str) -> list[str]:
    """本物の源内に登録すると拒否される点を挙げる（ここでは警告だけで、実行はできます）。"""
    w: list[str] = []
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https":
        w.append("本物の源内は HTTPS のエンドポイントしか受け付けません。")
    if host == "localhost" or host.endswith(".localhost"):
        w.append("本物の源内は localhost を受け付けません。")
    else:
        try:
            ip = ipaddress.ip_address(host)
            if not ip.is_global:
                w.append("本物の源内はプライベートIPアドレスを受け付けません（公開IPかドメイン名が要ります）。")
        except ValueError:
            if "." not in host:
                w.append("本物の源内からは、ドット無しのホスト名（Docker内の名前など）は引けません。")
    return w


def resolve_status_url(status_url: Any, endpoint: str) -> str:
    """源内と同じく、status_url は「/」で始まる同一オリジンの相対パスだけ認める。"""
    if not isinstance(status_url, str) or not status_url.startswith("/") or status_url.startswith("//") or "\\" in status_url:
        raise ValueError("status_url は「/」で始まる同一オリジンの相対パスにしてください（源内はそれ以外を拒否します）。")
    resolved = urljoin(endpoint, status_url)
    if urlsplit(resolved)[:2] != urlsplit(endpoint)[:2]:
        raise ValueError("status_url はエンドポイントと同じオリジンにしてください。")
    return resolved


def headers_for(app_row: dict[str, Any]) -> dict[str, str]:
    return {"Content-Type": "application/json", "x-api-key": app_row.get("api_key") or "", "x-user-id": USER_ID}


def error_text(body: Any, fallback: str) -> str:
    if isinstance(body, dict):
        for k in ("outputs", "error", "message", "detail"):
            v = body.get(k)
            if isinstance(v, str) and v:
                return v
            if isinstance(v, dict) and isinstance(v.get("message"), str):
                return v["message"] + (f"（{v['details']}）" if v.get("details") else "")
    return fallback


# ---------- 非同期実行の見回り ----------

async def poll_once(client: httpx.AsyncClient) -> None:
    pending = q("SELECT * FROM runs WHERE status IN ('ACCEPTED','PENDING','IN_PROGRESS')")
    for run in pending:
        if time.time() - run["created_at"] > POLL_MAX_HOURS * 3600:
            save_run(run["id"], status="ERROR", error="待ち時間の上限を過ぎたため、確認をやめました。")
            continue
        try:
            app_row = get_app(run["app_id"])
        except HTTPException:
            save_run(run["id"], status="ERROR", error="AIアプリが削除されました。")
            continue
        try:
            r = await client.get(run["status_url"], headers=headers_for(app_row))
        except httpx.HTTPError as e:
            save_run(run["id"], error=f"状態の確認に失敗しました（再試行します）: {e!r}")
            continue
        if r.status_code >= 300:
            save_run(run["id"], error=f"状態の確認で HTTP {r.status_code} が返りました（再試行します）。")
            continue
        try:
            body = r.json()
        except ValueError:
            save_run(run["id"], error="状態の確認の応答がJSONではありません（再試行します）。")
            continue
        status = body.get("status") if isinstance(body, dict) else None
        if status not in ("PENDING", "IN_PROGRESS", "COMPLETED", "ERROR"):
            save_run(run["id"], error=f"status の値が不正です: {status!r}（再試行します）")
            continue
        save_run(run["id"], status=status, result=body,
                 error=error_text(body, "AIアプリがエラーを返しました。") if status == "ERROR" else None)


async def poller() -> None:
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as client:
        while True:
            try:
                await poll_once(client)
            except Exception as e:  # 見回りは止めない
                print("poller error:", repr(e), flush=True)
            await asyncio.sleep(POLL_INTERVAL)


# ---------- サンプルAIアプリの自動登録 ----------

SEED_BASE = os.getenv("SEED_APPS_BASE_URL", "http://sample-app:8000").rstrip("/")
SEED_KEY = os.getenv("SAMPLE_APP_API_KEY", "")


async def seed_sample_apps() -> None:
    """サンプルAIアプリ集の /catalog を読み、まだ登録したことのないアプリだけを登録する。

    登録したアプリの id は meta テーブルに記録するので、利用者が消したり書き換えたりしたアプリを
    もう一度足すことはない。サンプルAIアプリ集にアプリが増えたときは、増えた分だけを登録する。
    SEED_APPS_BASE_URL=off で自動登録を止められる。
    """
    if not SEED_BASE or SEED_BASE.lower() == "off":
        return
    if not SEED_KEY:
        print("seed: SAMPLE_APP_API_KEY が空なので、サンプルAIアプリの自動登録はしません。", flush=True)
        return
    catalog = None
    async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
        for _ in range(60):  # サンプルAIアプリ集の起動を最長2分待つ
            try:
                r = await client.get(SEED_BASE + "/catalog", headers={"x-api-key": SEED_KEY})
                if r.status_code == 200:
                    catalog = r.json()
                    break
                print(f"seed: /catalog が {r.status_code} を返しました。", flush=True)
                if r.status_code in (401, 404):
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(2)
    if not isinstance(catalog, list):
        print(f"seed: {SEED_BASE} に接続できなかったので、自動登録はしません。", flush=True)
        return
    added = []
    for item in catalog:
        key = f"seeded:{item.get('id')}"
        if q("SELECT 1 FROM meta WHERE key=?", (key,)):
            continue
        endpoint = SEED_BASE + item["endpoint"]
        if not host_allowed(urlsplit(endpoint).hostname or ""):
            print(f"seed: {endpoint} のホストが EXAPP_ALLOWED_HOSTS にないため、登録しません。", flush=True)
            continue
        now = time.time()
        q("INSERT INTO apps VALUES (?,?,?,?,?,?,?,?,?,?)",
          (str(uuid.uuid4()), item["name"] + "（サンプル）", item.get("description", ""), item.get("howto", ""),
           endpoint, SEED_KEY, json.dumps(item["request_format"], ensure_ascii=False),
           item.get("system_prompt_key", ""), now, now))
        q("INSERT INTO meta VALUES (?,?)", (key, str(now)))
        added.append(item["name"])
    if added:
        print("seed: 登録しました: " + "、".join(added), flush=True)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db()
    task = asyncio.create_task(poller())
    seed = asyncio.create_task(seed_sample_apps())
    yield
    task.cancel()
    seed.cancel()


app = FastAPI(title="ミニ源内", lifespan=lifespan)


# ---------- 生成AI（汎用チャット） ----------

class ChatIn(BaseModel):
    messages: list[dict[str, str]]
    provider: str | None = None
    model: str | None = None
    system: str | None = None


@app.get("/api/llm")
async def llm_info():
    s = llm.settings()
    return {k: s[k] for k in ("provider", "gemini_model", "gemini_configured", "ollama_base_url", "ollama_model")}


@app.get("/api/llm/models")
async def llm_models(provider: str):
    try:
        return {"models": await llm.list_models(provider)}
    except Exception as e:
        raise HTTPException(502, f"モデル一覧を取れませんでした: {e!r}")


@app.post("/api/chat")
async def chat(body: ChatIn):
    msgs = [m for m in body.messages if m.get("role") in ("user", "assistant") and m.get("content")]
    if not msgs or msgs[-1]["role"] != "user":
        raise HTTPException(400, "最後のメッセージはユーザーの発言にしてください。")
    try:
        text = await llm.chat(msgs, system=body.system or None, provider=body.provider, model=body.model)
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    return {"content": text}


# ---------- AIアプリの登録 ----------

class AppIn(BaseModel):
    name: str
    description: str = ""
    howto: str = ""
    endpoint: str
    api_key: str | None = None  # 更新時に空なら変更しない
    request_format: dict[str, Any]
    system_prompt_key: str = ""


def validate_format(fmt: dict[str, Any]) -> None:
    types = {"text", "number", "textarea", "file", "select", "checkbox", "radio", "hidden"}
    for key, d in fmt.items():
        if not isinstance(d, dict) or d.get("type") not in types:
            raise HTTPException(400, f"「{key}」の type は {', '.join(sorted(types))} のどれかにしてください。")
        if d["type"] == "hidden" and "default_value" not in d:
            raise HTTPException(400, f"「{key}」(hidden) には default_value が必須です。")
        if d["type"] in ("select", "checkbox", "radio") and not isinstance(d.get("items"), list):
            raise HTTPException(400, f"「{key}」には items（配列）が必須です。")
        if d["type"] != "hidden" and key != "conversation_history" and not d.get("title"):
            raise HTTPException(400, f"「{key}」には title が必須です。")


@app.get("/api/apps")
async def list_apps():
    return [app_public(r) for r in q("SELECT * FROM apps ORDER BY created_at")]


@app.post("/api/apps")
async def create_app(body: AppIn):
    check_endpoint(body.endpoint)
    validate_format(body.request_format)
    app_id = str(uuid.uuid4())
    now = time.time()
    q("INSERT INTO apps VALUES (?,?,?,?,?,?,?,?,?,?)",
      (app_id, body.name, body.description, body.howto, body.endpoint, body.api_key or "",
       json.dumps(body.request_format, ensure_ascii=False), body.system_prompt_key, now, now))
    return app_public(get_app(app_id))


@app.get("/api/apps/{app_id}")
async def read_app(app_id: str):
    return app_public(get_app(app_id))


@app.put("/api/apps/{app_id}")
async def update_app(app_id: str, body: AppIn):
    old = get_app(app_id)
    check_endpoint(body.endpoint)
    validate_format(body.request_format)
    q("""UPDATE apps SET name=?, description=?, howto=?, endpoint=?, api_key=?, request_format=?,
         system_prompt_key=?, updated_at=? WHERE id=?""",
      (body.name, body.description, body.howto, body.endpoint, body.api_key or old["api_key"],
       json.dumps(body.request_format, ensure_ascii=False), body.system_prompt_key, time.time(), app_id))
    return app_public(get_app(app_id))


@app.delete("/api/apps/{app_id}")
async def delete_app(app_id: str):
    get_app(app_id)
    q("DELETE FROM runs WHERE app_id=?", (app_id,))
    q("DELETE FROM apps WHERE id=?", (app_id,))
    return {"ok": True}


# ---------- AIアプリの実行 ----------

class InvokeIn(BaseModel):
    inputs: dict[str, Any]
    sessionId: str | None = None


@app.post("/api/apps/{app_id}/invoke")
async def invoke(app_id: str, body: InvokeIn):
    app_row = get_app(app_id)
    endpoint = app_row["endpoint"]
    check_endpoint(endpoint)
    run_id = str(uuid.uuid4())
    now = time.time()
    q("INSERT INTO runs (id, app_id, session_id, inputs, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
      (run_id, app_id, body.sessionId, json.dumps(body.inputs, ensure_ascii=False), "RUNNING", now, now))

    payload: dict[str, Any] = {"inputs": body.inputs}
    if body.sessionId:
        payload["sessionId"] = body.sessionId
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as client:
            r = await client.post(endpoint, headers=headers_for(app_row), json=payload)
    except httpx.TimeoutException:
        save_run(run_id, status="ERROR",
                 error=f"{TIMEOUT:.0f}秒以内に応答がありませんでした。源内でも同じく打ち切られます。時間がかかる処理は非同期にしてください。")
        return run_public(q("SELECT * FROM runs WHERE id=?", (run_id,))[0])
    except httpx.HTTPError as e:
        save_run(run_id, status="ERROR", error=f"AIアプリに接続できませんでした: {e!r}")
        return run_public(q("SELECT * FROM runs WHERE id=?", (run_id,))[0])
    elapsed = time.monotonic() - started

    try:
        resp: Any = r.json()
    except ValueError:
        resp = {"outputs": r.text}  # 源内と同じく、JSONでなければ本文をそのまま出力とする

    if 300 <= r.status_code < 400:
        save_run(run_id, status="ERROR", http_status=r.status_code, result=resp,
                 error="AIアプリがリダイレクトを返しました。源内はリダイレクトをたどりません。")
    elif r.status_code == 202 and isinstance(resp, dict) and resp.get("status_url"):
        try:
            status_url = resolve_status_url(resp["status_url"], endpoint)
            save_run(run_id, status="ACCEPTED", http_status=202, status_url=status_url, result=resp)
        except ValueError as e:
            save_run(run_id, status="ERROR", http_status=202, result=resp, error=str(e))
    elif r.status_code >= 400:
        save_run(run_id, status="ERROR", http_status=r.status_code, result=resp,
                 error=error_text(resp, f"AIアプリが HTTP {r.status_code} を返しました。"))
    else:
        save_run(run_id, status="COMPLETED", http_status=r.status_code, result=resp)

    out = run_public(q("SELECT * FROM runs WHERE id=?", (run_id,))[0])
    out["elapsed_seconds"] = round(elapsed, 2)
    return out


@app.get("/api/apps/{app_id}/runs")
async def list_runs(app_id: str):
    return [run_public(r) for r in q("SELECT * FROM runs WHERE app_id=? ORDER BY created_at DESC LIMIT 50", (app_id,))]


@app.get("/api/runs/{run_id}")
async def read_run(run_id: str):
    rows = q("SELECT * FROM runs WHERE id=?", (run_id,))
    if not rows:
        raise HTTPException(404, "実行履歴が見つかりません。")
    return run_public(rows[0])


@app.delete("/api/runs/{run_id}")
async def delete_run(run_id: str):
    q("DELETE FROM runs WHERE id=?", (run_id,))
    return {"ok": True}


# ---------- 画面 ----------

@app.middleware("http")
async def no_stale_static(request, call_next):
    # 更新後に古い app.js が使われないよう、毎回確認させる（変更がなければ 304 で軽い）
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")
