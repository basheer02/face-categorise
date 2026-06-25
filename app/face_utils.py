from deepface import DeepFace
import numpy as np

MODEL_NAME = "Facenet"
DETECTOR = "retinaface"
CLUSTER_THRESHOLD = 0.45     # cosine distance — same person threshold
MIN_FACE_SIZE = 40            # absolute minimum face width/height in pixels
MIN_EYE_DISTANCE_RATIO = 0.15 # eye separation / face_width — filters profile/side views


def is_usable_face(box: dict) -> bool:
    """
    Returns True if the face is usable for recognition:
    - Large enough (>= MIN_FACE_SIZE)
    - Roughly frontal — eyes are separated horizontally, not a side-profile

    RetinaFace gives landmarks: left_eye, right_eye, nose, mouth_left, mouth_right.
    For a frontal face: eyes are well separated horizontally (> 15% of face width).
    For a side/profile face: both eyes cluster on one side — ratio drops below ~10%.
    """
    w = box.get("w", 0)
    h = box.get("h", 0)

    # 1. Minimum size
    if w < MIN_FACE_SIZE or h < MIN_FACE_SIZE:
        return False

    # 2. Landmark check — needs RetinaFace output
    left_eye  = box.get("left_eye")
    right_eye = box.get("right_eye")
    if not left_eye or not right_eye or w == 0:
        return True  # no landmarks available, accept it

    eye_x_dist = abs(left_eye[0] - right_eye[0])
    ratio = eye_x_dist / w

    if ratio < MIN_EYE_DISTANCE_RATIO:
        print(f"  [filter] Side/profile face rejected — eye ratio={ratio:.2f} (box {w}x{h})")
        return False

    return True


def extract_faces(image_path: str):
    """
    Given an image path, return a list of embeddings and a list of bounding boxes.
    Uses retinaface for robust multi-face detection in group/event photos.
    """
    try:
        results = DeepFace.represent(
            img_path=image_path,
            model_name=MODEL_NAME,
            enforce_detection=False,
            detector_backend=DETECTOR
        )
        encodings = []
        boxes = []
        for face in results:
            box = face["facial_area"]
            if not is_usable_face(box):
                continue
            encodings.append(np.array(face["embedding"]))
            boxes.append(box)
        return encodings, boxes
    except Exception as e:
        print(f"Error processing {image_path}: {e}")
        return [], []


def _cosine_distance(a: np.ndarray, b: np.ndarray) -> float:
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    if norm_a == 0 or norm_b == 0:
        return 1.0
    return 1 - float(np.dot(a, b) / (norm_a * norm_b))


def cluster_unassigned_faces(unassigned_faces: list, existing_persons: list) -> list:
    """
    Greedy single-link clustering.
    Returns a list of dicts: {face_id, person_id (int or None=new), thumbnail_filename, thumbnail_box}
    'existing_persons' is the output of get_all_persons_with_centroids().
    
    Returns: list of assignments [{face_id, person_id, is_new, thumbnail_filename, thumbnail_box}]
    """
    # Build mutable centroid store from existing persons
    # {person_id: [list of embeddings]}
    centroid_store: dict[int, list] = {}
    for p in existing_persons:
        if p["centroid"] is not None:
            centroid_store[p["id"]] = [p["centroid"]]  # seed with current centroid

    # Track new clusters formed during this run: {local_key -> [embeddings, thumbnail_info]}
    # We'll use negative keys to differentiate new from existing
    new_clusters: dict[int, dict] = {}  # local_key -> {embeddings, thumbnail_filename, thumbnail_box}
    next_new_key = -1

    assignments = []

    for face in unassigned_faces:
        emb = face["embedding"]
        best_pid = None
        best_dist = float("inf")

        # Check against existing DB persons
        for pid, embs in centroid_store.items():
            centroid = np.mean(embs, axis=0)
            d = _cosine_distance(emb, centroid)
            if d < CLUSTER_THRESHOLD and d < best_dist:
                best_dist = d
                best_pid = ("existing", pid)

        # Check against new clusters formed in this batch
        for local_key, info in new_clusters.items():
            centroid = np.mean(info["embeddings"], axis=0)
            d = _cosine_distance(emb, centroid)
            if d < CLUSTER_THRESHOLD and d < best_dist:
                best_dist = d
                best_pid = ("new", local_key)

        if best_pid is None:
            # Create a brand new cluster — this face is the current best thumbnail
            new_clusters[next_new_key] = {
                "embeddings": [emb],
                "thumbnail_filename": face["filename"],
                "thumbnail_box": face["box"],
                "thumbnail_area": face["box"].get("w", 0) * face["box"].get("h", 0)
            }
            assignments.append({
                "face_id": face["face_id"],
                "cluster_type": "new",
                "cluster_key": next_new_key,
                "thumbnail_filename": face["filename"],
                "thumbnail_box": face["box"]
            })
            next_new_key -= 1
        elif best_pid[0] == "existing":
            pid = best_pid[1]
            centroid_store[pid].append(emb)
            assignments.append({
                "face_id": face["face_id"],
                "cluster_type": "existing",
                "cluster_key": pid,
            })
        else:
            local_key = best_pid[1]
            new_clusters[local_key]["embeddings"].append(emb)
            # Update thumbnail if this face is larger (clearer) than the current one
            face_area = face["box"].get("w", 0) * face["box"].get("h", 0)
            if face_area > new_clusters[local_key].get("thumbnail_area", 0):
                new_clusters[local_key]["thumbnail_filename"] = face["filename"]
                new_clusters[local_key]["thumbnail_box"]      = face["box"]
                new_clusters[local_key]["thumbnail_area"]     = face_area
            assignments.append({
                "face_id": face["face_id"],
                "cluster_type": "new",
                "cluster_key": local_key,
                "thumbnail_filename": new_clusters[local_key]["thumbnail_filename"],
                "thumbnail_box": new_clusters[local_key]["thumbnail_box"]
            })

    return assignments, new_clusters


def compare_faces(query_embedding: np.ndarray, database_faces: list, threshold: float = 0.4):
    """Legacy embedding comparison — used as fallback if no person matched."""
    matched = set()
    for face in database_faces:
        d = _cosine_distance(query_embedding, face["embedding"])
        if d < threshold:
            matched.add(face["filename"])
    return list(matched)
