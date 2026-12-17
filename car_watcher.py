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


def fetch_text(url: str, timeout: int = 25) -> str:
    last_err = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="ignore")
        except Exception as e:
            last_err = e
            if attempt == 0:
                time.sleep(1.5)
    raise last_err


LALAFO_API_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ru-RU,ru;q=0.9",
    "device": "pc",
    "language": "ru_RU",
    "country-id": "12",
}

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
    "check_house": True,
    "check_lalafo": True,
    "house_mode": "rent",
    "house_rent_from": 15000,
    "house_rent_to": 35000,
    "house_buy_from": 20000,
    "house_buy_to": 55000,
    "interval_minutes": 30,
    "max_initial_notifications": 10,
    "max_per_watch_batch": 3,
    "min_price_drop_kgs": 5000,
    "watches": [
        {"query": "iPhone", "price_from": 15000, "price_to": 50000, "currency": "KGS", "icon": "📱", "min_drop": 2000},
        {"query": "ноутбук", "price_from": 15000, "price_to": 50000, "currency": "KGS", "icon": "💻", "min_drop": 3000},
        {"query": "PS5", "price_from": 20000, "price_to": 55000, "currency": "KGS", "icon": "🎮", "min_drop": 2000},
        {
            "query": "Квартиры (аренда)",
            "category_id": 2043,
            "category_path": "/kyrgyzstan/kvartiry/arenda-kvartir/dolgosrochnaya-arenda-kvartir",
            "price_from": 15000,
            "price_to": 35000,
            "currency": "KGS",
            "icon": "🏠",
            "min_drop": 2000,
        },
    ],
    "paused": False,
}

WATCH_SPAM_WORDS = ("скупка", "выкуп", "сатып алабыз", "куплю", "прокат", "в рассрочку")
RENT_SPAM_WORDS = ("посуточно", "на сутки", "по часам")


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
    if os.environ.get("SKIP_LALAFO", "").lower() in ("1", "true", "yes"):
        cfg["skip_lalafo"] = True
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


def fetch_house_kg(cfg: dict, errors: list[str] | None = None) -> list[dict]:
    mode = (cfg.get("house_mode") or "rent").lower()
    if mode == "off":
        return []

    if mode == "buy":
        base_url = "https://www.house.kg/kupit-kvartiru"
        p_from = int(cfg.get("house_buy_from", 20000))
        p_to = int(cfg.get("house_buy_to", 55000))
        want_currency = "USD"
        price_id = 2
        min_drop = 1500
        src_label = "House.kg · Покупка"
    else:
        base_url = "https://www.house.kg/snyat-kvartiru"
        p_from = int(cfg.get("house_rent_from", 15000))
        p_to = int(cfg.get("house_rent_to", 35000))
        want_currency = "KGS"
        price_id = 1
        min_drop = 2000
        src_label = "House.kg · Аренда"

    results = []
    seen_ids = set()

    url = f"{base_url}?price_from={p_from}&price_to={p_to}&currency={price_id}"
    try:
        body = fetch_text(url, timeout=25)
    except Exception as e:
        log(f"House.kg fetch error: {e}")
        if errors is not None:
            errors.append(f"House.kg: {e}")
        return results

    found = []
    for s in re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', body, re.S):
        if "slug" not in s or "prices" not in s:
            continue
        try:
            raw = json.loads('"' + s + '"')
        except Exception:
            continue
        for m in re.finditer(r'"list":\[\{"id":', raw):
            try:
                arr, _ = json.JSONDecoder().raw_decode(raw, m.start() + 7)
                if arr and isinstance(arr[0], dict) and "prices" in arr[0] and "slug" in arr[0]:
                    found = arr
                    break
            except Exception:
                pass
        if found:
            break

    for it in found:
        ad_id = str(it.get("id", ""))
        if not ad_id or ad_id in seen_ids:
            continue

        prices = it.get("prices") or []
        kgs_price = next((p.get("price") for p in prices if p.get("id") == 1), None)
        usd_price = next((p.get("price") for p in prices if p.get("id") == 2), None)
        cur_val = kgs_price if price_id == 1 else usd_price
        if cur_val is None:
            continue
        cur_val = int(cur_val)
        if p_from and cur_val < p_from:
            continue
        if p_to and cur_val > p_to:
            continue

        seen_ids.add(ad_id)
        rooms = it.get("rooms")
        sq = it.get("square")
        floor = it.get("floor")
        floors = it.get("floors")
        address = (it.get("address") or "").strip()

        title_parts = []
        if rooms:
            title_parts.append(f"{rooms}-комн. кв.")
        else:
            title_parts.append("Квартира")
        if sq:
            title_parts.append(f"{sq} м²")
        if floor and floors:
            title_parts.append(f"{floor}/{floors} эт.")
        title = ", ".join(title_parts)

        spec_parts = []
        if it.get("price_rating") == "below":
            spec_parts.append("🔥 Ниже рынка")
        elif mode == "rent" and cur_val <= 25000:
            spec_parts.append("🔥 Выгодная аренда")
        if it.get("is_business") is False:
            spec_parts.append("👤 Собственник")
        if mode == "buy" and sq:
            try:
                ppm = int(round(cur_val / float(sq)))
                spec_parts.append(f"~{ppm:,} $/м²".replace(",", " "))
            except Exception:
                pass

        desc = (it.get("description") or "").strip().replace("\n", " ")
        if len(desc) > 140:
            desc = desc[:137] + "..."
        slug = it.get("slug", "")

        results.append(
            {
                "key": f"house:{ad_id}",
                "group": f"house:{mode}",
                "icon": "🏠",
                "min_drop": min_drop,
                "currency": want_currency,
                "source": src_label,
                "title": title,
                "year": "",
                "price_kgs": int(kgs_price) if kgs_price else None,
                "price_usd": int(usd_price) if usd_price else None,
                "price_val": cur_val,
                "city": address or "Бишкек / КР",
                "specs": " · ".join(spec_parts),
                "description": desc,
                "url": f"https://www.house.kg/details/{slug}" if slug else url,
            }
        )

    return results


def fetch_lalafo_api(params: dict, timeout: int = 20) -> list[dict]:
    qs = urllib.parse.urlencode(params)
    url = f"https://lalafo.kg/api/search/v3/feed/search?{qs}"
    last_err = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers=LALAFO_API_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                return data.get("items") or []
        except Exception as e:
            last_err = e
            if attempt == 0:
                time.sleep(1.0)
    raise last_err


def build_lalafo_url(it: dict, fallback: str) -> str:
    ad_url = (it.get("url") or "").strip()
    if ad_url.startswith("/"):
        return "https://lalafo.kg" + ad_url
    if ad_url.startswith("http"):
        return ad_url
    ad_id = str(it.get("id") or "").strip()
    if ad_id:
        city_alias = (it.get("city_alias") or "kyrgyzstan").strip("/")
        return f"https://lalafo.kg/{city_alias}/ads/id-{ad_id}"
    return fallback


def fetch_lalafo(cfg: dict, errors: list[str] | None = None) -> list[dict]:
    makes = cfg.get("makes", [])
    price_from = cfg.get("price_from", 200000)
    price_to = cfg.get("price_to", 260000)
    year_from = cfg.get("year_from", 2000)

    results = []
    seen_ids = set()

    try:
        items = fetch_lalafo_api(
            {
                "category_id": 1502,
                "price[from]": price_from,
                "price[to]": price_to,
                "currency": "KGS",
                "per-page": 50,
            }
        )
    except Exception as e:
        log(f"Lalafo API error (авто): {e}")
        if errors is not None:
            errors.append(f"Lalafo авто: {e}")
        return results

    for it in items:
        ad_id = str(it.get("id", ""))
        if not ad_id or ad_id in seen_ids:
            continue
        seen_ids.add(ad_id)

        currency = (it.get("currency") or "KGS").upper()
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

        ad_url = build_lalafo_url(it, "https://lalafo.kg/kyrgyzstan/avtomobili-s-probegom")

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
                "url": ad_url,
            }
        )

    return results


def pick_watch_icon(query: str) -> str:
    q = (query or "").lower()
    if any(k in q for k in ("iphone", "айфон", "samsung", "телефон", "xiaomi", "pixel")):
        return "📱"
    if any(k in q for k in ("ноутбук", "macbook", "laptop", "asus", "lenovo", "hp", "acer")):
        return "💻"
    if any(k in q for k in ("playstation", "ps4", "ps5", "xbox", "nintendo", "приставк")):
        return "🎮"
    if any(k in q for k in ("rtx", "видеокарт", "пк", "компьютер")):
        return "🖥️"
    if any(k in q for k in ("камер", "sony", "canon", "dji", "дрон", "gopro")):
        return "📷"
    if any(k in q for k in ("квартир", "дом", "комнат")):
        return "🏠"
    return "🔎"


def fetch_lalafo_watches(cfg: dict, errors: list[str] | None = None) -> list[dict]:
    watches = cfg.get("watches") or []
    results = []
    seen_ids = set()

    for w in watches:
        query = (w.get("query") or "").strip()
        cat_path = (w.get("category_path") or "").strip()
        cat_id = w.get("category_id")
        if not query and not cat_path and not cat_id:
            continue
        p_from = int(w.get("price_from", 0))
        p_to = int(w.get("price_to", 0))
        want_currency = (w.get("currency") or "KGS").upper()
        icon = w.get("icon") or pick_watch_icon(query)
        min_drop = int(w.get("min_drop", 1500 if want_currency == "USD" else 2000))

        items = []
        fallback_url = "https://lalafo.kg/kyrgyzstan"
        if cat_id or not cat_path:
            api_params = {
                "price[from]": p_from,
                "price[to]": p_to,
                "currency": want_currency,
                "per-page": 20,
            }
            if cat_id:
                api_params["category_id"] = int(cat_id)
            else:
                api_params["q"] = query
            try:
                items = fetch_lalafo_api(api_params)
            except Exception as e:
                log(f"Lalafo watch API error ({query}): {e}")
                if errors is not None:
                    errors.append(f"Lalafo {query}: {e}")
                continue
        else:
            fallback_url = (
                f"https://lalafo.kg{cat_path}"
                f"?price[from]={p_from}&price[to]={p_to}&currency={want_currency}"
            )
            try:
                page_html = fetch_text(fallback_url)
                m = re.search(
                    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
                    page_html,
                    re.S,
                )
                if m:
                    data = json.loads(m.group(1))
                    queries = data["props"]["pageProps"]["dehydratedState"]["queries"]
                    for q_item in queries:
                        qd = q_item.get("state", {}).get("data")
                        if isinstance(qd, dict) and "pages" in qd:
                            pages = qd.get("pages") or []
                            if pages and isinstance(pages[0], dict) and isinstance(pages[0].get("items"), list):
                                items = pages[0]["items"]
                                break
            except Exception as e:
                log(f"Lalafo watch fetch error ({query}): {e}")
                if errors is not None:
                    errors.append(f"Lalafo {query}: {e}")
                continue

        for it in items:
            ad_id = str(it.get("id", ""))
            if not ad_id or ad_id in seen_ids:
                continue

            currency = (it.get("currency") or "KGS").upper()
            price = it.get("price")
            if currency != want_currency or price is None:
                continue
            if p_from and price < p_from:
                continue
            if p_to and price > p_to:
                continue

            title = (it.get("title") or "").strip()
            t_low = title.lower()
            if any(bad in t_low for bad in WATCH_SPAM_WORDS):
                continue
            if (cat_path and "arenda" in cat_path) or cat_id == 2043:
                if any(bad in t_low for bad in RENT_SPAM_WORDS):
                    continue

            seen_ids.add(ad_id)
            ad_url = build_lalafo_url(it, fallback_url)

            specs = ""
            if cat_path and "prodazha-kvartir" in cat_path:
                m_area = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:м²|м2|кв)", title, re.I)
                if m_area:
                    try:
                        area = float(m_area.group(1).replace(",", "."))
                        if area >= 12:
                            ppm = int(round(price / area))
                            badge = "🔥 Выгодно · " if ppm <= 1050 else ""
                            specs = f"{badge}~{ppm:,} $/м²".replace(",", " ")
                    except ValueError:
                        pass
            elif (cat_path and "arenda-kvartir" in cat_path) or cat_id == 2043:
                if price <= 25000:
                    specs = "🔥 Выгодная аренда (до 25 тыс. сом/мес)"

            results.append(
                {
                    "key": f"lalafo_w:{ad_id}",
                    "group": f"watch:{query.lower()}",
                    "icon": icon,
                    "min_drop": min_drop,
                    "currency": want_currency,
                    "source": f"Lalafo · {query}",
                    "title": title,
                    "year": "",
                    "price_kgs": int(price) if want_currency == "KGS" else None,
                    "price_usd": int(price) if want_currency == "USD" else None,
                    "price_val": int(price),
                    "city": it.get("city", ""),
                    "specs": specs,
                    "description": "",
                    "url": ad_url or fallback_url,
                }
            )
        time.sleep(0.3)

    return results


def format_message(car: dict, old_price: int | None = None) -> str:
    currency = (car.get("currency") or "KGS").upper()
    if currency == "USD":
        cur_price = car.get("price_usd") or car.get("price_val")
        unit = "$"
        price_str = f"{cur_price:,} $".replace(",", " ") if cur_price else "Цена не указана"
    else:
        cur_price = car.get("price_kgs") or car.get("price_val")
        unit = "сом"
        price_str = f"{cur_price:,} сом".replace(",", " ") if cur_price else "Цена не указана"
        if car.get("price_usd"):
            price_str += f" ({car['price_usd']:,} $)".replace(",", " ")

    icon = car.get("icon", "🚗")
    title = html.escape(car["title"])
    year_part = f" ({html.escape(car['year'])})" if car.get("year") and car["year"] not in car["title"] else ""

    lines = []
    if old_price and cur_price and old_price > cur_price:
        drop = old_price - cur_price
        drop_str = f"{drop:,}".replace(",", " ")
        old_str = f"{old_price:,} {unit}".replace(",", " ")
        lines.append(f"📉 <b>ЦЕНА СНИЖЕНА на {drop_str} {unit}!</b>")
        lines.append(f"{icon} <b>{title}{year_part}</b>")
        lines.append(f"💰 <s>{html.escape(old_str)}</s> → <b>{html.escape(price_str)}</b>  |  🌐 {html.escape(car['source'])}")
    else:
        lines.append(f"{icon} <b>{title}{year_part}</b>")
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


def run_check(dry_run: bool = False, force: bool = False, lalafo_only: bool = False) -> dict:
    cfg = load_config()
    if cfg.get("paused", False) and not force:
        log("Мониторинг на паузе — проверка пропущена.")
        return {"scanned": 0, "new": 0, "sent": 0, "drops": 0, "sent_drops": 0, "paused": True}

    seen = load_seen()
    is_first_run = len(seen) == 0
    min_drop = max(1, int(cfg.get("min_price_drop_kgs", 5000)))
    skip_lalafo = bool(cfg.get("skip_lalafo", False)) and not lalafo_only

    all_cars = []
    errors = []
    mashina_count = 0
    house_count = 0
    lalafo_cars_count = 0
    watches_count = 0

    if not lalafo_only and cfg.get("check_mashina", True):
        m_cars = fetch_mashina(cfg)
        mashina_count = len(m_cars)
        log(f"Mashina.kg: получено {mashina_count} объявлений")
        all_cars.extend(m_cars)

    if not lalafo_only and cfg.get("check_house", True):
        h_items = fetch_house_kg(cfg, errors=errors)
        house_count = len(h_items)
        log(f"House.kg: получено {house_count} объявлений")
        all_cars.extend(h_items)

    if not skip_lalafo and cfg.get("check_lalafo", True):
        l_cars = fetch_lalafo(cfg, errors=errors)
        lalafo_cars_count = len(l_cars)
        log(f"Lalafo (авто): получено {lalafo_cars_count} объявлений")
        all_cars.extend(l_cars)

    if not skip_lalafo:
        w_items = fetch_lalafo_watches(cfg, errors=errors)
        watches_count = len(w_items)
        if w_items:
            log(f"Lalafo (товары): получено {watches_count} объявлений")
            all_cars.extend(w_items)

    new_cars = []
    price_drops = []
    seen_dirty = False

    for c in all_cars:
        key = c["key"]
        item_min_drop = max(1, int(c.get("min_drop", min_drop)))
        cur_price = c.get("price_val") if c.get("price_val") is not None else c.get("price_kgs")
        if key not in seen:
            new_cars.append(c)
        else:
            old_price = seen[key].get("price_val") if seen[key].get("price_val") is not None else seen[key].get("price_kgs")
            if isinstance(old_price, (int, float)) and isinstance(cur_price, (int, float)):
                old_price = int(old_price)
                new_price = int(cur_price)
                if old_price - new_price >= item_min_drop:
                    price_drops.append((c, old_price))
                elif new_price > old_price:
                    seen[key]["price_val"] = new_price
                    if (c.get("currency") or "KGS").upper() == "KGS":
                        seen[key]["price_kgs"] = new_price
                    seen_dirty = True

    log(f"Новых объявлений: {len(new_cars)}, снижений цены: {len(price_drops)} (первый запуск: {is_first_run})")

    if not new_cars and not price_drops:
        if seen_dirty and not dry_run:
            save_seen(seen)
        return {
            "scanned": len(all_cars),
            "mashina_count": mashina_count,
            "house_count": house_count,
            "lalafo_cars_count": lalafo_cars_count,
            "watches_count": watches_count,
            "errors": errors,
            "new": 0,
            "sent": 0,
            "drops": 0,
            "sent_drops": 0,
            "paused": False,
        }

    token = (cfg.get("telegram_bot_token") or "").strip()
    chat_id = str(cfg.get("telegram_chat_id") or "").strip()

    max_watch_batch = max(1, int(cfg.get("max_per_watch_batch", 3)))
    car_new = [c for c in new_cars if not c["key"].startswith(("lalafo_w:", "house:"))]
    watch_new = [c for c in new_cars if c["key"].startswith(("lalafo_w:", "house:"))]

    to_send = []
    if is_first_run:
        limit = int(cfg.get("max_initial_notifications", 10))
        to_send.extend(car_new[:limit])
    else:
        to_send.extend(car_new)

    # Cap per watch query so adding a new /watch doesn't flood 24 messages at once
    watch_counts: dict[str, int] = {}
    for c in watch_new:
        grp = c.get("group", "watch")
        watch_counts[grp] = watch_counts.get(grp, 0) + 1
        if watch_counts[grp] <= max_watch_batch:
            to_send.append(c)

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
        if send_telegram(token, chat_id, format_message(c, old_price=old_p)):
            sent_drops += 1
            cur_p = c.get("price_val") if c.get("price_val") is not None else c.get("price_kgs")
            seen[c["key"]]["price_val"] = cur_p
            if (c.get("currency") or "KGS").upper() == "KGS":
                seen[c["key"]]["price_kgs"] = cur_p
            seen[c["key"]]["last_drop"] = now_iso
            seen_dirty = True
            time.sleep(0.4)

    sent_count = 0
    for c in to_send:
        if send_telegram(token, chat_id, format_message(c)):
            sent_count += 1
            time.sleep(0.4)

    for c in new_cars:
        cur_p = c.get("price_val") if c.get("price_val") is not None else c.get("price_kgs")
        seen[c["key"]] = {
            "title": c["title"],
            "price_kgs": c.get("price_kgs"),
            "price_val": cur_p,
            "currency": (c.get("currency") or "KGS").upper(),
            "first_seen": now_iso,
        }
        seen_dirty = True

    if seen_dirty:
        save_seen(seen)
    log(f"Отправлено в Telegram: новых {sent_count}, снижений цены {sent_drops} (в базе: {len(seen)})")
    return {
        "scanned": len(all_cars),
        "mashina_count": mashina_count,
        "house_count": house_count,
        "lalafo_cars_count": lalafo_cars_count,
        "watches_count": watches_count,
        "errors": errors,
        "new": len(new_cars),
        "sent": sent_count,
        "drops": len(price_drops),
        "sent_drops": sent_drops,
        "paused": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Мониторинг авто, квартир и товаров с уведомлениями в Telegram")
    parser.add_argument("--once", action="store_true", help="Выполнить одну проверку и выйти")
    parser.add_argument("--loop", action="store_true", help="Работать в цикле каждые N минут")
    parser.add_argument("--dry-run", action="store_true", help="Показать найденное в консоли без отправки в Telegram")
    parser.add_argument("--lalafo-only", action="store_true", help="Проверять только Lalafo (для запуска с ПК в КР без конфликта с Railway)")
    args = parser.parse_args()

    if args.loop and not args.once:
        cfg = load_config()
        interval = max(1, int(cfg.get("interval_minutes", 30)))
        log(f"Запуск мониторинга в цикле (интервал: {interval} мин)...")
        while True:
            try:
                run_check(dry_run=args.dry_run, lalafo_only=args.lalafo_only)
            except Exception as e:
                log(f"Неожиданная ошибка проверки: {e}")
            time.sleep(interval * 60)
    else:
        run_check(dry_run=args.dry_run, lalafo_only=args.lalafo_only)


if __name__ == "__main__":
    main()
