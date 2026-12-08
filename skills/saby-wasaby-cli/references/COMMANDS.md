# Справочник команд wasaby-cli

Справочник основных команд и параметров. Читай нужный раздел — не весь файл.

## Содержание

- [loadProject](#loadproject)
- [buildProject](#buildproject)
- [runUnitTests](#rununittests)
- [startServer](#startserver)
- [initTSEnv](#inittsenv)
- [initGitHooks](#initgithooks)
- [buildAutoDoc](#buildautodoc)
- [createModule](#createmodule)

---

## loadProject

Выкачивает репозитории с модулями, необходимыми для сборки проекта.

```bash
npx wasaby-cli loadProject
```

По умолчанию `wasaby-cli` работает на полном графе зависимостей от Module Manager. Если указан `repositories`, команды работают на обрезанном графе: зашитые в `wasaby-cli` репозитории + явно указанные репозитории.

Не используй `repositories` как обычную настройку. Добавляй его только после явного подтверждения пользователя и только для репозиториев с модулями, которые нужны конкретным unit-тестам или демо-примерам.

Минимальный пример формата после явного подтверждения пользователя:
```json
{
    "wasaby-cli": {
        "repositories": ["https://git.sbis.ru/sbis/name.git"]
    }
}
```

| Параметр | Тип | По умолчанию | Описание |
|---|---|---|---|
| `store` | String | `./store` | Папка, куда будет выкачен исходный код |
| `rc` | String | из `version` в `package.json` | Имя ветки по умолчанию для всех репозиториев |
| `rep` | String[] | — | Имена репозиториев, чьи модули считаются корневыми |
| `modules` | String[] | — | Имена модулей, которые будут корневыми |

---

## buildProject

Компилирует модули проекта через [Builder](https://git.sbis.ru/saby/builder).

Важно: не запускай второй `buildProject` в том же проекте/`workDir`, если уже идёт сборка или работает `buildProject --watcher`. Если watcher работает, параллельно можно запускать любые команды `wasaby-cli`, кроме второго `buildProject` или второго `buildProject --watcher`; после изменений дождись его успешной пересборки и не запускай отдельный `buildProject`. На Windows для `buildProject` нужны повышенные права, потому что Builder создаёт symlink.

Если сборка долгая и предстоит несколько итераций правок, предложи `buildProject --watcher`: он отслеживает изменения и обычно пересобирает проект на порядки быстрее полной ручной сборки.

Для любого `buildProject`, включая watcher, нужны параметры `copy` и `umd`. Если в `wasaby-cli.config.json` или секции `wasaby-cli` в `package.json` уже есть `"copy": true` и `"umd": true`, флаги можно не дублировать; если нет, добавляй `--copy --umd`. Не изменяй `package.json` только ради этих флагов без отдельного запроса.

```bash
npx wasaby-cli buildProject --copy --umd
npx wasaby-cli buildProject --watcher --copy --umd
npx wasaby-cli buildProject --release --copy --umd
```

| Параметр | Тип | По умолчанию | Описание |
|---|---|---|---|
| `store` | String | `./store` | Путь хранилища исходного кода |
| `rep` | String[] | — | Имена корневых репозиториев |
| `modules` | String[] | — | Имена корневых модулей |
| `workDir` | String | `./application` | Папка, куда будет собран проект |
| `builderCache` | String | `./build-ui` | Папка кеша сборщика |
| `copy` | Boolean | `false` | Копировать ресурсы (по умолчанию — симлинки) |
| `watcher` | Boolean | `false` | Запустить отслеживание изменений для пересборки на лету |
| `hotReload` | Boolean | `false` | Запустить сервер HotReload и отслеживание изменений |
| `hotReloadPort` | Number | авто | Порт для сервера HotReload (если занят — генерируется другой) |
| `release` | Boolean | `false` | Собрать в релиз режиме: пакеты + минификация |
| `localization` | String[] | — | Список кодов языков; первый — дефолтный (напр. `en`) |
| `countries` | String[] | — | Список кодов регионов (напр. `KZ`) |
| `logLevel` | String | `info` | Уровень логирования Builder |
| `umd` | Boolean | `false` | Собирать в UMD (по умолчанию AMD) |
| `inlineSourceMaps` | Boolean | `false` | Добавлять source map при сборке |
| `esVersion` | Number | `5` | Версия ECMAScript |
| `maxWorkers` | Number | кол-во ядер − 1 | Максимальное число воркеров Builder |
| `force` | Boolean | `false` | Игнорировать ошибки сборки ⚠️ не рекомендуется |

> **Для любой сборки и запуска unit-тестов**: обязательно используй `copy` и `umd` через флаги или конфиг.

---

## runUnitTests

Запускает unit-тесты проекта на Jest (версия зависит от версии wasaby-cli, в актуальных — Jest 30).

Перед тестами нужна актуальная сборка с `copy/umd`. Если `buildProject --watcher` запущен, дождись успешной пересборки и запускай `runUnitTests` без отдельного `buildProject`. Если watcher не запущен, сначала выполни `buildProject --copy --umd` или `buildProject`, если `copy/umd` уже заданы в конфиге.

Тесты ищутся в модулях, у которых в `.s3mod` есть тег `<test environment="NodeJS" framework="Jest" />`. Файлы тестов — `*.test.ts` / `*.test.js`.

```bash
npx wasaby-cli runUnitTests
npx wasaby-cli runUnitTests --testPathPatterns="MyModule"
npx wasaby-cli runUnitTests --testNamePattern="имя теста"
npx wasaby-cli runUnitTests --coverage
npx wasaby-cli runUnitTests --server
```

| Параметр | Тип | По умолчанию | Описание |
|---|---|---|---|
| `store` | String | `./store` | Путь до хранилища исходного кода |
| `workDir` | String | `./application` | Папка, где искать модули с тестами |
| `rep` | String[] | — | Имена репозиториев для тестирования |
| `modules` | String[] | — | Имена конкретных модулей для тестирования |
| `ide` | String | — | Запуск из IDE: принимает значение `WebStorm` |
| `grep` | String | — | Маска для Mocha |
| `testPathPatterns` | String | — | Маска пути для Jest. В версиях на Jest 29 — `testPathPattern` |
| `testNamePattern` | String | — | Маска имени теста для Jest |
| `server` | Boolean | `false` | Запустить только сервер, не выполнять тесты |
| `coverage` | Boolean | `false` | Сгенерировать отчёт покрытия |
| `coveredModules` | String[] | все зависимые | Модули для построения покрытия (только Mocha) |

### Запуск из WebStorm

1. Run → Edit Configurations → Templates → Jest
2. **Jest package**: путь до `wasaby-cli` из `node_modules`
3. **Jest options**: `runUnitTests --ide=WebStorm`
4. Сохрани конфигурацию — она применится ко всем Jest-тестам, запущенным из файла

---

## startServer

Запускает демо-стенд на Express. Предварительно запускает `buildDemoIndex`.

По умолчанию стенд поднимается на порту `1024`; если занят — выбирается свободный.

```bash
npx wasaby-cli startServer
npx wasaby-cli startServer --https
```

| Параметр | Тип | По умолчанию | Описание |
|---|---|---|---|
| `workDir` | String | `./application` | Папка со скомпилированным проектом (статика сервера) |
| `https` | Boolean | `false` | Включить HTTPS |
| `browserCache` | Boolean | `false` | Включить кеширование браузера |
| `watcher` | Boolean | `false` | Запустить вотчер ресурсов стенда |

### Правила оформления модуля с демо-примерами

1. Имя TS-файла контрола совпадает с именем папки или равно `Index.ts`
2. В WML не использовать `SbisEnvUI.Bootstrap` и `Router/router:Reference`
3. Исходные файлы — только в отдельных папках (не в корне модуля)

```
Examples-demo/
  Button/
    Button.ts
    Button.less
  Header/
    Index.ts
  Examples-demo.s3mod
```

### Эмуляция бизнес-логики (BLHandlers)

Подробная инструкция по мокам бизнес-логики для демо-примеров: [BL_MOCKS.md](BL_MOCKS.md).

---

## initTSEnv

Настраивает TypeScript-окружение: устанавливает ESLint, Stylelint, Prettier, генерирует `tsconfig`.

Версии: TypeScript 5.3.3 · ESLint 8.57.0 · Stylelint 15.11.0 · Prettier 3.0.3

```bash
npx wasaby-cli initTSEnv
```

| Параметр | Тип | По умолчанию | Описание |
|---|---|---|---|
| `store` | String | `./store` | Путь до хранилища; по нему строится секция `paths` в `tsconfig` |

---

## initGitHooks

Инициализирует локальные git-хуки от wasaby-cli. Доступно только при использовании wasaby-cli внутри репозитория.

```bash
npx wasaby-cli initGitHooks
npx wasaby-cli initGitHooks --hookNames=pre-commit,pre-push
```

| Параметр | Тип | По умолчанию | Описание |
|---|---|---|---|
| `hookNames` | String[] | `["pre-commit"]` | Хуки для установки: `pre-commit`, `pre-push` |

---

## buildAutoDoc

Собирает автодокументацию по модулям репозитория; разворачивает интерфейс как на wi.sbis.ru.

```bash
npx wasaby-cli buildAutoDoc --rootReps=https://git.sbis.ru/sbis/name.git
npx wasaby-cli buildAutoDoc --modules=MyModule --dry
```

| Параметр | Тип | Описание |
|---|---|---|
| `--rootReps <urls...>` | String[] | URL-ы репозиториев; документация собирается по всем их модулям |
| `--modules <names...>` | String[] | Имена модулей для документации |
| `--dry` | Boolean | Только валидация, без записи на диск |
| `--logLevel <value>` | String | Минимальный уровень: `critical`, `error`, `warning` |
| `--cpuLimit <number>` | Number | Макс. количество ядер |
| `--colors [boolean]` | Boolean | Управление цветом диагностических сообщений |
| `--noStandRebuild` | — | Не выполнять пересборку стенда, если уже собран |
| `--noKaizenLoad` | — | Не загружать дерево участков Кайдзен |
| `--force` | — | Игнорировать ошибки ⚠️ не рекомендуется |
| `--reporter <format>` | String | Формат отчёта: `text`, `xml`, `json` |
| `--port <number>` | Number | Порт локального стенда автодокументации |

---

## runPreCommitHook

Отладочная/внутренняя команда для обработчиков pre-commit хука. Агенту не запускать и не предлагать её пользователю; раздел нужен только для распознавания параметров в логах или конфигурации.

| Параметр | Тип | Описание |
|---|---|---|
| `preCommitHooks` | String[] | Список обработчиков для запуска |

Доступные обработчики:

| Обработчик | Расширения |
|---|---|
| `ESLint` | `.ts`, `.js`, `.tsx`, `.jsx` |
| `Stylelint` | `.css`, `.less` |
| `Prettier` | `.ts`, `.js`, `.tsx`, `.jsx`, `.css`, `.less` |
| `AmbiguousNames` | `.ts`, `.js`, `.tsx`, `.jsx`, `.css`, `.less`, `.wml` |

---

## runPrePushHook

Отладочная/внутренняя команда для задач pre-push хука. Агенту не запускать и не предлагать её пользователю; раздел нужен только для распознавания параметров в логах или конфигурации.

| Параметр | Тип | Описание |
|---|---|---|
| `tasks` | String[] | Список задач для выполнения |

Доступные задачи:

| Задача | Действие |
|---|---|
| `units` | Внутренне вызывает `runUnitTests` (Jest — только по изменённым файлам через `--findRelatedTests`) |
| `load` | Внутренне вызывает `loadProject` |
| `build` | Внутренне вызывает `buildProject` |

---

## runLinters

Команда актуальна только внутри сборочных сценариев. Агенту не запускать её как самостоятельную проверку и не предлагать пользователю; раздел нужен только для распознавания параметров в логах или конфигурации.

| Параметр | Тип | По умолчанию | Описание |
|---|---|---|---|
| `store` | String | `./store` | Путь до хранилища; по нему строится секция `paths` в `tsconfig` |
| `files` | String[] | — | Список файлов для проверки |
| `linters` | String[] | все | Список линтеров: `ESLint`, `Stylelint`, `Prettier`, `AmbiguousNames` |

---

## createModule

Создаёт новый интерфейсный модуль (папка + одноимённый `.s3mod`).

```bash
npx wasaby-cli createModule --path=client/MyModule
npx wasaby-cli createModule --path=client/MyModuleUnit --type=test --environment=NodeJS
npx wasaby-cli createModule --path=client/MyModuleDemo --type=demo
```

| Параметр | Тип | По умолчанию | Описание |
|---|---|---|---|
| `path` | String | — | Путь до создаваемого модуля |
| `type` | String | `ui` | Тип модуля: `ui`, `test`, `demo` |
| `environment` | String | `NodeJS` | Окружение для тестов: `NodeJS` (Jest) |
| `kaizen` | String | — | Идентификатор кайдзена |
| `responsible` | String | — | ФИО ответственного |
| `responsibleId` | String | — | Идентификатор ответственного |
| `package` | String | — | Имя npm-пакета, к которому относится модуль |
| `enableAutodoc` | Boolean | `false` | Включить сборку автодокументации (не работает для `test` и `demo`) |
