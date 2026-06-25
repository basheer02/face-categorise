import sqlite3
import os
import json
import numpy as np

DB_PATH = "data.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT UNIQUE NOT NULL
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS persons (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thumbnail_filename TEXT NOT NULL,
            thumbnail_box TEXT NOT NULL,
            label TEXT DEFAULT ''
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS faces (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            photo_id INTEGER NOT NULL,
            embedding TEXT NOT NULL,
            box TEXT NOT NULL,
            person_id INTEGER,
            FOREIGN KEY(photo_id) REFERENCES photos(id),
            FOREIGN KEY(person_id) REFERENCES persons(id)
        )
    ''')

    # ── Migration: add person_id to existing faces tables ──────────────────
    cursor.execute("PRAGMA table_info(faces)")
    columns = [row[1] for row in cursor.fetchall()]
    if "person_id" not in columns:
        cursor.execute("ALTER TABLE faces ADD COLUMN person_id INTEGER REFERENCES persons(id)")

    conn.commit()
    conn.close()

def save_photo(filename: str) -> int:
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM photos WHERE filename = ?", (filename,))
    row = cursor.fetchone()
    if row:
        photo_id = row[0]
    else:
        cursor.execute("INSERT INTO photos (filename) VALUES (?)", (filename,))
        photo_id = cursor.lastrowid
        conn.commit()
    conn.close()
    return photo_id

def save_faces(photo_id: int, encodings: list, boxes: list):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    for enc, box in zip(encodings, boxes):
        enc_str = json.dumps(enc.tolist() if isinstance(enc, np.ndarray) else enc)
        box_str = json.dumps(box)
        cursor.execute(
            "INSERT INTO faces (photo_id, embedding, box) VALUES (?, ?, ?)",
            (photo_id, enc_str, box_str)
        )
    conn.commit()
    conn.close()

def get_all_faces():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT p.filename, f.embedding, f.box
        FROM faces f
        JOIN photos p ON f.photo_id = p.id
    ''')
    rows = cursor.fetchall()
    conn.close()
    results = []
    for filename, emb_str, box_str in rows:
        results.append({
            "filename": filename,
            "embedding": np.array(json.loads(emb_str)),
            "box": json.loads(box_str)
        })
    return results

def get_unassigned_faces():
    """Return all faces not yet assigned to a person."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT f.id, p.filename, f.embedding, f.box
        FROM faces f
        JOIN photos p ON f.photo_id = p.id
        WHERE f.person_id IS NULL
    ''')
    rows = cursor.fetchall()
    conn.close()
    return [
        {
            "face_id": row[0],
            "filename": row[1],
            "embedding": np.array(json.loads(row[2])),
            "box": json.loads(row[3])
        }
        for row in rows
    ]

def get_all_persons_with_centroids():
    """Return all persons with their average embedding (centroid)."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT id, thumbnail_filename, thumbnail_box, label FROM persons")
    persons = cursor.fetchall()
    result = []
    for pid, thumb_fn, thumb_box, label in persons:
        cursor.execute("SELECT embedding FROM faces WHERE person_id = ?", (pid,))
        face_rows = cursor.fetchall()
        embeddings = [np.array(json.loads(r[0])) for r in face_rows]
        if embeddings:
            centroid = np.mean(embeddings, axis=0)
        else:
            centroid = None
        result.append({
            "id": pid,
            "thumbnail_filename": thumb_fn,
            "thumbnail_box": json.loads(thumb_box),
            "label": label,
            "centroid": centroid
        })
    conn.close()
    return result

def create_person(thumbnail_filename: str, thumbnail_box: dict) -> int:
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    # Count existing persons to assign a label
    cursor.execute("SELECT COUNT(*) FROM persons")
    count = cursor.fetchone()[0]
    label = f"Person {count + 1}"
    cursor.execute(
        "INSERT INTO persons (thumbnail_filename, thumbnail_box, label) VALUES (?, ?, ?)",
        (thumbnail_filename, json.dumps(thumbnail_box), label)
    )
    person_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return person_id

def assign_face_to_person(face_id: int, person_id: int):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE faces SET person_id = ? WHERE id = ?", (person_id, face_id))
    conn.commit()
    conn.close()

def get_all_persons():
    """Return all persons for UI listing."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT id, thumbnail_filename, thumbnail_box, label FROM persons ORDER BY id")
    rows = cursor.fetchall()
    conn.close()
    return [
        {
            "id": r[0],
            "thumbnail_filename": r[1],
            "thumbnail_box": json.loads(r[2]),
            "label": r[3]
        }
        for r in rows
    ]

def get_photos_for_person(person_id: int) -> list:
    """Return unique photo filenames for a given person_id."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT DISTINCT p.filename
        FROM faces f
        JOIN photos p ON f.photo_id = p.id
        WHERE f.person_id = ?
    ''', (person_id,))
    rows = cursor.fetchall()
    conn.close()
    return [r[0] for r in rows]

def get_person_id_by_embedding(query_embedding: np.ndarray, threshold: float = 0.4) -> int | None:
    """Find the best matching person_id from DB using centroids."""
    persons = get_all_persons_with_centroids()
    best_person_id = None
    best_distance = float('inf')
    for person in persons:
        if person["centroid"] is None:
            continue
        a = query_embedding
        b = person["centroid"]
        cos_sim = np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))
        distance = 1 - cos_sim
        if distance < threshold and distance < best_distance:
            best_distance = distance
            best_person_id = person["id"]
    return best_person_id
