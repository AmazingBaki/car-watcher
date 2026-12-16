import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from car_watcher import load_config, log, run_check, save_config, send_telegram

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
        {"command": "check", "description": "Проверить новые авто прямо сейчас"},
        {"command": "price", "description": "Сменить бюджет: /price 200000 270000"},
        {"command": "year", "description": "Минимальный год: /year 2002"},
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
    return (
        f"📊 <b>Статус мониторинга:</b> {state}\n"
        f"💰 <b>Бюджет:</b> {p_from} – {p_to} сом\n"
        f"📉 <b>Снижение цены:</b> уведомлять от {min_drop} сом\n"
        f"📅 <b>Год от:</b> {cfg.get('year_from', 2000)}\n"
        f"⏱ <b>Интервал:</b> каждые {cfg.get('interval_minutes', 30)} мин\n"
        f"🌐 <b>Сайты:</b> {', '.join(sites)}\n"
        f"🚗 <b>Марки:</b> {makes}"
    )


def format_help() -> str:
    return (
        "🤖 <b>Команды управления ботом:</b>\n\n"
        "/check — проверить новые объявления прямо сейчас\n"
        "/price 200000 270000 — изменить диапазон цены (сом)\n"
        "/year 2002 — изменить минимальный год выпуска\n"
        "/pause — поставить автопроверку на паузу\n"
        "/resume — возобновить автопроверку\n"
        "/status — показать текущие настройки\n"
        "/help — эта справка"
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
        if sent_new > 0 or sent_drops > 0:
            send_telegram(
                token,
                chat_id,
                f"✅ Проверка завершена: просмотрено {res['scanned']} авто, новых — {sent_new}, снижений цены — {sent_drops}.",
            )
        else:
            send_telegram(
                token,
                chat_id,
                f"✅ Проверка завершена: просмотрено {res['scanned']} авто, новых объявлений и снижений цены пока нет.",
            )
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
