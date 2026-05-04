"""Home Inventory web app — FastAPI server backed by agent_memory_sdk."""

import os
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from agent_memory_sdk import MemoryManager, MemoryType

from . import vision

APP_DIR = Path(__file__).parent
STATIC_DIR = APP_DIR / "static"
PHOTOS_DIR = Path(os.environ.get("PHOTOS_DIR") or APP_DIR / "photos")
DB_PATH = Path(os.environ.get("INVENTORY_DB_PATH") or APP_DIR / "inventory.db")

INVENTORY_TAG = "home_inventory"
AGENT_ID = "home_inventory_app"

PHOTOS_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Home Inventory")
memory = MemoryManager(store_type="sqlite", db_path=str(DB_PATH))

app.mount("/photos", StaticFiles(directory=str(PHOTOS_DIR)), name="photos")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _memory_to_item(m) -> dict:
    md = m.metadata or {}
    return {
        "id": m.id,
        "name": md.get("name", m.content[:60]),
        "category": md.get("category", "other"),
        "description": md.get("description", m.content),
        "room": md.get("room"),
        "photo_url": f"/photos/{md['photo_filename']}" if md.get("photo_filename") else None,
        "estimated_value_usd": md.get("estimated_value_usd"),
        "scene_summary": md.get("scene_summary"),
        "timestamp": m.timestamp.isoformat(),
        "tags": m.tags,
    }


def _is_inventory(m) -> bool:
    return INVENTORY_TAG in (m.tags or [])


@app.get("/")
def root():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "vision_enabled": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "store": memory.store_type,
    }


@app.post("/api/scan")
async def scan(
    photo: UploadFile = File(...),
    room: Optional[str] = Form(None),
):
    image_bytes = await photo.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Empty upload")

    media_type = photo.content_type or "image/jpeg"
    ext = ".jpg"
    if "png" in media_type:
        ext = ".png"
    elif "webp" in media_type:
        ext = ".webp"

    photo_filename = f"{uuid.uuid4().hex}{ext}"
    (PHOTOS_DIR / photo_filename).write_bytes(image_bytes)

    try:
        result = vision.identify_items(image_bytes, media_type=media_type, room_hint=room)
    except RuntimeError as e:
        return JSONResponse(
            status_code=503,
            content={
                "error": str(e),
                "photo_url": f"/photos/{photo_filename}",
                "items": [],
            },
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Vision error: {e}")

    created = []
    for item in result.items:
        tags = [INVENTORY_TAG, item.category]
        if room:
            tags.append(room)
        entry = memory.add_memory(
            content=f"{item.name}: {item.description}",
            memory_type=MemoryType.SEMANTIC,
            agent_id=AGENT_ID,
            tags=tags,
            metadata={
                "name": item.name,
                "category": item.category,
                "description": item.description,
                "room": room,
                "photo_filename": photo_filename,
                "estimated_value_usd": item.estimated_value_usd,
                "scene_summary": result.scene_summary,
            },
        )
        created.append(_memory_to_item(entry))

    return {
        "photo_url": f"/photos/{photo_filename}",
        "scene_summary": result.scene_summary,
        "items": created,
    }


@app.get("/api/items")
def list_items(q: Optional[str] = None, room: Optional[str] = None) -> List[dict]:
    if q:
        results = memory.search_memory(query=q, limit=200)
    else:
        results = memory.get_memories_by_agent(AGENT_ID, limit=500)

    items = [_memory_to_item(m) for m in results if _is_inventory(m)]
    if room:
        items = [it for it in items if it.get("room") == room]
    items.sort(key=lambda x: x["timestamp"], reverse=True)
    return items


@app.get("/api/items/{item_id}")
def get_item(item_id: str):
    m = memory.get_memory(item_id)
    if not m or not _is_inventory(m):
        raise HTTPException(status_code=404, detail="Item not found")
    return _memory_to_item(m)


@app.delete("/api/items/{item_id}")
def delete_item(item_id: str):
    m = memory.get_memory(item_id)
    if not m or not _is_inventory(m):
        raise HTTPException(status_code=404, detail="Item not found")
    ok = memory.delete_memory(item_id)
    return {"deleted": ok, "id": item_id}


@app.get("/api/rooms")
def list_rooms():
    results = memory.get_memories_by_agent(AGENT_ID, limit=1000)
    rooms = sorted({m.metadata.get("room") for m in results if _is_inventory(m) and m.metadata.get("room")})
    return rooms
