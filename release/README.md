# Windows configurator

Download and run `osupad.exe`. No Python installation is needed.

The board should run the firmware in this repository and appear as a USB CDC serial port. On first use, select **Автопоиск** or choose the board's COM port. The app verifies the connection with `PING/PONG` before reading or changing settings.

SHA-256 is recorded in `SHA256SUMS.txt` at the repository root.

## Автозапуск Windows

Рядом с EXE есть `enable_autostart.bat`. Запустите его двойным щелчком. Скрипт копирует EXE в `%LOCALAPPDATA%\Programs\osupad`, заменяет известные ярлыки прошлой версии в автозагрузке и создаёт один новый ярлык. Администраторские права не нужны.

Чтобы убрать автозапуск и установленную копию, откройте PowerShell в этой папке и выполните:

```powershell
.\remove_autostart.bat
```

Закройте работающий конфигуратор перед установкой новой копии или удалением.

При запуске новой версии EXE уже включённый автозапуск обновится автоматически. Если установленная копия работает, закройте её через меню значка в трее, чтобы завершить замену.
