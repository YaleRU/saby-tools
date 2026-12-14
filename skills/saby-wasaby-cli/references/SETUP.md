# wasaby-cli: установка, настройка и редкие сценарии

Подробности, которые нужны редко. Основное для сборки и тестов лежит в SKILL.md.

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

---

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

### Справочно: полное развёртывание окружения

Справочно: для обычной сборки и проверки изменений используй `buildProject`; `initDevEnv` выполняет полный старт окружения и внутри запускает сборку.

```bash
npx wasaby-cli initDevEnv
```
Выполняет `loadProject` + `buildProject` + `initTSEnv`, запускает демо-стенд и открывает разводящую страницу.

### Создать новый модуль

```bash
# Интерфейсный модуль (по умолчанию)
npx wasaby-cli createModule --path=client/MyModule

# Модуль с тестами (Jest, NodeJS)
npx wasaby-cli createModule --path=client/MyModuleUnit --type=test --environment=NodeJS

# Модуль с демо-примерами
npx wasaby-cli createModule --path=client/MyModuleDemo --type=demo
```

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

### Запустить демо-стенд

```bash
npx wasaby-cli startServer
```

Для эмуляции бизнес-логики в демо-примерах используй моки в `BLHandlers`.
Подробная инструкция: [`references/BL_MOCKS.md`](references/BL_MOCKS.md).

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

## Структура артефактов

По умолчанию результаты тестов и логи складываются в:
```
./wasaby-cli_artifacts/
  UnitTests/Tests/Jest/result/xunit-report.xml   # отчёт unit-тестов
  buildProject/builderConfig.json                # конфиг Builder, в т.ч. зависимости модулей
  buildProject/builderLogs/                      # логи и ошибки сборки
```

Изменить папку: `--artifactsDir=./my-artifacts` или в `wasaby-cli.config.json`.

### Запуск unit-тестов из WebStorm

- Run → Edit Configurations → Templates → Jest
- **Jest package**: путь до `wasaby-cli` из `node_modules`
- **Jest options**: `runUnitTests --ide=WebStorm`

### Jest падает в setupRequireJs

Если локальный Jest падает в `setupRequireJs`, проверьте `contents.json` в корне собранного приложения (`application`): после неполной сборки его может не быть. Скопируйте его из прошлой сборки. После обновления эталона размеров скопируйте новый `baseline.json` в `application`: тест читает копию из сборки.
