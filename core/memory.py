import json
import os
import threading


MEMORY_FILE = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "memory.json")
)
_lock = threading.Lock()
_cache: dict | None = None


def _load_from_disk() -> dict:
    """Load memory from disk, returning an empty store on failure."""
    if not os.path.exists(MEMORY_FILE):
        return {}
    try:
        with open(MEMORY_FILE, "r", encoding="utf-8") as memory_file:
            return json.load(memory_file)
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Warning: memory file is unreadable, starting fresh: {exc}")
        return {}


def _get_cache() -> dict:
    """Return the memory cache, loading from disk if not yet initialised.
    
    Must be called with _lock held.
    """
    global _cache
    if _cache is None:
        _cache = _load_from_disk()
    return _cache


def load_memory() -> dict:
    """Return a snapshot of the current memory store."""
    with _lock:
        return dict(_get_cache())


def save_memory(data: dict) -> None:
    global _cache
    _cache = data
    tmp_file = MEMORY_FILE + ".tmp"
    try:
        with open(tmp_file, "w", encoding="utf-8") as memory_file:
            json.dump(data, memory_file, indent=4, ensure_ascii=False)
        try:
            os.replace(tmp_file, MEMORY_FILE)
        except PermissionError:
            # Windows fallback when destination file is temporarily locked.
            with open(MEMORY_FILE, "w", encoding="utf-8") as memory_file:
                json.dump(data, memory_file, indent=4, ensure_ascii=False)
            try:
                os.remove(tmp_file)
            except OSError:
                pass
    except OSError as exc:
        print(f"Warning: could not save memory: {exc}")
        try:
            os.remove(tmp_file)
        except OSError:
            pass


def remember(key: str, value) -> None:
    with _lock:
        data = _get_cache()
        data[key] = value
        save_memory(data)


def recall(key: str):
    with _lock:
        return _get_cache().get(key)
