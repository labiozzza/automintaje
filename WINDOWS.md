# Запуск automontage на Windows 10/11

Поддерживаемая конфигурация: Windows x64, Python 3.11 x64, локальный запуск на
`127.0.0.1:8000`. Некоторые функции используют внешние программы и требуют
дополнительной настройки.

## Установка

1. Установите Python 3.11 x64 с [python.org](https://www.python.org/downloads/windows/)
   и включите Python Launcher (`py`) либо добавление Python в `PATH`.
2. Установите FFmpeg для Windows, содержащий `ffmpeg.exe` и `ffprobe.exe`, и
   добавьте каталог `bin` в системный `PATH`. Откройте новое окно PowerShell.
3. Из корня репозитория выполните:

   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   .\install-windows.ps1
   ```

   Скрипт создаёт `.venv`, устанавливает CPU-сборки PyTorch/torchaudio и
   зависимости из `requirements.txt`. CUDA для запуска не требуется.
4. Заполните `config/secrets.json` по образцу проекта. Не публикуйте этот файл.
   Для ИИ-функций установите OpenCode CLI и проверьте, что команда `opencode`
   доступна в `PATH`.
5. Запустите:

   ```powershell
   .\start-windows.ps1
   ```

   Откройте `http://127.0.0.1:8000`. Для остановки нажмите `Ctrl+C`.

## Автозапуск Factory Autoposter

Для CLI-команды `factory_autoposter.py install-agent` создаётся задача Windows
Task Scheduler на вход пользователя в систему. Для её изменения/удаления
используйте Task Scheduler и имя задачи `com.automontaje.factory-autoposter`.
Mac status-bar overlay на Windows не запускается; остальной CLI и отдельное
окно прогресса используют Tkinter.

## Ограничения и проверка

- Сначала проверьте обработку видео и транскрибацию на коротком тестовом файле.
  На Windows некоторые комбинации моделей `pyannote`/PyTorch могут потребовать
  отдельного выбора версии PyTorch.
- `ffmpeg`/`ffprobe`, OpenCode CLI, модельные веса и секреты не устанавливаются
  этим репозиторием автоматически.
- Проверки Windows ещё должны быть выполнены на реальном Windows-компьютере;
  PowerShell-скрипты здесь подготовлены, но локальная среда разработки — macOS.
- Не запускайте тесты, которые могут обращаться к реальным публикациям, с
  рабочими ключами. Для публикационных тестов используйте только моки.
