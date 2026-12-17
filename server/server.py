# server/server.py
import uvicorn
from contextlib import asynccontextmanager
from pathlib import Path
import sys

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
from routes import agent, panel, v2
from result_store import result_store

@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Инициализирует хранилища и восстанавливает состояние перед приёмом запросов."""
    print("[*] Geryon Recon — starting up...")
    db.init_db()
    result_store.initialize()
    load_from_db()
    print(f"[+] loaded {len(BOTS)} bots, {len(TASKS)} tasks from DB")
    yield


app = FastAPI(lifespan=lifespan)

# Подключаем роутеры
app.include_router(agent.router)
app.include_router(panel.router)
app.include_router(v2.router)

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