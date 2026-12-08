---
name: saby-wasaby-cli
description: Руководство по работе с утилитой wasaby-cli для разработки приложений на фреймворке Wasaby в экосистеме Saby. Используй этот скилл при установке wasaby-cli, запуске сборки проекта, выкачивании зависимостей, запуске unit-тестов, настройке TypeScript-окружения, git-хуков, демо-стенда или автодокументации. Ключевые слова wasaby-cli, wasaby, saby, loadProject, buildProject, runUnitTests, startServer, initTSEnv, initGitHooks, buildAutoDoc, createModule, s3mod, сборка, тесты, демо-стенд.
---

# Saby Wasaby CLI — утилита для разработки на Wasaby

Источник: git.sbis.ru/on.elifantev/saby-skills (master acd9633), навык saby-wasaby-cli. Текст оригинала не менялся, кроме раздела «Из практики локального стенда» в конце файла (источник: ea.rodionov1/skills, saby-local-stand, 74ab0be). Обновлять вручную при изменении оригинала.

## Когда использовать

- Нужно выкачать репозитории зависимостей проекта (`loadProject`)
- Нужно собрать проект (`buildProject`)
- Нужно запустить unit-тесты (`runUnitTests`)
- Нужно запустить демо-стенд (`startServer`)
- Нужно настроить TypeScript, ESLint, Stylelint, Prettier (`initTSEnv`)
- Нужно инициализировать git-хуки (`initGitHooks`)
- Нужно создать новый интерфейсный модуль (`createModule`)
- Нужно собрать автодокументацию (`buildAutoDoc`)
- Вопросы о параметрах конфигурации `wasaby-cli.config.json` или секции `wasaby-cli` в `package.json`

## Когда НЕ использовать

- Написание кода самих тестов — используй скилл `saby-unit-frontend`
- Платформенные автотесты (ATF, репозиторий `platform_tests`, `runIntegrationTest`) —
  используй скилл `saby-frontend-platform-tests`
- Настройка CI/CD пайплайнов (Jenkins, GitLab CI) без прямого отношения к wasaby-cli
- Разработка расширений или плагинов для Builder — отдельный инструмент

---

## Установка

```bash
npm install git+ssh://git@git.sbis.ru:saby/wasaby-cli.git#rc-[version] --save-dev
```

---

## Способы передачи параметров (приоритет по убыванию)

1. **Аргумент командной строки**: `--param=value`
2. **JSON-конфиг**: `wasaby-cli.config.json` в текущей папке (или `--config=path/to/file.json`)
3. **`package.json`**: секция `wasaby-cli`

```json
{
    "wasaby-cli": {
        "workDir": "./application",
        "modules": ["MyModule"],
        "copy": true,
        "umd": true
    }
}
```

---

## Общие параметры всех команд

| Параметр | Тип | По умолчанию | Описание |
|---|---|---|---|
| `consoleLevel` | String | `info` | Уровень логирования: `error`, `info`, `debug` |
| `artifactsDir` | String | `./wasaby-cli_artifacts` | Папка для логов и результатов тестов |

---

## Ключевые сценарии

### Важные правила запуска

- Не запускай одну и ту же пользовательскую команду `wasaby-cli` параллельно в одном проекте/`workDir`.
- Если работает `buildProject --watcher`, можно параллельно запускать любые команды `wasaby-cli`, кроме второго `buildProject` или второго `buildProject --watcher`. После изменений дождись успешной пересборки watcher и не запускай перед проверкой отдельный `buildProject`.
- `runUnitTests` можно запускать при активном `buildProject --watcher` после успешной пересборки. Это не считается второй сборкой.
- Для любого `buildProject`, включая `buildProject --watcher`, нужны параметры `copy` и `umd`. Если в `wasaby-cli.config.json` или секции `wasaby-cli` в `package.json` уже есть `"copy": true` и `"umd": true`, флаги можно не дублировать в команде; если нет, добавляй `--copy --umd`. Не изменяй `package.json` только ради этих флагов без отдельного запроса.
- На Windows для `buildProject` запрашивай повышенные права: Builder создаёт symlink.

---

### Выкачать зависимости и собрать проект

```bash
npx wasaby-cli loadProject
npx wasaby-cli buildProject --copy --umd
```

Зависимости модулей (`<depends>` из `.s3mod`) wasaby-cli берёт из кэша `wasaby-cli_artifacts/store/_repos/store.json` и `metainfo.json`, который обновляет только `loadProject`. После изменения `<depends>` в любом `.s3mod` сначала выполни `loadProject`, иначе `buildProject` не увидит правку и может упасть с ошибкой «не хватает зависимостей». Применённые зависимости видны в `wasaby-cli_artifacts/buildProject/builderConfig.json`.

Проверяй код возврата сборки: при `Wasaby-cli exit code: 2` (например, из-за TS-ошибок или ошибок в `.s3mod`) `application/` не обновляется, и следующие `runUnitTests` идут по старому коду. Ошибки ищи по `[ERROR]` в выводе или в `wasaby-cli_artifacts/buildProject/builderLogs/`.

`repositories` не добавляют по умолчанию и не предлагают как обычный способ настройки. Обсуждай его только если пользователь сам просит настроить `repositories`, сообщает о нехватке памяти при сборке или о недостающем модуле для unit-тестов/демо. Добавляй только после явного подтверждения пользователя и только репозитории с нужными модулями.

Сборка с watcher:
```bash
npx wasaby-cli buildProject --watcher --copy --umd
```

Если сборка занимает много времени и ожидается несколько итераций правок, предложи `buildProject --watcher`: первая сборка занимает обычное время, зато последующие пересборки после изменений обычно на порядки быстрее полной ручной сборки. Пока watcher работает, не запускай отдельный `buildProject`.

Если в конфиге проекта уже заданы `"copy": true` и `"umd": true`, можно запускать короче: `buildProject` или `buildProject --watcher`.

---

### Справочно: полное развёртывание окружения

Справочно: для обычной сборки и проверки изменений используй `buildProject`; `initDevEnv` выполняет полный старт окружения и внутри запускает сборку.

```bash
npx wasaby-cli initDevEnv
```
Выполняет `loadProject` + `buildProject` + `initTSEnv`, запускает демо-стенд и открывает разводящую страницу.

---

### Запустить unit-тесты

После изменения исходников перед `runUnitTests` нужна актуальная сборка с `copy/umd`.

- Если `buildProject --watcher` запущен, дождись его успешной пересборки и запускай тесты.
- Если `buildProject --watcher` не запущен, перед тестами выполни сборку с `copy/umd`:

```bash
npx wasaby-cli buildProject --copy --umd
```

```bash
# Все тесты
npx wasaby-cli runUnitTests

# По маске имени теста
npx wasaby-cli runUnitTests --testNamePattern="имя теста"

# По маске пути (в версиях wasaby-cli на Jest 30 флаг называется --testPathPatterns;
# старый --testPathPattern падает с "unknown option")
npx wasaby-cli runUnitTests --testPathPatterns="MyModule"

# С отчётом о покрытии
npx wasaby-cli runUnitTests --coverage

# Только сервер (без выполнения тестов)
npx wasaby-cli runUnitTests --server
```

`runUnitTests` не выводит в консоль, сколько тестов прошло и упало, и завершается с кодом 0 даже при падениях. Результат смотри в отчёте `wasaby-cli_artifacts/UnitTests/Tests/Jest/result/xunit-report.xml`: атрибуты `tests` и `failures` у `<testsuite>`, текст ошибок — в `<failure>`. Проверь дату отчёта и наличие своих тестов в нём.

**Запуск из WebStorm:**
- Run → Edit Configurations → Templates → Jest
- **Jest package**: путь до `wasaby-cli` из `node_modules`
- **Jest options**: `runUnitTests --ide=WebStorm`

---

### Создать новый модуль

```bash
# Интерфейсный модуль (по умолчанию)
npx wasaby-cli createModule --path=client/MyModule

# Модуль с тестами (Jest, NodeJS)
npx wasaby-cli createModule --path=client/MyModuleUnit --type=test --environment=NodeJS

# Модуль с демо-примерами
npx wasaby-cli createModule --path=client/MyModuleDemo --type=demo
```

---

### Настроить TypeScript / ESLint

```bash
npx wasaby-cli initTSEnv
npx wasaby-cli initGitHooks
```

Повысить приоритет правила ESLint (только локально):
```json
{
    "wasaby-cli": {
        "ESLint": {
            ".ts": { "react-hooks/exhaustive-deps": "error" }
        }
    }
}
```

---

### Запустить демо-стенд

```bash
npx wasaby-cli startServer
```

Для эмуляции бизнес-логики в демо-примерах используй моки в `BLHandlers`.
Подробная инструкция: [`references/BL_MOCKS.md`](references/BL_MOCKS.md).

---

## Справочник команд и параметров

Справочник основных команд и параметров: [`references/COMMANDS.md`](references/COMMANDS.md)

Разделы:
- [loadProject](references/COMMANDS.md#loadproject)
- [buildProject](references/COMMANDS.md#buildproject)
- [runUnitTests](references/COMMANDS.md#rununittests)
- [startServer](references/COMMANDS.md#startserver)
- [initTSEnv](references/COMMANDS.md#inittsenv)
- [initGitHooks](references/COMMANDS.md#initgithooks)
- [buildAutoDoc](references/COMMANDS.md#buildautodoc)
- [createModule](references/COMMANDS.md#createmodule)

---

## Структура артефактов

По умолчанию результаты тестов и логи складываются в:
```
./wasaby-cli_artifacts/
  UnitTests/Tests/Jest/result/xunit-report.xml   # отчёт unit-тестов
  buildProject/builderConfig.json                # конфиг Builder, в т.ч. зависимости модулей
  buildProject/builderLogs/                      # логи и ошибки сборки
```

Изменить папку: `--artifactsDir=./my-artifacts` или в `wasaby-cli.config.json`.

---

## Из практики локального стенда

Правила из скриптов локального стенда (saby-local-stand, личный репозиторий ea.rodionov1/skills, коммит 74ab0be). Скрипты не копировались, здесь только выводы.

### Экономный запуск Jest

Перед тестами по области кода переведите маски путей в `--testPathPatterns`: уберите хвост `/*` и `*`, склейте несколько масок через `|`. Например, `Controls-ListsUnit/*` и `Controls-DataEnvUnit/newLists/*` превращаются в `Controls-ListsUnit|Controls-DataEnvUnit/newLists`. Полный набор без паттернов гонять не нужно. Параметры, которыми гоняли студию и которые не давали Jest зависать по памяти:

```bash
npx wasaby-cli runUnitTests --testPathPatterns="Controls-ListsUnit|Controls-DataEnvUnit/newLists" \
  --report=console --verbose --maxWorkers=2 --workerIdleMemoryLimit=512MB
```

Красными считайте только строки Jest `FAIL`. Строки stderr вроде `Error: ...` из логов приложения провалом теста не являются. Красный тест в файлах, которых вы не касались, не повод откатывать свою правку: сообщите о нём отдельно.

### Не запускать вторую сборку при живом watcher

1. Перед `buildProject --watcher` проверьте, не работает ли уже процесс watcher (`buildOnChangeWatcher`). Если работает, используйте его и второй не стартуйте.
2. Пока watcher жив, не запускайте ни второй `buildProject`, ни одноразовую сборку.
3. Watcher не проверяет типы всего проекта. Проверку типов (`tsc`) запускайте отдельной командой после правок и не вместе со вторым watcher.
4. Перед `startServer` откройте `http://localhost:777`. Если стенд отвечает, сервер уже работает, второй запуск не нужен. Если нет, запускайте `startServer` отдельным процессом и ждите ответа до трёх минут.

### Продуктовая ошибка или ошибка окружения

Прежде чем что-то чистить, определите, чья это ошибка.

| Признак в сообщении | Класс | Что делать |
|---|---|---|
| `error TS1234` (ошибка TypeScript) | продукт | Чинить код |
| `Cannot find module ... application/`, `Failed to load JavaScript module`, падение `buildProject` | продукт | Чинить код: сборка не прошла из-за правки |
| `ENOENT`, `npm ERR!`, нет `node_modules`, падение `loadProject` | окружение, испорченное хранилище | Очистить деревья сборки и поставить заново (см. ниже) |
| `permission denied`, `ECONNREFUSED`, сбой `git`, сеть | окружение, доступ | Проверить VPN, права и сеть, код не трогать |

Очистка при испорченном окружении: удалить `application/`, `wasaby-cli_artifacts/`, `build-ui/`, `node_modules/` и `package-lock.json`, затем `npm install`, `loadProject`, `initTSEnv`. Исходники продукта при этом не удаляются. Не очищайте окружение ради ошибки компиляции: это ошибка продукта, и очистка её не исправит. Если `wasaby-cli_artifacts` или `node_modules` просто отсутствуют (новая копия репозитория), это тоже окружение: сначала поставьте зависимости.
