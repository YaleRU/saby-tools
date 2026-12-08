# Инструкция для ИИ-агентов (Cursor, Grok Bot и т.п.)

## Ожидание сборки Jenkins — не опрашивать самому

Не проверяйте сборку в цикле своими вызовами: каждый опрос тратит токены. Запустите
`jenkins-wait` **фоновой командой** и смотрите результат **только после того, как процесс завершился**.
Пока скрипт спит между опросами, токены не тратятся; завершение фоновой команды будит агента.

```bash
# конкретная сборка (интервал опроса 5 минут, максимум 4 часа)
jenkins-wait wait 'folder/job%2Fbranch' 12 --interval 5m --timeout 4h -q
# последняя сборка джоба
jenkins-wait wait 'folder/job%2Fbranch' last -q
# следующая сборка после №12 (например, после пуша)
jenkins-wait wait 'folder/job%2Fbranch' --after 12 -q
# можно передать URL сборки из браузера
jenkins-wait wait 'https://ci-platform.sbis.ru/job/folder/job/job%252Fbranch/12/' -q
```

Разовая проверка (одна строка, без ожидания): `jenkins-wait status JOB [BUILD|last]` →
`finished=true result=SUCCESS build=12 url=...` (exit 0) или `finished=false ...` (exit 1).

Коды выхода `wait`: `0` SUCCESS, `1` завершилась не SUCCESS (FAILURE/UNSTABLE/ABORTED),
`2` истёк `--timeout`, `3` много ошибок опроса подряд (VPN/токен), `64` ошибка аргументов.
Последняя строка вывода: `RESULT=<итог> build=<N> url=<...>`.

После выхода: при `0` — сообщите итог; при `1` — тогда уже читайте лог (`saby-tools jenkins getBuildLog '{...}'`
или `searchBuildLog`); при `2`/`3` — проверьте `saby-tools doctor`, при необходимости перезапустите ожидание.
Не читайте лог и не смотрите git, пока сборка идёт.

## Прочее

- Секреты (пароли, токены, .ovpn, сертификаты) лежат только в каталоге пользователя (`saby-tools paths`).
  Не печатайте их, не кладите в репозиторий и в mcp.json.
- Сеть Тензора (Jenkins, s.tensor.ru) доступна только через VPN. Перед работой: `saby-tools doctor`.
- VPN на Linux: `saby-vpn up` → при `need_otp` спросить у пользователя одноразовый код → `saby-vpn otp <код>` → `saby-vpn wait`.
