# saby-tools

Набор для разработчика Saby: MCP-серверы для ИИ-ассистента (Cursor, Claude, VS Code), VPN Тензора
и ожидание сборок Jenkins без лишних токенов. Работает на Windows (PowerShell) и Linux.

## Что ставится

| Часть | Что делает |
|---|---|
| **saby-tasks** (`saby-mcp/`) | MCP-сервер для online.saby.ru: ваши задачи, вехи, диалоги (чтение сообщений без отметки «прочитано»), календарь, планы работ и проекты. Почти всё только читает; пишут четыре инструмента, все только с `confirm=true` и с предпросмотром: `create_merge_request` (создать MR с доброской и сохранить ссылки в документ), `create_merge_request_document` (создать документ и MR способом dev-tools), `save_merge_request_links` (записать ссылки на MR в существующий документ) и `add_task_to_milestone` (включить задачу в веху). Задачи, диалоги и планы сервер не создаёт и не меняет. Вход по логину и паролю, при необходимости — код из SMS. Подробно: [saby-mcp/README.md](saby-mcp/README.md). |
| **jenkins** | Официальный Jenkins MCP на `https://ci-platform.sbis.ru/mcp-server/mcp` (сборки, логи, тесты). Подключается через `mcp-remote` с вашим пользователем и API-токеном Jenkins. |
| **tensor-search** | Поиск по коду Тензора `https://s.tensor.ru/mcp` (`search_code`, `get_branches`, `get_extensions`). |
| **sabyverter** | Внутренний конвертер документов Тензора `https://conv.tensor.ru/mcp` (один инструмент `convert_document`). Переводит документы между форматами sabydoc, md, txt, docx, html, odt, pdf в любую сторону, внутри корпоративного контура. Загруженные и готовые файлы хранятся 1–2 часа, иногда меньше. Вход не нужен. |
| **jenkins-wait** | Скрипт: сам опрашивает сборку и завершается, когда она закончилась. Агент запускает его в фоне и не тратит токены на ожидание. |
| **vpn-wait-down** | Linux: скрипт ждёт, пока VPN отвалится, и завершается. Агент запускает его в фоне и не проверяет VPN по расписанию. |
| **saby-vpn** | Linux: OpenVPN (при необходимости через Stunnel) с одноразовым кодом, split routing `10.0.0.0/8` и split DNS. Windows: проверка сети и запуск штатного клиента / DualVpn. |
| **saby-tools** | CLI: `init`, `doctor`, `mcp-config`, `ca-fetch`, `run-mcp`, `jenkins`. |

Сетевые части (Jenkins, tensor-search, sabyverter) доступны только из сети Тензора, то есть через VPN.

## Что нужно заранее

- Git, доступ в интернет для установки.
- [uv](https://docs.astral.sh/uv/) — ставится установщиком сам. Он же скачивает Python 3.13; системный Python не нужен.
- Node.js 20+ (для `npx mcp-remote`): Windows — `winget install OpenJS.NodeJS.LTS`, Linux — пакетный менеджер.
- Свои учётные данные (в репозитории их нет и не будет):
  - логин и пароль online.saby.ru;
  - пользователь Jenkins и API-токен: ci-platform.sbis.ru → ваш профиль → **Security → API Token → Add new token**;
  - VPN: на Windows — установленный OpenVPN Connect с вашим профилем; на Linux — ваш профиль `.ovpn`,
    логин, пароль и (если используется Stunnel) клиентский сертификат и ключ из VPN-комплекта.

## Установка

### Windows

```powershell
git clone https://github.com/YaleRU/saby-tools.git
cd saby-tools
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Cursor
```

### Linux

```bash
git clone https://github.com/YaleRU/saby-tools.git
cd saby-tools
./install.sh --cursor            # --vpn-packages: ещё и apt install openvpn stunnel4 dnsmasq-base
```

Установщик можно запускать повторно — он делает только недостающее:
ставит uv и Python 3.13, добавляет `saby-tools`, `jenkins-wait`, `saby-vpn` в PATH,
спрашивает логины/пароли/токены (`saby-tools init`), скачивает корпоративный CA (если VPN поднят),
с флагом `-Cursor`/`--cursor` прописывает четыре сервера в `~/.cursor/mcp.json` (старый файл сохраняется как `.bak`,
чужие серверы не трогаются) и запускает `saby-tools doctor`.

Установщик также кладёт навыки ИИ-агента из `skills/` в `~/.cursor/skills/<имя>/` (Windows: `%USERPROFILE%\.cursor\skills\<имя>\`),
Cursor подхватывает их оттуда сам. Навыки копируются целиком, вместе с подпапками `references/`:

| Навык | Что даёт | Источник |
|---|---|---|
| `saby-code-quality` | чек-лист утечек памяти с уровнями важности, проверка вызывающих, работа с замечаниями ревью, правила тестов | review-system и saby-skills |
| `saby-git` | имена веток `main_branch/class/prefix/token`, оформление коммитов со ссылкой на задачу, порядок решения конфликтов при доброске | on.elifantev/saby-skills; массовая обработка sbis/dev-tools и MR с доброской в `references/dev-tools.md` |
| `saby-wasaby-cli` | сборка, тесты, стенд через `wasaby-cli`, справочник команд, моки БЛ, экономный Jest, правила watcher, продуктовая ошибка или окружение | on.elifantev/saby-skills и личный saby-local-stand |

Мы ничего не клонируем и не обновляем из чужих репозиториев: выбранные файлы скопированы в `skills/` с пометкой
источника и коммита в начале каждого навыка. Файл, который вы правили вручную, не перезаписывается (скрипт скажет, какой именно);
заменить с копией `.bak-<время>`: `python tools/install_skills.py --force`. Обновлённая версия из репозитория
подтягивается повторным запуском установщика.

После установки перезапустите Cursor. При первом вызове задач Saby может прийти SMS:
ассистент спросит код и вызовет `confirm_auth_code`.

## Где хранятся секреты

Только у вас, вне репозитория:

| | Linux | Windows |
|---|---|---|
| настройки | `~/.config/saby-tools/config.env` | `%APPDATA%\saby-tools\config.env` |
| пароли/токены | `~/.config/saby-tools/secrets.env` (права 0600) | `%APPDATA%\saby-tools\secrets.env` (профиль пользователя) |
| корпоративный CA | `~/.config/saby-tools/corp-ca.pem` | `%APPDATA%\saby-tools\corp-ca.pem` |
| VPN-комплект | `~/.config/saby-tools/vpn/` | — (OpenVPN Connect) |
| сессия Saby | `~/.local/share/saby-tasks-mcp/session` | `%LOCALAPPDATA%\saby-tasks-mcp\session` (DPAPI) |

Любую настройку можно передать переменной окружения — она важнее файла. В `mcp.json` секретов нет:
там только команда `uv run … saby_tools.py run-mcp <сервер>`, а пароли и токены подставляются при запуске.
Поменять значение: `saby-tools set JENKINS_API_TOKEN` (секрет спрашивается скрыто). Посмотреть: `saby-tools show`.
Формат файлов — [config/config.example.env](config/config.example.env), [config/secrets.example.env](config/secrets.example.env).

## Конфиг MCP-клиента

```bash
saby-tools mcp-config                          # Cursor / Claude: {"mcpServers": {...}}
saby-tools mcp-config --client vscode          # VS Code: {"servers": {...}}
saby-tools mcp-config --client cursor --write  # дописать в ~/.cursor/mcp.json
saby-tools mcp-config --client claude --write  # дописать в claude_desktop_config.json
```

Пример для Cursor (путь к репозиторию у вас свой):

```json
{
  "mcpServers": {
    "saby-tasks":    {"command": "uv", "args": ["run", "--no-project", "--quiet", "--python", "3.13", "C:/src/saby-tools/tools/saby_tools.py", "run-mcp", "saby-tasks"]},
    "jenkins":       {"command": "uv", "args": ["run", "--no-project", "--quiet", "--python", "3.13", "C:/src/saby-tools/tools/saby_tools.py", "run-mcp", "jenkins"]},
    "tensor-search": {"command": "uv", "args": ["run", "--no-project", "--quiet", "--python", "3.13", "C:/src/saby-tools/tools/saby_tools.py", "run-mcp", "tensor-search"]},
    "sabyverter":    {"command": "uv", "args": ["run", "--no-project", "--quiet", "--python", "3.13", "C:/src/saby-tools/tools/saby_tools.py", "run-mcp", "sabyverter"]}
  }
}
```

saby-tasks можно запустить и как HTTP-сервер для удалённого агента: `saby-tools run-mcp saby --http`
(слушает `127.0.0.1:8765/mcp`, Bearer-токен создаётся и сохраняется в `secrets.env`).

## Корпоративный CA

Сервисы Тензора подписаны корпоративным CA. Python на Windows берёт его из хранилища Windows, а Node.js
(mcp-remote) — нет. Поэтому один раз, при поднятом VPN:

```bash
saby-tools ca-fetch
```

Команда сохраняет цепочку CA, которую отдаёт ci-platform.sbis.ru, и печатает SHA-256 корневого сертификата —
сверьте его с тем, что даёт ИТ. Свой файл можно указать через `SABY_TOOLS_CA_FILE`.

## VPN

### Windows

Подключайтесь как обычно — OpenVPN Connect, код вводится в его окне. Если нужен ещё и второй туннель
(Happ и т.п.), используйте клиент, который разводит маршруты и DNS двух туннелей. Проверка и запуск:

```powershell
saby-vpn status     # DNS и порт 443 у ci-platform.sbis.ru и s.tensor.ru
saby-vpn connect    # запустить DualVpn (DUALVPN_EXE) или OpenVPN Connect и дождаться сети
```

### Linux (и удалённые машины агентов)

1. Положите свой VPN-комплект в `~/.config/saby-tools/vpn/`:
   `client.ovpn`; если OpenVPN идёт через Stunnel — ещё `stunnel-cert.pem`, `stunnel-key.pem`, `stunnel-ca.pem`.
2. Задайте настройки: `saby-tools set VPN_LOGIN`, при Stunnel — `saby-tools set VPN_STUNNEL_CONNECT host:port`,
   для split DNS — `saby-tools set VPN_CORP_DNS <ip корпоративного DNS>` (адреса — из вашего VPN-комплекта / у админов).
3. Проверка без подключения: `saby-vpn check`.
4. Подключение с одноразовым кодом:

```bash
export VPN_PASSWORD='…'   # или saby-tools set VPN_PASSWORD
saby-vpn up               # exit 10 и "need_otp" — сервер просит код
saby-vpn otp 123456       # код из приложения/SMS
saby-vpn wait             # ждёт "connected", включает split DNS
saby-vpn status
saby-vpn down             # гасит только то, что поднял сам, и возвращает DNS
```

Что делает скрипт: OpenVPN запускается демоном с management-сокетом, пароль и код передаются через сокет
(не в аргументах); маршрут по умолчанию и DNS от сервера игнорируются, через туннель идёт только `10.0.0.0/8`
(`VPN_ROUTES`); `ping 10`/`ping-restart 120` держат соединение через прокси (`VPN_KEEPALIVE=0` — выключить);
split DNS: корпоративные зоны (`sbis.ru`, `tensor.ru`, `saby.ru`, …) — на корпоративный DNS, остальное — на обычный.
Используется `systemd-resolved`, если он есть, иначе локальный `dnsmasq` (`VPN_DNS_MODE`). Процессы
отвязаны от терминала и переживают его закрытие. Нужны `openvpn`, `sudo`, при Stunnel — `stunnel`.


## Ожидание обрыва VPN

Linux. Скрипт сам проверяет VPN и завершается, когда тот отвалился. Агент запускает его фоновой командой и смотрит результат только после выхода. Пока скрипт спит, токены не тратятся. Скрипт не переподключает VPN и не спрашивает код.

```bash
vpn-wait-down        # проверять раз в 60 секунд
vpn-wait-down 30     # свой интервал в секундах
```

VPN считается поднятым, если работает процесс `openvpn` и у интерфейса `tun` или `tap` есть адрес `10.x`. Если VPN уже не поднят, скрипт выходит сразу.

| Код выхода | Значение |
|---|---|
| 0 | VPN не поднят |
| 64 | ошибка аргументов |

Последняя строка: `DOWN: VPN is not up`.

## Ожидание сборки Jenkins

```bash
jenkins-wait status 'branch_wasaby_controls_26.6200/26.6211%2Fbugfix%2Fii.ivanov%2F123-task' 12
# finished=false result=null build=12 url=...

jenkins-wait wait   'branch_wasaby_controls_26.6200/26.6211%2Fbugfix%2Fii.ivanov%2F123-task' 12 --interval 5m
jenkins-wait wait   '<job>' last                 # последняя сборка
jenkins-wait wait   '<job>' --after 12           # следующая после №12, до её окончания
jenkins-wait wait   '<job>' --after 12 --started # выйти, как только стартовала
jenkins-wait wait   'https://ci-platform.sbis.ru/job/…/12/'   # можно URL из браузера
```

Имя джоба — `jobFullName`: папки через `/`, слэши в имени ветки как `%2F` (в URL браузера они `%252F`).

| Код выхода | `wait` | `status` |
|---|---|---|
| 0 | SUCCESS (или стартовала при `--started`) | сборка завершена |
| 1 | завершилась не SUCCESS | ещё идёт / не стартовала |
| 2 | истёк `--timeout` (по умолчанию 4h) | — |
| 3 | `--max-errors` ошибок опроса подряд (VPN, токен) | ошибка опроса |
| 64 | ошибка аргументов или настроек | |

Последняя строка всегда машиночитаемая: `RESULT=SUCCESS build=12 url=...`.

**Для ИИ-агента** — запускать фоновой командой и смотреть результат только после выхода процесса.
Пока скрипт спит, токены не тратятся. Подробно — [AGENTS.md](AGENTS.md).

Вызов любого инструмента Jenkins MCP из консоли: `saby-tools jenkins tools/list`,
`saby-tools jenkins getBuild '{"jobFullName":"<job>","buildNumber":12}'`.

## Проверка

```bash
saby-tools doctor
```

Проверяет uv, Node.js, настройки, CA, доступность ci-platform.sbis.ru, s.tensor.ru и conv.tensor.ru и `whoAmI` в Jenkins MCP.
Тесты репозитория: `uv run --no-project --python 3.13 -m unittest discover -s tests`;
тесты saby-mcp: `cd saby-mcp && uv run --no-project --python 3.13 --with "mcp>=2.3,<3" python -m unittest test_server`.

## Структура

```
install.ps1, install.sh      установщики
bin/                         команды: saby-tools, jenkins-wait, saby-vpn, vpn-wait-down (+ .cmd для Windows)
tools/                       saby_tools.py (CLI), jenkins_mcp.py (клиент Jenkins MCP), jenkins_wait.py, sabycfg.py
saby-mcp/                    MCP-сервер задач Saby (копия YaleRU/saby-mcp, см. SOURCE.md)
vpn/linux/                   saby-vpn.sh, connect.py
vpn/windows/                 saby-vpn.ps1
skills/                      навыки для ИИ-агентов (saby-code-quality, saby-git, saby-wasaby-cli), ставятся в ~/.cursor/skills
config/                      примеры config.env / secrets.env без значений
tests/                       тесты без сети
AGENTS.md                    правила для ИИ-агентов
```

## Безопасность

- Репозиторий публичный: в нём нет и не должно быть паролей, токенов, `.ovpn`, сертификатов, ключей, cookies и сессий.
  `.gitignore` блокирует такие файлы, но перед коммитом всё равно смотрите `git diff --cached`.
- saby-tasks только читает. Jenkins MCP умеет и запускать/останавливать сборки — права те же, что у вашего пользователя Jenkins.
