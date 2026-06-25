from fastapi import FastAPI, UploadFile, File, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
import os
import shutil
import uuid
import io
from typing import List
from PIL import Image

from .database import (
    init_db, save_photo, save_faces, get_all_faces,
    get_unassigned_faces, get_all_persons_with_centroids,
    create_person, assign_face_to_person,
    get_all_persons, get_photos_for_person, get_person_id_by_embedding
)
from .face_utils import extract_faces, cluster_unassigned_faces, compare_faces

app = FastAPI()

# Setup directories
os.makedirs("uploads/events", exist_ok=True)
os.makedirs("uploads/selfies", exist_ok=True)
os.makedirs("static", exist_ok=True)

# Initialize database
init_db()

# Mounts
app.mount("/static", StaticFiles(directory="static"), name="static")
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")


@app.get("/")
async def root():
    return RedirectResponse(url="/static/index.html")


# ── List all event photo files ─────────────────────────────────────────────
@app.get("/api/photos")
async def list_event_photos():
    events_dir = "uploads/events"
    allowed_ext = {".jpg", ".jpeg", ".png", ".webp"}
    files = []
    if os.path.isdir(events_dir):
        for fname in sorted(os.listdir(events_dir)):
            if os.path.splitext(fname)[1].lower() in allowed_ext:
                files.append(f"/uploads/events/{fname}")
    return {"photos": files}


@app.post("/api/reindex")
async def reindex_photos(background_tasks: BackgroundTasks):
    """Scan uploads/events/ and re-extract faces for any file not in the DB."""
    import sqlite3 as _sq
    conn = _sq.connect("data.db")
    cursor = conn.cursor()
    cursor.execute("SELECT filename FROM photos")
    existing = {row[0] for row in cursor.fetchall()}
    conn.close()

    events_dir = "uploads/events"
    allowed_ext = {".jpg", ".jpeg", ".png", ".webp"}
    queued = 0
    if os.path.isdir(events_dir):
        for fname in os.listdir(events_dir):
            if os.path.splitext(fname)[1].lower() in allowed_ext:
                key = f"events/{fname}"
                if key not in existing:
                    filepath = os.path.join(events_dir, fname)
                    background_tasks.add_task(process_event_photo, fname, filepath)
                    queued += 1

    return {"message": f"Reindex started. {queued} new photos queued for processing."}


# ── Upload event photos ────────────────────────────────────────────────────
@app.post("/api/photos")
async def upload_event_photos(background_tasks: BackgroundTasks, files: List[UploadFile] = File(...)):
    for file in files:
        ext = file.filename.rsplit('.', 1)[-1]
        unique_name = f"{uuid.uuid4().hex}.{ext}"
        filepath = os.path.join("uploads/events", unique_name)
        with open(filepath, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        background_tasks.add_task(process_event_photo, unique_name, filepath)
    return {"message": "Photos uploading and processing in background."}


def process_event_photo(filename: str, filepath: str):
    encodings, boxes = extract_faces(filepath)
    if encodings:
        photo_id = save_photo(f"events/{filename}")
        save_faces(photo_id, encodings, boxes)
        # Auto-cluster newly added faces immediately
        _run_clustering()


def _run_clustering():
    """Cluster any unassigned faces into persons. Safe to call at any time."""
    try:
        unassigned = get_unassigned_faces()
        if not unassigned:
            return
        existing = get_all_persons_with_centroids()
        assignments, new_clusters = cluster_unassigned_faces(unassigned, existing)
        id_map = {}
        for local_key, info in new_clusters.items():
            pid = create_person(info["thumbnail_filename"], info["thumbnail_box"])
            id_map[local_key] = pid
        for a in assignments:
            if a["cluster_type"] == "existing":
                assign_face_to_person(a["face_id"], a["cluster_key"])
            else:
                pid = id_map.get(a["cluster_key"])
                if pid:
                    assign_face_to_person(a["face_id"], pid)
    except Exception as e:
        print(f"Auto-cluster error: {e}")


# ── Cluster unassigned faces into persons ─────────────────────────────────
@app.post("/api/cluster")
async def cluster_faces():
    import traceback
    import sqlite3 as _sq

    try:
        # Check if photos exist but face extraction is still running
        conn = _sq.connect("data.db")
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM photos")
        photo_count = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM faces")
        face_count = cur.fetchone()[0]
        conn.close()

        disk_photos = len([
            f for f in os.listdir("uploads/events")
            if os.path.splitext(f)[1].lower() in {".jpg", ".jpeg", ".png", ".webp"}
        ])

        if face_count == 0 and disk_photos > 0:
            return {
                "message": "Face extraction is still running in the background. Please wait 30-60 seconds and try again.",
                "new_persons": 0,
                "assigned": 0,
                "still_processing": True,
                "photos_on_disk": disk_photos,
                "photos_indexed": photo_count,
                "faces_extracted": face_count,
            }

        unassigned = get_unassigned_faces()
        if not unassigned:
            return {"message": "All faces already assigned to persons.", "new_persons": 0, "assigned": 0}

        existing_persons = get_all_persons_with_centroids()
        assignments, new_clusters = cluster_unassigned_faces(unassigned, existing_persons)

        cluster_key_to_person_id: dict = {}
        for local_key, info in new_clusters.items():
            pid = create_person(info["thumbnail_filename"], info["thumbnail_box"])
            cluster_key_to_person_id[local_key] = pid

        assigned_count = 0
        for a in assignments:
            if a["cluster_type"] == "existing":
                assign_face_to_person(a["face_id"], a["cluster_key"])
            else:
                person_id = cluster_key_to_person_id.get(a["cluster_key"])
                if person_id:
                    assign_face_to_person(a["face_id"], person_id)
            assigned_count += 1

        return {
            "message": "Clustering complete.",
            "new_persons": len(new_clusters),
            "assigned": assigned_count
        }

    except Exception as e:
        tb = traceback.format_exc()
        print(f"Cluster error:\n{tb}")
        return JSONResponse(status_code=500, content={"error": str(e), "detail": tb})


# ── List all persons ───────────────────────────────────────────────────────
@app.get("/api/persons")
async def list_persons():
    persons = get_all_persons()
    return {"persons": persons}


# ── Get photos for a specific person ─────────────────────────────────────
@app.get("/api/persons/{person_id}/photos")
async def person_photos(person_id: int):
    filenames = get_photos_for_person(person_id)
    urls = [f"/uploads/{fn}" for fn in filenames]
    return {"photos": urls}


# ── Serve cropped face thumbnail for a person ─────────────────────────────
@app.get("/api/persons/{person_id}/thumbnail")
async def person_thumbnail(person_id: int):
    persons = get_all_persons()
    person = next((p for p in persons if p["id"] == person_id), None)
    if not person:
        return JSONResponse(status_code=404, content={"error": "Person not found"})

    img_path = os.path.join("uploads", person["thumbnail_filename"])
    if not os.path.exists(img_path):
        return JSONResponse(status_code=404, content={"error": "Thumbnail image not found"})

    box = person["thumbnail_box"]
    x, y, w, h = box.get("x", 0), box.get("y", 0), box.get("w", 100), box.get("h", 100)
    padding = int(max(w, h) * 0.2)

    img = Image.open(img_path).convert("RGB")
    iw, ih = img.size
    x1 = max(0, x - padding)
    y1 = max(0, y - padding)
    x2 = min(iw, x + w + padding)
    y2 = min(ih, y + h + padding)
    cropped = img.crop((x1, y1, x2, y2))
    cropped = cropped.resize((200, 200), Image.LANCZOS)

    buf = io.BytesIO()
    cropped.save(buf, format="JPEG", quality=85)
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/jpeg")


# ── Search by selfie ──────────────────────────────────────────────────────
@app.post("/api/search")
async def search_faces(file: UploadFile = File(...)):
    ext = file.filename.rsplit('.', 1)[-1]
    unique_name = f"{uuid.uuid4().hex}.{ext}"
    filepath = os.path.join("uploads/selfies", unique_name)
    with open(filepath, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    encodings, boxes = extract_faces(filepath)
    if not encodings:
        return JSONResponse(status_code=400, content={"error": "No face detected in the selfie."})

    query_embedding = encodings[0]

    # Try person-based lookup first (fast, DB-based)
    person_id = get_person_id_by_embedding(query_embedding)
    if person_id is not None:
        filenames = get_photos_for_person(person_id)
        return {
            "matches": [f"/uploads/{fn}" for fn in filenames],
            "person_id": person_id,
            "method": "db_person"
        }

    # Fallback: raw embedding comparison across all faces
    all_faces = get_all_faces()
    matches = compare_faces(query_embedding, all_faces)
    return {"matches": matches, "person_id": None, "method": "embedding_scan"}
