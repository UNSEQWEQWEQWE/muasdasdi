import os
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
import httpx
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
import yt_dlp

BOT_TOKEN = os.getenv("BOT_TOKEN", "ТВОЙ_ТОКЕН_ЗДЕСЬ")
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# Временная база в памяти (для теста). В реальности нужна SQLite.
tracks_db = {}

@dp.message(Command("start"))
async def start_cmd(message: types.Message):
    await message.answer("Привет! Кинь ссылку на трек, и я его скачаю.")

@dp.message()
async def handle_url(message: types.Message):
    url = message.text.strip()
    if not url.startswith("http"): return
    
    msg = await message.answer("⏳ Скачиваю...")
    try:
        ydl_opts = {'format': 'bestaudio/best', 'outtmpl': 'downloads/%(id)s.%(ext)s', 'quiet': True}
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
            
            # Отправляем файл в телегу, чтобы получить file_id
            audio = types.FSInputFile(filename)
            tg_msg = await message.answer_audio(audio, title=info.get('title'), performer=info.get('uploader'))
            
            # Сохраняем в базу
            file_id = tg_msg.audio.file_id
            track_id = str(len(tracks_db) + 1)
            tracks_db[track_id] = {
                "id": track_id, 
                "title": info.get('title', 'Unknown'), 
                "artist": info.get('uploader', 'Unknown'), 
                "file_id": file_id
            }
            
            await msg.delete()
            os.remove(filename)
    except Exception as e:
        await msg.edit_text(f"Ошибка: {e}")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Запускаем бота в фоне
    asyncio.create_task(dp.start_polling(bot))
    yield

app = FastAPI(lifespan=lifespan)

# Разрешаем CORS
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

@app.get("/")
async def serve_frontend():
    # Отдаем HTML файл прямо с сервера
    with open("index.html", "r", encoding="utf-8") as f:
        return HTMLResponse(f.read())

@app.get("/api/tracks")
async def get_tracks():
    return list(tracks_db.values())

@app.get("/api/stream/{track_id}")
async def stream_track(track_id: str):
    if track_id not in tracks_db: return {"error": "Not found"}
    
    file_id = tracks_db[track_id]["file_id"]
    async with httpx.AsyncClient() as client:
        res = await client.get(f"https://api.telegram.org/bot{BOT_TOKEN}/getFile?file_id={file_id}")
        file_path = res.json()["result"]["file_path"]
        file_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}"

    async def stream_generator():
        async with httpx.AsyncClient() as client:
            async with client.stream("GET", file_url) as response:
                async for chunk in response.aiter_bytes():
                    yield chunk

    return StreamingResponse(stream_generator(), media_type="audio/mpeg")