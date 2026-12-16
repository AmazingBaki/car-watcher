import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
SEEN_PATH = BASE_DIR / "seen_cars.json"
LOG_PATH = BASE_DIR / "watcher.log"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8",
}

LALAFO_BRAND_SLUGS = {
    "toyota": "toyota",
    "honda": "honda",
    "nissan": "nissan",
    "mazda": "mazda",
    "mitsubishi": "mitsubishi",
    "subaru": "subaru",
    "suzuki": "suzuki",
    "daihatsu": "daihatsu",
}


def log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def fetch_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


DEFAULT_CONFIG = {
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "price_from": 200000,
    "price_to": 260000,
    "year_from": 2000,
    "makes": [
        "Toyota",
        "Honda",
        "Nissan",
        "Mazda",
        "Mitsubishi",
        "Subaru",
        "Suzuki",
        "Daihatsu",
    ],
    "check_mashina": True,
    "check_lalafo": True,
    "interval_minutes": 30,
    "max_initial_notifications": 10,
    "min_price_drop_kgs": 5000,
    "paused": False,
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    if os.environ.get("TELEGRAM_BOT_TOKEN"):
        cfg["telegram_bot_token"] = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    if os.environ.get("TELEGRAM_CHAT_ID"):
        cfg["telegram_chat_id"] = os.environ["TELEGRAM_CHAT_ID"].strip()
    if os.environ.get("PRICE_FROM", "").isdigit() and not CONFIG_PATH.exists():
        cfg["price_from"] = int(os.environ["PRICE_FROM"])
    if os.environ.get("PRICE_TO", "").isdigit() and not CONFIG_PATH.exists():
        cfg["price_to"] = int(os.environ["PRICE_TO"])
    if os.environ.get("YEAR_FROM", "").isdigit() and not CONFIG_PATH.exists():
        cfg["year_from"] = int(os.environ["YEAR_FROM"])
    if os.environ.get("INTERVAL_MINUTES", "").isdigit() and not CONFIG_PATH.exists():
        cfg["interval_minutes"] = int(os.environ["INTERVAL_MINUTES"])
    return cfg


def save_config(cfg: dict) -> None:
    tmp = CONFIG_PATH.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


def load_seen() -> dict:
    if not SEEN_PATH.exists():
        return {}
    try:
        with open(SEEN_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_seen(seen: dict) -> None:
    tmp = SEEN_PATH.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(seen, f, ensure_ascii=False, indent=2)
    os.replace(tmp, SEEN_PATH)


def extract_attr(attrs: list, slug: str) -> str:
    for a in attrs or []:
        if a.get("slug") == slug:
            if a.get("value_text"):
                return str(a["value_text"])
            if a.get("value_number") is not None:
                return str(a["value_number"])
            vj = a.get("value_json")
            if isinstance(vj, dict) and vj.get("name"):
                return str(vj["name"])
    return ""


def fetch_mashina(cfg: dict) -> list[dict]:
    makes = cfg.get("makes", [])
    price_from = cfg.get("price_from", 200000)
    price_to = cfg.get("price_to", 260000)
    year_from = cfg.get("year_from", 2000)

    results = []
    seen_ids = set()

    # Mashina.kg allows up to 5 makes per query in `groups`
    for i in range(0, len(makes), 5):
        chunk = makes[i : i + 5]
        groups = [{"attributes": {"make": {"in": m}}} for m in chunk]
        params = urllib.parse.urlencode(
            {
                "category_id": 1,
                "price__gte": price_from,
                "price__lte": price_to,
                "currency": "KGS",
                "year__gte": year_from,
                "groups": json.dumps(groups, separators=(",", ":")),
                "page": 1,
            }
        )
        url = f"https://mashina.kg/catalog/passenger?{params}"
        try:
            page_html = fetch_text(url)
        except Exception as e:
            log(f"Mashina.kg fetch error ({chunk}): {e}")
            continue

        items = []
        for s in re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', page_html, re.S):
            if '"items":[{"id":' in s.replace('\\"', '"'):
                try:
                    raw = json.loads('"' + s + '"')
                    start = raw.find('{"state":')
                    if start != -1:
                        obj, _ = json.JSONDecoder().raw_decode(raw, start)
                        queries = obj.get("state", {}).get("queries", [])
                        for q in queries:
                            data = q.get("state", {}).get("data", {})
                            if isinstance(data, dict) and isinstance(data.get("items"), list):
                                items = data["items"]
                                break
                except Exception as e:
                    log(f"Mashina.kg parse error: {e}")
                if items:
                    break

        for it in items:
            ad_id = str(it.get("id", ""))
            if not ad_id or ad_id in seen_ids:
                continue
            seen_ids.add(ad_id)

            attrs = it.get("attributes", [])
            year_str = extract_attr(attrs, "year")
            try:
                year_val = int(year_str) if year_str else 0
            except ValueError:
                year_val = 0
            if year_val and year_val < year_from:
                continue

            kgs_price = None
            usd_price = None
            for p in it.get("prices", []):
                if p.get("currency") == "KGS":
                    kgs_price = p.get("amount")
                elif p.get("currency") == "USD":
                    usd_price = p.get("amount")

            if kgs_price is not None and not (price_from <= kgs_price <= price_to):
                continue

            gearbox = extract_attr(attrs, "gearbox")
            steering = extract_attr(attrs, "steering_wheel")
            body = extract_attr(attrs, "body_type")
            city = extract_attr(attrs, "city")
            mileage = extract_attr(attrs, "mileage")

            mileage_str = mileage if (not mileage or any(u in mileage.lower() for u in ("км", "km", "мил"))) else f"{mileage} км"
            specs = [x for x in [gearbox, body, f"руль: {steering}" if steering else "", mileage_str] if x]
            slug = it.get("slug", "")
            desc = (it.get("description") or "").strip().replace("\n", " ")
            if len(desc) > 140:
                desc = desc[:137] + "..."

            title = it.get("title", "Авто")
            if not matches_makes(title, makes):
                continue

            results.append(
                {
                    "key": f"mashina:{ad_id}",
                    "source": "Mashina.kg",
                    "title": title,
                    "year": year_str,
                    "price_kgs": kgs_price,
                    "price_usd": usd_price,
                    "city": city,
                    "specs": ", ".join(specs),
                    "description": desc,
                    "url": f"https://mashina.kg/details/{slug}" if slug else url,
                }
            )
        time.sleep(0.6)

    return results


def matches_makes(title: str, makes: list[str]) -> bool:
    if not makes:
        return True
    t = (title or "").lower()
    return any(re.search(r"\b" + re.escape(m.lower()) + r"\b", t) for m in makes)


def extract_year_from_text(text: str) -> int:
    m = re.search(r"\b(19[89]\d|20[0-2]\d)\b", text or "")
    return int(m.group(1)) if m else 0


def fetch_lalafo(cfg: dict) -> list[dict]:
    makes = cfg.get("makes", [])
    price_from = cfg.get("price_from", 200000)
    price_to = cfg.get("price_to", 260000)
    year_from = cfg.get("year_from", 2000)

    results = []
    seen_ids = set()

    for make in makes:
        slug = LALAFO_BRAND_SLUGS.get(make.lower())
        if not slug:
            continue
        url = (
            f"https://lalafo.kg/kyrgyzstan/avtomobili-s-probegom/prodazha-avtomobiley/{slug}"
            f"?price[from]={price_from}&price[to]={price_to}&currency=KGS"
        )
        try:
            page_html = fetch_text(url)
        except Exception as e:
            log(f"Lalafo fetch error ({make}): {e}")
            continue

        m = re.search(
            r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
            page_html,
            re.S,
        )
        if not m:
            continue

        try:
            data = json.loads(m.group(1))
            queries = data["props"]["pageProps"]["dehydratedState"]["queries"]
        except Exception as e:
            log(f"Lalafo parse error ({make}): {e}")
            continue

        items = []
        for q in queries:
            qd = q.get("state", {}).get("data")
            if isinstance(qd, dict) and "pages" in qd:
                pages = qd.get("pages") or []
                if pages and isinstance(pages[0], dict) and isinstance(pages[0].get("items"), list):
                    items = pages[0]["items"]
                    break

        for it in items:
            ad_id = str(it.get("id", ""))
            if not ad_id or ad_id in seen_ids:
                continue
            seen_ids.add(ad_id)

            currency = it.get("currency", "KGS")
            price = it.get("price")
            if currency != "KGS" or price is None:
                continue
            if not (price_from <= price <= price_to):
                continue

            title = it.get("title", "")
            if not matches_makes(title, makes):
                continue
            year_val = extract_year_from_text(title)
            if year_val and year_val < year_from:
                continue

            ad_url = it.get("url", "")
            if ad_url.startswith("/"):
                ad_url = "https://lalafo.kg" + ad_url

            results.append(
                {
                    "key": f"lalafo:{ad_id}",
                    "source": "Lalafo",
                    "title": title,
                    "year": str(year_val) if year_val else "",
                    "price_kgs": int(price),
                    "price_usd": None,
                    "city": it.get("city", ""),
                    "specs": "",
                    "description": "",
                    "url": ad_url or url,
                }
            )
        time.sleep(0.6)

    return results


def format_message(car: dict, old_price_kgs: int | None = None) -> str:
    price_str = f"{car['price_kgs']:,}".replace(",", " ") + " сом" if car.get("price_kgs") else "Цена не указана"
    if car.get("price_usd"):
        price_str += f" ({car['price_usd']:,} $)".replace(",", " ")

    title = html.escape(car["title"])
    year_part = f" ({html.escape(car['year'])})" if car.get("year") and car["year"] not in car["title"] else ""

    lines = []
    if old_price_kgs and car.get("price_kgs") and old_price_kgs > car["price_kgs"]:
        drop = old_price_kgs - car["price_kgs"]
        drop_str = f"{drop:,}".replace(",", " ")
        old_str = f"{old_price_kgs:,}".replace(",", " ") + " сом"
        lines.append(f"📉 <b>ЦЕНА СНИЖЕНА на {drop_str} сом!</b>")
        lines.append(f"🚗 <b>{title}{year_part}</b>")
        lines.append(f"💰 <s>{html.escape(old_str)}</s> → <b>{html.escape(price_str)}</b>  |  🌐 {html.escape(car['source'])}")
    else:
        lines.append(f"🚗 <b>{title}{year_part}</b>")
        lines.append(f"💰 <b>{html.escape(price_str)}</b>  |  🌐 {html.escape(car['source'])}")

    if car.get("city"):
        lines.append(f"📍 {html.escape(car['city'])}")
    if car.get("specs"):
        lines.append(f"⚙️ {html.escape(car['specs'])}")
    if car.get("description"):
        lines.append(f"💬 {html.escape(car['description'])}")
    lines.append(f"🔗 <a href=\"{html.escape(car['url'])}\">Открыть объявление</a>")
    return "\n".join(lines)


def send_telegram(token: str, chat_id: str, text: str) -> bool:
    api_url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": "false",
        }
    ).encode("utf-8")
    req = urllib.request.Request(api_url, data=payload, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status == 200
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        log(f"Telegram HTTP error {e.code}: {body}")
        return False
    except Exception as e:
        log(f"Telegram send error: {e}")
        return False


def run_check(dry_run: bool = False, force: bool = False) -> dict:
    cfg = load_config()
    if cfg.get("paused", False) and not force:
        log("Мониторинг на паузе — проверка пропущена.")
        return {"scanned": 0, "new": 0, "sent": 0, "drops": 0, "sent_drops": 0, "paused": True}

    seen = load_seen()
    is_first_run = len(seen) == 0
    min_drop = max(1, int(cfg.get("min_price_drop_kgs", 5000)))

    all_cars = []
    if cfg.get("check_mashina", True):
        m_cars = fetch_mashina(cfg)
        log(f"Mashina.kg: получено {len(m_cars)} объявлений")
        all_cars.extend(m_cars)

    if cfg.get("check_lalafo", True):
        l_cars = fetch_lalafo(cfg)
        log(f"Lalafo: получено {len(l_cars)} объявлений")
        all_cars.extend(l_cars)

    new_cars = []
    price_drops = []
    seen_dirty = False

    for c in all_cars:
        key = c["key"]
        if key not in seen:
            new_cars.append(c)
        else:
            old_price = seen[key].get("price_kgs")
            new_price = c.get("price_kgs")
            if isinstance(old_price, (int, float)) and isinstance(new_price, (int, float)):
                old_price = int(old_price)
                new_price = int(new_price)
                if old_price - new_price >= min_drop:
                    price_drops.append((c, old_price))
                elif new_price > old_price:
                    seen[key]["price_kgs"] = new_price
                    seen_dirty = True

    log(f"Новых объявлений: {len(new_cars)}, снижений цены: {len(price_drops)} (первый запуск: {is_first_run})")

    if not new_cars and not price_drops:
        if seen_dirty and not dry_run:
            save_seen(seen)
        return {"scanned": len(all_cars), "new": 0, "sent": 0, "drops": 0, "sent_drops": 0, "paused": False}

    token = (cfg.get("telegram_bot_token") or "").strip()
    chat_id = str(cfg.get("telegram_chat_id") or "").strip()

    to_send = new_cars
    if is_first_run:
        limit = int(cfg.get("max_initial_notifications", 10))
        to_send = new_cars[:limit]

    now_iso = datetime.now().isoformat(timespec="seconds")

    if dry_run:
        for c, old_p in price_drops:
            print("-" * 50)
            print(f"[СНИЖЕНИЕ -{old_p - c['price_kgs']} сом] [{c['source']}] {c['title']} — {old_p} -> {c['price_kgs']} сом | {c['city']}")
            print(f"  {c['url']}")
        for c in to_send:
            print("-" * 50)
            print(f"[{c['source']}] {c['title']} ({c['year']}) — {c['price_kgs']} сом | {c['city']}")
            if c["specs"]:
                print(f"  {c['specs']}")
            print(f"  {c['url']}")
        return {"scanned": len(all_cars), "new": len(new_cars), "sent": 0, "drops": len(price_drops), "sent_drops": 0, "paused": False}

    if not token or not chat_id:
        log("ОШИБКА: Не заполнены telegram_bot_token или telegram_chat_id в config.json. Запустите setup_telegram.py.")
        return {"scanned": len(all_cars), "new": len(new_cars), "sent": 0, "drops": len(price_drops), "sent_drops": 0, "paused": False}

    sent_drops = 0
    for c, old_p in price_drops:
        if send_telegram(token, chat_id, format_message(c, old_price_kgs=old_p)):
            sent_drops += 1
            seen[c["key"]]["price_kgs"] = c["price_kgs"]
            seen[c["key"]]["last_drop"] = now_iso
            seen_dirty = True
            time.sleep(0.4)

    sent_count = 0
    for c in to_send:
        if send_telegram(token, chat_id, format_message(c)):
            sent_count += 1
            time.sleep(0.4)

    for c in new_cars:
        seen[c["key"]] = {
            "title": c["title"],
            "price_kgs": c["price_kgs"],
            "first_seen": now_iso,
        }
        seen_dirty = True

    if seen_dirty:
        save_seen(seen)
    log(f"Отправлено в Telegram: новых {sent_count}, снижений цены {sent_drops} (в базе: {len(seen)})")
    return {
        "scanned": len(all_cars),
        "new": len(new_cars),
        "sent": sent_count,
        "drops": len(price_drops),
        "sent_drops": sent_drops,
        "paused": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Мониторинг авто на Mashina.kg и Lalafo с уведомлениями в Telegram")
    parser.add_argument("--once", action="store_true", help="Выполнить одну проверку и выйти")
    parser.add_argument("--loop", action="store_true", help="Работать в цикле каждые N минут")
    parser.add_argument("--dry-run", action="store_true", help="Показать найденные авто в консоли без отправки в Telegram")
    args = parser.parse_args()

    if args.loop and not args.once:
        cfg = load_config()
        interval = max(1, int(cfg.get("interval_minutes", 30)))
        log(f"Запуск мониторинга в цикле (интервал: {interval} мин)...")
        while True:
            try:
                run_check(dry_run=args.dry_run)
            except Exception as e:
                log(f"Неожиданная ошибка проверки: {e}")
            time.sleep(interval * 60)
    else:
        run_check(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
