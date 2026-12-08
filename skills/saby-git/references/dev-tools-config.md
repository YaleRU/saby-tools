# Конфигурация dev-tools (пересказ docs/configuration.md)

Источник: git.sbis.ru/sbis/dev-tools, rc-27.1000, 5a3a2d9. Формат: JSON или JS-файл. Относительные пути считаются от файла конфигурации.

## Запуск

| Команда | Что делает |
|---|---|
| `node cli.js --config=PATH` | первый запуск |
| `... --retry` | продолжить только незавершённые задачи |
| `... --ci` | режим CI |
| `... --no-colors` | без цвета |

Подготовка: `git clone git@git.sbis.ru:sbis/dev-tools.git`, `npm install`, `npm run test`.

## Секции

`system` (обязательна)
- `rootDir` — рабочая директория (обязательно). `cacheDir`, `logsDir`, `storageDir` по умолчанию внутри `rootDir` (`cache`, `logs`, `storage`).
- `maxParallelTasks` — сколько репозиториев параллельно, `0` = число ядер.

`repositories` (обязательна)
- `input` — массив URL (`https://git.sbis.ru/x/y.git`, `git@git.sbis.ru:x/y.git`) или путь к JSON: массив URL либо результат поиска на s.tensor.ru.
- `exclude` — то же, что исключить.
- `clone` — `full` (по умолчанию), `partial` (blobless; коммит и пуш работают), `shallow` (одна ветка, глубина 1; `autoUpdate`, `commit`, `push` недоступны).
- `autoUpdate` — по умолчанию `true`: `reset + clean + fetch + checkout` перед обработкой.
- `rcBranch` — обязательна, например `rc-26.6211`. Правило выбора фактической ветки — в SKILL.md.
- `workBranch` — имя рабочей ветки без номера RC.
- `commit.message` — включает коммит изменений.
- `push` — по умолчанию `false`.
- `autoRemove` — удалить репозиторий после успешной обработки, по умолчанию `false`.

`online.sbis.ru` (нужна для MR и задач)
- `credentials.login`, `credentials.password` — вход в online.saby.ru (код из SMS или PUSH утилита спросит в консоли).
- `document` — ссылка на задачу-основание (`.../doc/<guid>` или с `guid=`). К ней прикрепляются созданные документы.
- `createDocument`:
  - `type: "MergeRequest"`, необязательно `milestone` (имя вехи вручную) и `whatToTest` (текст поля «Что тестировать»);
  - `type: "TaskToDevelopment"`, обязательно `text` с подстановками `${ModuleName}`, `${Repository}`, `${FilesList}`, необязательно `milestone`.

`script`
- `target` — имя скрипта из `scripts/`, например `builtin/manual`, `builtin/replaceDependencies`, `builtin/collectFiles`.
- `options` — опции скрипта.

## Встроенные скрипты (`scripts/builtin`)

| Скрипт | Что делает |
|---|---|
| `manual` | подготовить репозитории, подождать ручной правки (`action: pause` → `resume`), закоммитить, создать MR |
| `replaceDependencies` | заменить зависимости в TS, JS, WML при переносе, объединении или разбиении библиотек. Опция `operations`: `"Старый/lib": "Новый/lib"`; для объединения без смены имён экспорта есть другие формы, см. `docs/replace-dependencies.md` оригинала |
| `collectFiles` | собрать список файлов по расширениям, подстрокам и функции-фильтру; вместе с `createDocument.type = TaskToDevelopment` создаёт задачи в разработку |
| `auditUiModules`, `disableLinters`, `generateCSSModulesNames`, `npmProtocol`, `replaceCSSClassnames` | есть в репозитории, назначение по названиям; не проверялись |

Собственный скрипт: файл в `scripts/`, ленивая регистрация в `scripts/index.js`, экспорт `async (options, config) => async (repository, environment) => {...}`. Шаблон: `docs/script.js`, API файлов и XML: `docs/dev-files.md`, `docs/dev-xml.md`.

## Типичные ошибки

1. `detected dubious ownership` — `git config --global --add safe.directory "*"` на время работы, потом `git config --global --fixed-value --unset safe.directory "*"`.
2. Windows: «репозиторий содержит изменённые файлы, учёт регистра» — файлы с именами, различающимися регистром. Исключить репозиторий (`exclude`), обработать на Linux или включить регистрозависимость для папки (`fsutil.exe file setCaseSensitiveInfo <path> enable`, нужен WSL, PowerShell от администратора).
3. Задача упала или остановлена — устранить причину и запустить с `--retry`. При перезапуске нельзя менять `system.rootDir`, `cacheDir`, `storageDir`; нельзя менять, добавлять или удалять `autoUpdate`, `commit`, `push`, `autoRemove`; нельзя добавлять или удалять `workBranch`, `commit`, `createDocument` (и менять его `type`), `script` (и менять `target`).

## Отбор репозиториев при поиске через GitLab

Оригинал сам отбрасывает: личные (владелец не `root`), приватные, удалённые (`delete/`), служебные (`autotests/`, `sbis-ci/`, `performance/`, `monitoring-instruments/`),
архивные, без тегов и из чёрного списка (`sbis3-cdn`, `dev-tools`, `jinnee`, `online-inside-sm`, `stan`, `online-inside`, `applied-code-storage`).
