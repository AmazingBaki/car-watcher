import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"


def api_call(token: str, method: str, params: dict | None = None) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    if params:
        data = urllib.parse.urlencode(params).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
    else:
        req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    token = sys.argv[1].strip() if len(sys.argv) > 1 else input("Вставьте токен бота от @BotFather: ").strip()
    if not token:
        print("Токен не указан.")
        sys.exit(1)

    me = api_call(token, "getMe")
    if not me.get("ok"):
        print("Неверный токен бота:", me)
        sys.exit(1)
    bot_username = me["result"].get("username", "")
    print(f"Бот подключён: @{bot_username}")

    updates = api_call(token, "getUpdates")
    chat_id = None
    for upd in reversed(updates.get("result", [])):
        msg = upd.get("message") or upd.get("edited_message") or {}
        chat = msg.get("chat") or {}
        if chat.get("id"):
            chat_id = str(chat["id"])
            break

    if not chat_id:
        print(f"\nОткройте в Telegram вашего бота @{bot_username}, нажмите «Запустить» (/start) и напишите ему любое сообщение.")
        input("После этого нажмите Enter здесь...")
        updates = api_call(token, "getUpdates")
        for upd in reversed(updates.get("result", [])):
            msg = upd.get("message") or upd.get("edited_message") or {}
            chat = msg.get("chat") or {}
            if chat.get("id"):
                chat_id = str(chat["id"])
                break

    if not chat_id:
        print("Не удалось определить chat_id. Убедитесь, что вы написали боту сообщение, и запустите скрипт снова.")
        sys.exit(1)

    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    cfg["telegram_bot_token"] = token
    cfg["telegram_chat_id"] = chat_id

    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

    print(f"Сохранено в {CONFIG_PATH} (chat_id={chat_id}). Отправляю тестовое сообщение...")
    api_call(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": "✅ Мониторинг Mashina.kg и Lalafo подключён! Новые японские авто 2000+ за 200–260 тыс. сом будут приходить сюда.",
        },
    )
    print("Готово! Проверьте Telegram.")


if __name__ == "__main__":
    main()
