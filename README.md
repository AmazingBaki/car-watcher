# Мониторинг авто (Mashina.kg + Lalafo -> Telegram)

Автоматически проверяет новые объявления японских авто (от 2000 года, 200 000 – 260 000 сом) на **mashina.kg** и **lalafo.kg** и присылает их в Telegram.

## Быстрая настройка (2 минуты)

1. **Создайте бота в Telegram:**
   - Откройте [@BotFather](https://t.me/BotFather)
   - Отправьте `/newbot`, придумайте имя и username (например, `my_kg_car_watcher_bot`)
   - Скопируйте выданный **токен** (вида `123456789:ABCdef...`)
   - Перейдите в своего нового бота и нажмите **Start** (`/start`)

2. **Подключите бота к скрипту:**
   ```powershell
   python setup_telegram.py
   ```
   Скрипт сам определит ваш `chat_id`, сохранит настройки в `config.json` и пришлёт тестовое сообщение.

3. **Включите автоматическую проверку каждые 30 минут (Windows Task Scheduler):**
   ```powershell
   powershell -ExecutionPolicy Bypass -File install_task.ps1
   ```

## Полезные команды

- Тестовый прогон без отправки в Telegram:
  ```powershell
  python car_watcher.py --dry-run
  ```
- Разовая проверка с отправкой в Telegram:
  ```powershell
  python car_watcher.py --once
  ```
- Остановить фоновую задачу Windows:
  ```powershell
  Unregister-ScheduledTask -TaskName CarWatcherTelegram -Confirm:$false
  ```

## Изменение фильтров

Отредактируйте `config.json`: можно поменять `price_from`, `price_to`, `year_from`, список марок `makes` и `interval_minutes`.
