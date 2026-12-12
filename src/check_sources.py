"""Проверка robots.txt для списка источников. КТ 1."""
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
import requests

UA = "CourseBot/1.0 (student@example.edu)"

URLS = [
    "http://books.toscrape.com/catalogue/page−1.html",
    "https://example.com/api/v1/items",
]

def check(url: str) -> None:
    parts = urlparse(url)
    robots = f"{parts.scheme}://{parts.netloc}/robots.txt"
    
    print("=" *60)
    print("URL :", url)
    print("robots :", robots)
    
    try:
        resp = requests.get(robots, timeout=10, headers={"User−Agent": UA})
        print("статус :", resp.status_code)
        if resp.status_code == 200:
            body = resp.text.strip()
            print("содержимое:", body[:300] if body else "пусто<>")
        elif resp.status_code == 404:
            print("содержимое: файла нет — ограничений не заявлено")
        else:
            print("содержимое: недоступен — считаем, что сбор запрещён")
    except requests.RequestException as e: 
        print("ошибка :", e)
        return
    rp = RobotFileParser()
    rp.set_url(robots)
    try:
        rp.read()
    except Exception as e:
        print("разбор : не удалось:", e)
        return

    print("can_fetch:", rp.can_fetch(UA, url))
    
if __name__ == "__main__":
    for u in URLS:
        check(u) 