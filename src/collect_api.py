"""КТ 2. Сбор данных через публичный REST API (RAWG) с пагинацией."""
import datetime
import json
import os
import pathlib
import time
import requests
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "https://rawg.io"
UA = "CourseBot/1.0 (student@example.edu)"
GENRES = ["action", "rpg", "strategy", "puzzle", "racing"]

RAW = pathlib.Path("data/raw/api")
OUT = pathlib.Path("data/interim/games_api.json")
MANIFEST = pathlib.Path("reports/manifest_api.json")

MAX_PAGES_PER_GENRE = 8  # 8 страниц * 40 игр = 320 записей на жанр (с запасом)
PAGE_SIZE = 40
PAUSE = 1.0
RETRYABLE = {429, 500, 502, 503, 504}

for p in (RAW, OUT.parent, MANIFEST.parent):
    p.mkdir(parents=True, exist_ok=True)

API_KEY = os.environ.get("RAWG_API_KEY")
if not API_KEY:
    raise RuntimeError("Не найден RAWG_API_KEY в файле .env")

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept": "application/json"})


def get_json(url: str, params: dict | None = None, tries: int = 4, pause: float = 1.0) -> dict | None:
    """GET-запрос с повторами, обработкой 429 и диагностикой."""
    for attempt in range(1, tries + 1):
        try:
            r = session.get(url, params=params, timeout=15)
        except requests.RequestException as e:
            wait = pause * 2 ** (attempt - 1)
            print(f"  сеть: {e}; повтор через {wait:.0f} с")
            time.sleep(wait)
            continue

        if r.status_code == 200:
            try:
                return r.json()
            except ValueError:
                print("  ответ не JSON:", r.text[:200])
                return None

        if r.status_code in RETRYABLE:
            wait = float(r.headers.get("Retry-After", pause * 2 ** (attempt - 1)))
            print(f"  код {r.status_code}; повтор через {wait:.0f} с")
            time.sleep(wait)
            continue

        print(f"  код {r.status_code}, прекращаем: {r.text[:150]}")
        return None
    return None


def flatten(item: dict, target_genre: str) -> dict:
    """Превращает вложенный JSON игры в плоскую запись одинаковой структуры."""
    genres_list = [g.get("slug", "") for g in (item.get("genres") or []) if g.get("slug")]
    released = (item.get("released") or "").strip()
    year = int(released[:4]) if len(released) >= 4 and released[:4].isdigit() else None

    return {
        "id": item.get("id"),
        "title": (item.get("name") or "").strip(),
        "target_genre": target_genre,
        "all_genres": ", ".join(genres_list[:5]),
        "year": year,
        "rating": item.get("rating"),
        "cover_url": (item.get("background_image") or "").strip(),
    }


def main() -> None:
    rows = []
    total_pages_fetched = 0

    for genre in GENRES:
        print(f"\n--- Жанр: {genre} ---")
        page, seen_first = 1, None

        while page <= MAX_PAGES_PER_GENRE:
            cached = RAW / f"{genre}_page_{page:04d}.json"
            if cached.exists():
                data = json.loads(cached.read_text(encoding="utf-8"))
            else:
                params = {
                    "key": API_KEY,
                    "genres": genre,
                    "page": page,
                    "page_size": PAGE_SIZE,
                }
                data = get_json(BASE_URL, params=params)
                if data is None:
                    break
                cached.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                time.sleep(PAUSE)

            batch = data.get("results", [])
            if not batch:
                break

            first_id = batch[0].get("id")
            if first_id is not None and first_id == seen_first:
                print("  страница повторяется — останавливаемся")
                break
            seen_first = first_id

            valid_items = []
            for it in batch:
                it_genres = it.get("genres") or []
                primary_slug = it_genres[0].get("slug") if it_genres else None
                if primary_slug == genre and it.get("background_image"):
                    valid_items.append(flatten(it, genre))

            rows.extend(valid_items)
            total_pages_fetched += 1
            print(f"  страница {page:>2}: +{len(valid_items):>2} подходящих (всего {len(rows)})")

            if data.get("next") is None:
                break
            page += 1

    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    MANIFEST.write_text(
        json.dumps(
            {
                "source": BASE_URL,
                "collected_at": datetime.datetime.now().isoformat(timespec="seconds"),
                "script": "src/collect_api.py",
                "genres": GENRES,
                "pages": total_pages_fetched,
                "records": len(rows),
                "fields": list(rows[0].keys()) if rows else [],
                "rate_limit": "20 000 запросов в месяц по документации, пауза 1.0 с",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print("\n=== Мини-проверка результата ===")
    print("Всего записей :", len(rows))
    print("Уникальных id :", len({r["id"] for r in rows}))
    if rows:
        for field in rows[0]:
            empty = sum(1 for r in rows if r[field] in (None, "", []))
            print(f"  {field:<13} пусто у {empty} из {len(rows)}")


if __name__ == "__main__":
    main()
