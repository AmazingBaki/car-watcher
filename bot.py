import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from car_watcher import load_config, log, pick_watch_icon, run_check, save_config, send_telegram

check_lock = threading.Lock()


def tg_api(token: str, method: str, params: dict | None = None, timeout: int = 35) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    if params:
        data = urllib.parse.urlencode(params).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
    else:
        req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def register_commands(token: str) -> None:
    commands = [
        {"command": "check", "description": "Проверить всё прямо сейчас"},
        {"command": "watches", "description": "Список отслеживаемых товаров и квартир"},
        {"command": "watch", "description": "Добавить товар: /watch iPhone 14 25000 45000"},
        {"command": "unwatch", "description": "Удалить товар по номеру: /unwatch 2"},
        {"command": "apartments", "description": "Квартиры: /apartments rent|buy|off"},
        {"command": "price", "description": "Бюджет авто: /price 200000 270000"},
        {"command": "year", "description": "Год авто от: /year 2002"},
        {"command": "pause", "description": "Поставить автопроверку на паузу"},
        {"command": "resume", "description": "Возобновить автопроверку"},
        {"command": "status", "description": "Текущие настройки и статус"},
        {"command": "help", "description": "Список команд"},
    ]
    try:
        tg_api(token, "setMyCommands", {"commands": json.dumps(commands, ensure_ascii=False)}, timeout=15)
    except Exception as e:
        log(f"Не удалось зарегистрировать меню команд: {e}")


def format_status(cfg: dict) -> str:
    state = "⏸ На паузе" if cfg.get("paused", False) else "✅ Активен"
    p_from = f"{cfg.get('price_from', 200000):,}".replace(",", " ")
    p_to = f"{cfg.get('price_to', 260000):,}".replace(",", " ")
    sites = []
    if cfg.get("check_mashina", True):
        sites.append("Mashina.kg")
    if cfg.get("check_lalafo", True):
        sites.append("Lalafo")
    makes = ", ".join(cfg.get("makes", []))
    min_drop = f"{cfg.get('min_price_drop_kgs', 5000):,}".replace(",", " ")
    h_mode = (cfg.get("house_mode") or "rent").lower()
    if h_mode == "rent":
        h_str = f"Аренда {cfg.get('house_rent_from', 15000):,} – {cfg.get('house_rent_to', 35000):,} сом".replace(",", " ")
    elif h_mode == "buy":
        h_str = f"Покупка {cfg.get('house_buy_from', 20000):,} – {cfg.get('house_buy_to', 55000):,} $".replace(",", " ")
    else:
        h_str = "Отключено"
    lalafo_note = " (через ПК в КР)" if cfg.get("skip_lalafo") else ""
    watches = cfg.get("watches") or []
    return (
        f"📊 <b>Статус мониторинга:</b> {state}\n"
        f"🚗 <b>Авто (Mashina.kg):</b> {p_from} – {p_to} сом, от {cfg.get('year_from', 2000)} г.\n"
        f"🏠 <b>Квартиры (House.kg):</b> {h_str}\n"
        f"📉 <b>Снижение цены авто:</b> от {min_drop} сом\n"
        f"📦 <b>Lalafo-трекеры{lalafo_note}:</b> {len(watches)} шт. (/watches)\n"
        f"⏱ <b>Интервал:</b> каждые {cfg.get('interval_minutes', 30)} мин\n"
        f"🏷 <b>Марки авто:</b> {makes}"
    )


def format_watches(cfg: dict) -> str:
    watches = cfg.get("watches") or []
    if not watches:
        return "📦 Дополнительных трекеров нет.\nДобавьте любой товар: <code>/watch iPhone 14 25000 45000</code>"
    lines = ["📦 <b>Отслеживаемые товары и квартиры (Lalafo):</b>\n"]
    for idx, w in enumerate(watches, 1):
        icon = w.get("icon") or pick_watch_icon(w.get("query", ""))
        cur = "$" if (w.get("currency") or "KGS").upper() == "USD" else "сом"
        pf = f"{int(w.get('price_from', 0)):,}".replace(",", " ")
        pt = f"{int(w.get('price_to', 0)):,}".replace(",", " ")
        lines.append(f"{idx}. {icon} <b>{w.get('query', '')}</b> — {pf} – {pt} {cur}")
    lines.append("\nДобавить: <code>/watch PS5 25000 50000</code>")
    lines.append("Удалить: <code>/unwatch 1</code>")
    lines.append("Квартиры: <code>/apartments rent 15000 35000</code> или <code>/apartments buy 20000 55000</code>")
    return "\n".join(lines)


def format_help() -> str:
    return (
        "🤖 <b>Команды управления ботом:</b>\n\n"
        "/check — проверить авто, товары и квартиры сейчас\n"
        "/watches — список отслеживаемых товаров и квартир\n"
        "/watch iPhone 14 25000 45000 — добавить любой товар (сом)\n"
        "/unwatch 2 — удалить товар по номеру из /watches\n"
        "/apartments rent 15000 35000 — аренда квартир (сом/мес)\n"
        "/apartments buy 20000 55000 — покупка квартир ($)\n"
        "/apartments off — отключить квартиры\n"
        "/price 200000 270000 — изменить бюджет авто (сом)\n"
        "/year 2002 — изменить минимальный год авто\n"
        "/pause — поставить автопроверку на паузу\n"
        "/resume — возобновить автопроверку\n"
        "/status — показать текущие настройки"
    )


def run_manual_check(token: str, chat_id: str) -> None:
    if not check_lock.acquire(blocking=False):
        send_telegram(token, chat_id, "⏳ Проверка уже идёт, подождите пару секунд...")
        return
    try:
        send_telegram(token, chat_id, "🔍 Проверяю Mashina.kg и Lalafo...")
        res = run_check(dry_run=False, force=True)
        sent_new = res.get("sent", 0)
        sent_drops = res.get("sent_drops", 0)
        lines = [
            "✅ <b>Проверка завершена:</b>",
            f"• Mashina.kg (авто): {res.get('mashina_count', 0)}",
            f"• House.kg (квартиры): {res.get('house_count', 0)}",
        ]
        if not load_config().get("skip_lalafo"):
            lines.append(f"• Lalafo (авто): {res.get('lalafo_cars_count', 0)}")
            lines.append(f"• Lalafo (товары): {res.get('watches_count', 0)}")
        lines.append(f"Новых отправлено: <b>{sent_new}</b> | Снижений цены: <b>{sent_drops}</b>")
        summary = "\n".join(lines)
        errs = res.get("errors") or []
        if errs:
            summary += "\n⚠️ Ошибки:\n" + "\n".join(f"• {e}" for e in errs[:4])
        send_telegram(token, chat_id, summary)
    except Exception as e:
        log(f"Ошибка ручной проверки: {e}")
        send_telegram(token, chat_id, f"⚠️ Ошибка при проверке: {e}")
    finally:
        check_lock.release()


def handle_command(token: str, chat_id: str, text: str) -> None:
    parts = text.strip().split()
    if not parts:
        return
    cmd = parts[0].split("@")[0].lower()
    args = parts[1:]
    cfg = load_config()

    if cmd in ("/start", "/help"):
        send_telegram(token, chat_id, format_status(cfg) + "\n\n" + format_help())

    elif cmd == "/status":
        send_telegram(token, chat_id, format_status(cfg))

    elif cmd == "/check":
        threading.Thread(target=run_manual_check, args=(token, chat_id), daemon=True).start()

    elif cmd == "/pause":
        cfg["paused"] = True
        save_config(cfg)
        log("Автопроверка поставлена на паузу командой /pause")
        send_telegram(token, chat_id, "⏸ Автопроверка поставлена на паузу.\nЧтобы возобновить, отправьте /resume")

    elif cmd == "/resume":
        cfg["paused"] = False
        save_config(cfg)
        log("Автопроверка возобновлена командой /resume")
        send_telegram(token, chat_id, "▶️ Автопроверка возобновлена! Проверяю каждые " + str(cfg.get("interval_minutes", 30)) + " мин.")

    elif cmd == "/price":
        if len(args) != 2 or not (args[0].isdigit() and args[1].isdigit()):
            send_telegram(
                token,
                chat_id,
                "Укажите две суммы в сомах, например:\n<code>/price 200000 270000</code>",
            )
            return
        p_from, p_to = int(args[0]), int(args[1])
        if p_from <= 0 or p_to <= p_from:
            send_telegram(token, chat_id, "⚠️ Вторая сумма должна быть больше первой. Пример: <code>/price 200000 270000</code>")
            return
        cfg["price_from"] = p_from
        cfg["price_to"] = p_to
        save_config(cfg)
        log(f"Бюджет обновлён: {p_from} - {p_to}")
        pf = f"{p_from:,}".replace(",", " ")
        pt = f"{p_to:,}".replace(",", " ")
        send_telegram(token, chat_id, f"✅ Новый бюджет: <b>{pf} – {pt} сом</b>.\nОтправьте /check чтобы сразу проверить по новой цене.")

    elif cmd == "/year":
        if len(args) != 1 or not args[0].isdigit() or not (1980 <= int(args[0]) <= 2030):
            send_telegram(token, chat_id, "Укажите год, например:\n<code>/year 2002</code>")
            return
        year_val = int(args[0])
        cfg["year_from"] = year_val
        save_config(cfg)
        log(f"Минимальный год обновлён: {year_val}")
        send_telegram(token, chat_id, f"✅ Теперь ищу авто от <b>{year_val} года</b>.\nОтправьте /check для проверки.")

    elif cmd == "/watches":
        send_telegram(token, chat_id, format_watches(cfg))

    elif cmd == "/watch":
        if len(args) < 3 or not (args[-2].isdigit() and args[-1].isdigit()):
            send_telegram(
                token,
                chat_id,
                "Формат: <code>/watch название от до</code> (в сомах)\n"
                "Примеры:\n"
                "<code>/watch iPhone 14 25000 45000</code>\n"
                "<code>/watch MacBook 30000 70000</code>\n"
                "<code>/watch PS5 25000 50000</code>",
            )
            return
        query = " ".join(args[:-2]).strip()
        p_from, p_to = int(args[-2]), int(args[-1])
        if not query or p_from < 0 or p_to <= p_from:
            send_telegram(token, chat_id, "⚠️ Проверьте название и цены (вторая сумма должна быть больше первой).")
            return
        watches = list(cfg.get("watches") or [])
        icon = pick_watch_icon(query)
        min_drop = max(1000, min(5000, int((p_to - p_from) * 0.1)))
        watches.append(
            {
                "query": query,
                "price_from": p_from,
                "price_to": p_to,
                "currency": "KGS",
                "icon": icon,
                "min_drop": min_drop,
            }
        )
        cfg["watches"] = watches
        save_config(cfg)
        log(f"Добавлен трекер: {query} ({p_from}-{p_to} KGS)")
        pf = f"{p_from:,}".replace(",", " ")
        pt = f"{p_to:,}".replace(",", " ")
        send_telegram(token, chat_id, f"✅ Добавлено: {icon} <b>{query}</b> ({pf} – {pt} сом).\nОтправьте /check для проверки.")

    elif cmd == "/unwatch":
        watches = list(cfg.get("watches") or [])
        if len(args) != 1 or not args[0].isdigit():
            send_telegram(token, chat_id, "Укажите номер из /watches, например: <code>/unwatch 2</code>")
            return
        idx = int(args[0]) - 1
        if idx < 0 or idx >= len(watches):
            send_telegram(token, chat_id, f"⚠️ Нет трекера с номером {args[0]}. Посмотрите список в /watches.")
            return
        removed = watches.pop(idx)
        cfg["watches"] = watches
        save_config(cfg)
        log(f"Удалён трекер: {removed.get('query')}")
        send_telegram(token, chat_id, f"🗑 Удалено: <b>{removed.get('query')}</b>")

    elif cmd == "/apartments":
        if not args or args[0].lower() not in ("rent", "buy", "off"):
            send_telegram(
                token,
                chat_id,
                "Управление квартирами:\n"
                "<code>/apartments rent 15000 35000</code> — аренда (сом/мес)\n"
                "<code>/apartments buy 20000 55000</code> — покупка ($)\n"
                "<code>/apartments off</code> — отключить",
            )
            return
        mode = args[0].lower()
        watches = [w for w in (cfg.get("watches") or []) if "kvartir" not in (w.get("category_path") or "")]
        if mode == "off":
            cfg["house_mode"] = "off"
            cfg["watches"] = watches
            save_config(cfg)
            send_telegram(token, chat_id, "🏠 Мониторинг квартир (House.kg и Lalafo) отключён.")
            return

        if mode == "rent":
            p_from = int(args[1]) if len(args) >= 3 and args[1].isdigit() else 15000
            p_to = int(args[2]) if len(args) >= 3 and args[2].isdigit() else 35000
            if p_to <= p_from:
                send_telegram(token, chat_id, "⚠️ Вторая сумма должна быть больше первой.")
                return
            cfg["house_mode"] = "rent"
            cfg["house_rent_from"] = p_from
            cfg["house_rent_to"] = p_to
            watches.append(
                {
                    "query": "Квартиры (аренда)",
                    "category_id": 2043,
                    "category_path": "/kyrgyzstan/kvartiry/arenda-kvartir/dolgosrochnaya-arenda-kvartir",
                    "price_from": p_from,
                    "price_to": p_to,
                    "currency": "KGS",
                    "icon": "🏠",
                    "min_drop": 2000,
                }
            )
            cfg["watches"] = watches
            save_config(cfg)
            pf = f"{p_from:,}".replace(",", " ")
            pt = f"{p_to:,}".replace(",", " ")
            send_telegram(token, chat_id, f"🏠 Включена <b>аренда квартир (House.kg)</b>: {pf} – {pt} сом/мес.\nОтправьте /check для проверки.")
        else:
            p_from = int(args[1]) if len(args) >= 3 and args[1].isdigit() else 20000
            p_to = int(args[2]) if len(args) >= 3 and args[2].isdigit() else 55000
            if p_to <= p_from:
                send_telegram(token, chat_id, "⚠️ Вторая сумма должна быть больше первой.")
                return
            cfg["house_mode"] = "buy"
            cfg["house_buy_from"] = p_from
            cfg["house_buy_to"] = p_to
            watches.append(
                {
                    "query": "Квартиры (покупка)",
                    "category_path": "/kyrgyzstan/kvartiry/prodazha-kvartir",
                    "price_from": p_from,
                    "price_to": p_to,
                    "currency": "USD",
                    "icon": "🏠",
                    "min_drop": 1500,
                }
            )
            cfg["watches"] = watches
            save_config(cfg)
            pf = f"{p_from:,}".replace(",", " ")
            pt = f"{p_to:,}".replace(",", " ")
            send_telegram(token, chat_id, f"🏠 Переключено на <b>покупку квартир (House.kg)</b>: {pf} – {pt} $.\nОтправьте /check для проверки.")

    else:
        send_telegram(token, chat_id, "Неизвестная команда. Отправьте /help чтобы посмотреть список команд.")


def scheduler_loop() -> None:
    log("Фоновый планировщик запущен.")
    while True:
        cfg = load_config()
        interval = max(1, int(cfg.get("interval_minutes", 30)))
        if not cfg.get("paused", False):
            if check_lock.acquire(blocking=False):
                try:
                    run_check(dry_run=False, force=False)
                except Exception as e:
                    log(f"Ошибка фоновой проверки: {e}")
                finally:
                    check_lock.release()
        else:
            log("Плановая проверка пропущена (бот на паузе).")

        # Sleep in small chunks so config changes take effect smoothly
        for _ in range(interval * 6):
            time.sleep(10)


def start_health_server() -> None:
    port_str = os.environ.get("PORT", "").strip()
    if not port_str.isdigit():
        return
    port = int(port_str)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"OK")

        def log_message(self, format, *args):
            return

    server = HTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log(f"Healthcheck HTTP сервер запущен на порту {port}")


def main() -> None:
    start_health_server()
    cfg = load_config()
    token = (cfg.get("telegram_bot_token") or "").strip()
    owner_chat_id = str(cfg.get("telegram_chat_id") or "").strip()

    if not token or not owner_chat_id:
        log("ОШИБКА: Сначала настройте бота через python setup_telegram.py")
        return

    register_commands(token)
    log("Telegram-бот запущен и ждёт команды...")

    # Start periodic checker thread
    threading.Thread(target=scheduler_loop, daemon=True).start()

    offset = 0
    while True:
        try:
            res = tg_api(
                token,
                "getUpdates",
                {"offset": offset, "timeout": 25, "allowed_updates": json.dumps(["message"])},
                timeout=35,
            )
            for upd in res.get("result", []):
                offset = max(offset, int(upd["update_id"]) + 1)
                msg = upd.get("message") or {}
                chat = msg.get("chat") or {}
                chat_id = str(chat.get("id", ""))
                text = (msg.get("text") or "").strip()

                if chat_id != owner_chat_id or not text:
                    continue
                if text.startswith("/"):
                    log(f"Получена команда: {text}")
                    handle_command(token, chat_id, text)
        except urllib.error.URLError as e:
            log(f"Сетевая ошибка polling: {e}")
            time.sleep(5)
        except Exception as e:
            log(f"Ошибка polling: {e}")
            time.sleep(5)


if __name__ == "__main__":
    main()
