"КТ 3"
import csv
import datetime
import hashlib
import json
import pathlib
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

GENRES = ["action", "rpg", "strategy", "puzzle", "racing"]
BASE_CATALOG = "https://itch.io{genre}"

CARD_SEL = "div.game_cell"
NEXT_SEL = "a.next_page"

RAW = pathlib.Path("data/raw/html")
OUT = pathlib.Path("data/interim/games_html.csv")
MANIFEST = pathlib.Path("reports/manifest_html.json")

FIELDS = ["title", "url", "target_genre", "price", "short_text", "cover_url"]
MAX_PAGES_PER_GENRE = 10  # 10 страниц * ~36 карточек = ~360 записей на жанр
PAUSE = 1.5 

for p in (RAW, OUT.parent, MANIFEST.parent):
    p.mkdir(parents=True, exist_ok=True)

session = requests.Session()
session.headers.update({
    "User-Agent": "CourseBot/1.0 (student@example.edu)",
    "Accept-Language": "en-US,en;q=0.9",
})


def get_html(url: str) -> tuple[str | None, bool]:
    """Один раз скачивает HTML, дальше берёт из локального кеша."""
    name = hashlib.md5(url.encode("utf-8")).hexdigest()[:16] + ".html"
    path = RAW / name

    if path.exists():
        return path.read_text(encoding="utf-8"), True

    try:
        r = session.get(url, timeout=15)
    except requests.RequestException as e:
        print(f"  ошибка сети: {e}")
        return None, False

    if r.status_code == 404:
        return None, False
    r.raise_for_status()
    r.encoding = r.apparent_encoding or "utf-8"

    path.write_text(r.text, encoding="utf-8")
    time.sleep(PAUSE)
    return r.text, False


def text_of(node, selector: str, default: str | None = None) -> str | None:
    found = node.select_one(selector)
    return found.get_text(strip=True) if found else default


def attr_of(node, selector: str, attr: str, default: str | None = None) -> str | None:
    found = node.select_one(selector)
    return found.get(attr, default) if found else default


def parse_card(card, page_url: str, genre: str) -> dict:
    """Разбор одной HTML-карточки в словарь с фиксированным набором полей."""
    href = attr_of(card, "a.title.game_link", "href")
    # На itch.io обложка может быть в data-lazy_src или в src
    img_src = attr_of(card, "div.game_thumb img", "data-lazy_src") or attr_of(
        card, "div.game_thumb img", "src"
    )
    price_raw = text_of(card, "div.price_value")

    return {
        "title": text_of(card, "a.title.game_link"),
        "url": urljoin(page_url, href) if href else None,
        "target_genre": genre,
        "price": price_raw if price_raw else "Free",
        "short_text": text_of(card, "div.game_text", default=""),
        "cover_url": urljoin(page_url, img_src) if img_src else None,
    }


def main() -> None:
    rows: list[dict] = []
    seen_urls: set[str] = set()
    total_pages = 0

    for genre in GENRES:
        start_url = BASE_CATALOG.format(genre=genre)
        url: str | None = start_url
        page = 0
        print(f"\n--- Жанр: {genre} ({start_url}) ---")

        while url and page < MAX_PAGES_PER_GENRE:
            if url in seen_urls:
                print("  страница повторяется — стоп")
                break
            seen_urls.add(url)

            html, cached = get_html(url)
            if html is None:
                break

            soup = BeautifulSoup(html, "lxml")
            cards = soup.select(CARD_SEL)
            if not cards:
                print("  карточек не найдено — стоп")
                break

            parsed_batch = [parse_card(c, url, genre) for c in cards]
            valid_batch = [
                r for r in parsed_batch if r["title"] and r["url"] and r["cover_url"]
            ]
            rows.extend(valid_batch)

            page += 1
            total_pages += 1
            print(
                f"  страница {page:>2}: +{len(valid_batch):>2} карточек, всего {len(rows)}"
                f"{' (кеш)' if cached else ''}"
            )

            nxt = soup.select_one(NEXT_SEL)
            url = urljoin(url, nxt["href"]) if (nxt and nxt.get("href")) else None

    with OUT.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    MANIFEST.write_text(
        json.dumps(
            {
                "source": "https://itch.io*",
                "collected_at": datetime.datetime.now().isoformat(timespec="seconds"),
                "script": "src/parse_html.py",
                "genres": GENRES,
                "pages": total_pages,
                "records": len(rows),
                "fields": FIELDS,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print("\n=== Проверка результата КТ 3 ===")
    print("Записей всего   :", len(rows))
    print("Уникальных url  :", len({r["url"] for r in rows}))
    for field in FIELDS:
        empty = sum(1 for r in rows if not r[field])
        print(f"  {field:<13} пусто у {empty} из {len(rows)}")
    if rows:
        print("Пример записи   :", json.dumps(rows[0], ensure_ascii=False))


if __name__ == "__main__":
    main()
