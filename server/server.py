# server/server.py
import asyncio
from contextlib import asynccontextmanager, suppress
from pathlib import Path
import sys
import uvicorn

# Allow the server process to import the shared root-level geryon_core package.
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
from fastapi import FastAPI
from fastapi.responses import RedirectResponse, Response, FileResponse
from fastapi.staticfiles import StaticFiles
from config import HOST, PORT

import db
from state import BOTS, TASKS, load_from_db
from logic import cleanup
from routes import agent, panel, v2
from result_store import result_store


MAX_REQUEST_BODY_BYTES = 2 * 1024 * 1024


class MaxRequestBodySizeMiddleware:
    """Reject oversized request bodies before FastAPI parses JSON payloads."""

    def __init__(self, app, max_body_size: int = MAX_REQUEST_BODY_BYTES):
        self.app = app
        self.max_body_size = max_body_size

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        content_length = headers.get(b"content-length")
        if content_length:
            try:
                if int(content_length) > self.max_body_size:
                    await self._reject(send)
                    return
            except ValueError:
                await self._reject(send)
                return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > self.max_body_size:
                await self._reject(send)
                return
            if not message.get("more_body", False):
                break

        replayed = False

        async def replay_receive():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {
                    "type": "http.request",
                    "body": bytes(body),
                    "more_body": False,
                }
            return await receive()

        await self.app(scope, replay_receive, send)

    @staticmethod
    async def _reject(send):
        payload = b'{"detail":"Request body exceeds the 2 MB limit"}'
        await send({
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode("ascii")),
            ],
        })
        await send({"type": "http.response.body", "body": payload})


async def _cleanup_loop():
    """Reap stale agents even when no browser panel is polling the API."""
    while True:
        await asyncio.sleep(5)
        try:
            cleanup()
        except Exception as exc:
            print(f"[!] background cleanup failed: {type(exc).__name__}: {exc}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize storage, recover tasks and run the stale-agent reaper."""
    print("[*] Geryon Recon — starting up...")
    db.init_db()
    result_store.initialize()
    orphaned_results = result_store.delete_orphaned_results()
    if orphaned_results:
        print(f"[!] removed {orphaned_results} orphaned canonical results")
    load_from_db()
    print(f"[+] loaded {len(BOTS)} bots, {len(TASKS)} tasks from DB")
    reaper = asyncio.create_task(_cleanup_loop())
    try:
        yield
    finally:
        reaper.cancel()
        with suppress(asyncio.CancelledError):
            await reaper


app = FastAPI(lifespan=lifespan)
app.add_middleware(MaxRequestBodySizeMiddleware, max_body_size=MAX_REQUEST_BODY_BYTES)

# Подключаем роутеры
app.include_router(agent.router)
app.include_router(panel.router)
app.include_router(v2.router)
app.include_router(v2.agent_router)

PANEL_DIR = BASE_DIR / "panel"

# Оставляем статику для CSS, JS и картинок
app.mount("/static", StaticFiles(directory=str(PANEL_DIR)), name="static")


@app.get("/")
async def root():
    """Корень ведет на меню."""
    return RedirectResponse(url="/menu")


@app.get("/menu")
async def get_menu():
    """Красивая ссылка для меню."""
    return FileResponse(PANEL_DIR / "menu.html")


@app.get("/analytics")
async def get_analytics():
    """Страница аналитики и экспорта отчётов."""
    return FileResponse(PANEL_DIR / "analytics.html")


@app.get("/panel")
async def get_panel():
    """Красивая ссылка для панели."""
    return FileResponse(PANEL_DIR / "panel.html")


@app.get("/about")
async def get_about():
    """Красивая ссылка для страницы о проекте."""
    return FileResponse(PANEL_DIR / "about.html")


@app.get("/favicon.ico")
async def favicon():
    """Глушим 404 на favicon."""
    return Response(status_code=204)


if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT)
