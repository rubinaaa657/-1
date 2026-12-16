"КТ 4"
import csv
import hashlib
import pathlib
import re
import time
import unicodedata
from collections import Counter

import requests
from PIL import Image

SUBJECTS = ["mystery", "science_fiction", "romance", "history", "poetry"]
BASE_API = "https://openlibrary.org" + "/subjects/"
BASE_COVER = "https://" + "covers" + ".openlibrary.org/b/id/"

ROOT = pathlib.Path("data/raw/images")
INDEX = pathlib.Path("data/interim/images_index.csv")

TARGET_PER_CLASS = 60
MIN_SIDE = 100
PAUSE = 0.1

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
})


def slugify(text: str, maxlen: int = 40) -> str:
    text = unicodedata.normalize("NFKD", text or "").lower()
    return re.sub(r"[^a-zа-яё0-9]+", "-", text).strip("-")[:maxlen] or "item"


def fetch_subject_items(subject: str) -> list[dict]:
    """Получает список обложек по жанру через Open Library API."""
    url = BASE_API + subject + ".json"
    try:
        r = session.get(url, params={"limit": TARGET_PER_CLASS * 2}, timeout=15)
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        print(f"  ошибка запроса {subject}: {e}", flush=True)
        return []

    out = []
    for work in data.get("works", []):
        cover_id = work.get("cover_id")
        if not cover_id:
            continue
        out.append({
            "image_url": BASE_COVER + str(cover_id) + "-M.jpg",
            "title": (work.get("title") or "").strip(),
            "label": subject,
        })
        if len(out) >= TARGET_PER_CLASS:
            break
    return out


def download(it: dict, n: int) -> pathlib.Path | None:
    """Скачивает одно изображение с коротким таймаутом."""
    label = slugify(it["label"])
    try:
        r = session.get(it["image_url"], timeout=5)
    except requests.RequestException as e:
        print(f"  пропуск (сеть): {type(e).__name__}", flush=True)
        return None

    if r.status_code != 200:
        return None

    ctype = r.headers.get("Content-Type", "")
    if not ctype.startswith("image/"):
        return None

    path = ROOT / label / f"{n:04d}_{slugify(it['title'])}.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.content)

    time.sleep(PAUSE)
    return path


def clean() -> Counter:
    """Дедупликация по SHA-1 и отбраковка битых/мелких (< 100 px) файлов."""
    seen: dict[str, pathlib.Path] = {}
    removed: Counter = Counter({"дубликат": 0, "битый": 0, "мелкий": 0})

    for path in sorted(ROOT.rglob("*.*")):
        if not path.is_file():
            continue
        h = hashlib.sha1(path.read_bytes()).hexdigest()
        if h in seen:
            path.unlink()
            removed["дубликат"] += 1
            continue
        seen[h] = path

        try:
            with Image.open(path) as im:
                im.verify()
            with Image.open(path) as im:
                w, hgt = im.size
        except Exception:
            path.unlink()
            removed["битый"] += 1
            continue

        if min(w, hgt) < MIN_SIDE:
            path.unlink()
            removed["мелкий"] += 1

    return removed


def main() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)

    items: list[dict] = []
    for subj in SUBJECTS:
        extracted = fetch_subject_items(subj)
        items.extend(extracted)
        print(f"Жанр {subj:<16}: найдено {len(extracted)} ссылок (всего {len(items)})", flush=True)

    print("\n--- Скачивание изображений ---", flush=True)
    counters: Counter = Counter()
    rows: list[dict] = []

    for i, it in enumerate(items, 1):
        counters[it["label"]] += 1
        path = download(it, counters[it["label"]])
        if path:
            rows.append({
                "file": path.relative_to("data/raw").as_posix(),
                "label": slugify(it["label"]),
                "title": it["title"],
                "source_url": it["image_url"],
            })
        if i % 10 == 0:
            print(f"  обработано {i}/{len(items)}, скачано: {len(rows)}", flush=True)

    print("\n--- Очистка и дедупликация ---", flush=True)
    removed_stats = dict(clean())
    print("удалено:", removed_stats, flush=True)

    alive = {p.relative_to("data/raw").as_posix() for p in ROOT.rglob("*.*") if p.is_file()}
    rows = [r for r in rows if r["file"] in alive]

    INDEX.parent.mkdir(parents=True, exist_ok=True)
    with INDEX.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["file", "label", "title", "source_url"])
        w.writeheader()
        w.writerows(rows)

    dist = Counter(p.parent.name for p in ROOT.rglob("*.*") if p.is_file())
    total = sum(dist.values())
    print(f"\n=== Итого файлов: {total} ===", flush=True)
    for label, n in dist.most_common():
        pct = (n / total * 100) if total else 0
        print(f"  {label:<20} {n:>5} ({pct:.1f}%)", flush=True)


if __name__ == "__main__":
    main()
