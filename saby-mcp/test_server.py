# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "mcp>=2.3,<3",
# ]
# ///
"""Offline tests for Saby request bodies and response parsing.

No network. A scripted transport returns canned JSON-RPC envelopes.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import server
from mcp.server.mcpserver.exceptions import ToolError
from server import (
    PAGE_SIZE,
    READ_ONLY_METHODS,
    SABY_TZ,
    SabyApiError,
    SabyAuthError,
    SabyClient,
    SabyCodeRequired,
    SabyConfig,
    clip,
    iso_moment,
    rich_text_plain,
)


def config(**env: str) -> SabyConfig:
    base = {
        "SABY_LOGIN": "ivan",
        "SABY_PASSWORD": "secret-pass",
        "SABY_BASE_URL": "https://online.saby.ru",
    }
    base.update(env)
    return SabyConfig.from_env(base)


class ScriptedTransport:
    def __init__(self, script: list[tuple[int, Any]]) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []

    def post(self, url: str, body: dict[str, Any], headers: dict[str, str]) -> tuple[int, Any]:
        self.calls.append({"url": url, "body": body, "headers": dict(headers)})
        if not self.script:
            raise AssertionError(f"unexpected call to {body.get('method')}")
        return self.script.pop(0)


def envelope(result: Any, status: int = 200) -> tuple[int, Any]:
    return status, {"jsonrpc": "2.0", "result": result, "id": 1}


def document(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "Идентификатор": "doc-1",
        "Название": "Починить отчёт",
        "Номер": "42",
        "Тип": "СлужЗап",
        "Удален": "Нет",
        "Срок": "10.12.2026",
        "ДатаВремяСоздания": "01.12.2026 09.00.00",
        "Примечание": "падает выгрузка",
        "Состояние": {"Код": "10", "Название": "В обработке"},
        "Автор": {"Фамилия": "Петров", "Имя": "Пётр", "Отчество": "Петрович"},
        "Ответственный": {"Фамилия": "Сидоров", "Имя": "Сидор"},
        "Регламент": {"Название": "Задача"},
        "СсылкаДляНашаОрганизация": "https://online.saby.ru/opendoc.html?guid=doc-1",
        "Расширение": {"Важность": "Высокая"},
        "Событие": [
            {
                "ДатаВремя": "06.12.2026 11.05.00",
                "Название": "Комментарий",
                "Идентификатор": "evt-1",
                "Комментарий": "смотрю логи",
                "Исполнитель": {"Фамилия": "Иванов", "Имя": "Иван", "Отчество": "Иванович"},
            }
        ],
        "Вложение": [
            {
                "Идентификатор": "file-1",
                "Название": "Задача.xml",
                "Служебный": "Нет",
                "Файл": {"Имя": "Задача.xml", "Ссылка": "https://online.saby.ru/file/1"},
            }
        ],
    }
    base.update(overrides)
    return base


def client_with(script: list[tuple[int, Any]], **env: str) -> tuple[SabyClient, ScriptedTransport]:
    transport = ScriptedTransport(script)
    client = SabyClient(config(**env), transport)
    client.session_id = "sid-existing"
    return client, transport


class ConfigTests(unittest.TestCase):
    def test_missing_credentials_name_both_variables(self) -> None:
        with self.assertRaises(SabyAuthError) as caught:
            SabyConfig.from_env({})
        text = str(caught.exception)
        self.assertIn("SABY_LOGIN", text)
        self.assertIn("SABY_PASSWORD", text)

    def test_urls_and_optional_account(self) -> None:
        cfg = SabyConfig.from_env(
            {
                "SABY_LOGIN": "ivan",
                "SABY_PASSWORD": "secret-pass",
                "SABY_BASE_URL": "https://online.sbis.ru/",
                "SABY_ACCOUNT": " 900 ",
                "SABY_TASK_DOC_TYPE": "СлужЗап",
            }
        )
        self.assertEqual(cfg.base_url, "https://online.sbis.ru")
        self.assertEqual(cfg.auth_url, "https://online.sbis.ru/auth/service/")
        self.assertEqual(cfg.service_url, "https://online.sbis.ru/service/?srv=1")
        self.assertEqual(cfg.account, "900")

    def test_bad_base_url(self) -> None:
        with self.assertRaises(SabyApiError):
            SabyConfig.from_env(
                {"SABY_LOGIN": "ivan", "SABY_PASSWORD": "x", "SABY_BASE_URL": "online.saby.ru"}
            )


class AuthTests(unittest.TestCase):
    def test_auth_request_shape_and_session_header(self) -> None:
        transport = ScriptedTransport(
            [
                envelope("sid-1"),
                envelope({"Документ": [document()], "Навигация": {"ЕстьЕще": "Нет"}}),
            ]
        )
        client = SabyClient(config(SABY_ACCOUNT="42"), transport)
        result = client.list_my_tasks_legacy(limit=5)
        self.assertEqual(result["count"], 1)
        auth, service = transport.calls
        self.assertEqual(auth["url"], "https://online.saby.ru/auth/service/")
        self.assertNotIn("X-SBISSessionID", auth["headers"])
        self.assertEqual(auth["body"]["jsonrpc"], "2.0")
        self.assertEqual(auth["body"]["method"], "СБИС.Аутентифицировать")
        self.assertEqual(
            auth["body"]["params"],
            {"Параметр": {"Логин": "ivan", "Пароль": "secret-pass", "НомерАккаунта": "42"}},
        )
        self.assertEqual(auth["headers"]["Content-Type"], "application/json-rpc;charset=utf-8")
        self.assertEqual(service["headers"]["X-SBISSessionID"], "sid-1")
        self.assertEqual(service["url"], "https://online.saby.ru/service/?srv=1")
        self.assertNotIn("secret-pass", str(service["body"]))

    def test_auth_error_hides_password(self) -> None:
        transport = ScriptedTransport(
            [
                (
                    200,
                    {
                        "jsonrpc": "2.0",
                        "error": {
                            "code": -32000,
                            "message": "Неверный логин или пароль secret-pass",
                            "details": "проверьте secret-pass",
                        },
                        "id": 1,
                    },
                )
            ]
        )
        client = SabyClient(config(), transport)
        with self.assertRaises(SabyAuthError) as caught:
            client.list_my_tasks_legacy(limit=1)
        text = str(caught.exception)
        self.assertIn("Saby authentication failed", text)
        self.assertIn("-32000", text)
        self.assertNotIn("secret-pass", text)
        self.assertIn("***", text)
        self.assertEqual(len(transport.calls), 1)

    def test_non_string_session_is_an_auth_error(self) -> None:
        transport = ScriptedTransport([envelope({"ИдентификаторСессии": "sid"})])
        client = SabyClient(config(), transport)
        with self.assertRaises(SabyAuthError) as caught:
            client.list_my_tasks_legacy(limit=1)
        self.assertIn("session id string", str(caught.exception))


class SessionTests(unittest.TestCase):
    def test_http_401_reauthenticates_once(self) -> None:
        transport = ScriptedTransport(
            [
                (401, "Not authorized"),
                envelope("sid-new"),
                envelope({"Документ": [document()], "Навигация": {"ЕстьЕще": "Нет"}}),
            ]
        )
        client = SabyClient(config(), transport)
        client.session_id = "sid-old"
        result = client.list_my_tasks_legacy(limit=5)
        self.assertEqual(result["tasks"][0]["id"], "doc-1")
        self.assertEqual(transport.calls[0]["headers"]["X-SBISSessionID"], "sid-old")
        self.assertEqual(transport.calls[1]["body"]["method"], "СБИС.Аутентифицировать")
        self.assertNotIn("X-SBISSessionID", transport.calls[1]["headers"])
        self.assertEqual(transport.calls[2]["headers"]["X-SBISSessionID"], "sid-new")
        self.assertEqual(len(transport.calls), 3)

    def test_second_401_stops(self) -> None:
        transport = ScriptedTransport(
            [
                (401, "Not authorized"),
                envelope("sid-new"),
                (401, "Not authorized"),
            ]
        )
        client = SabyClient(config(), transport)
        client.session_id = "sid-old"
        with self.assertRaises(SabyAuthError) as caught:
            client.list_my_tasks_legacy(limit=5)
        self.assertIn("did not help", str(caught.exception))
        self.assertEqual(len(transport.calls), 3)

    def test_authorization_wording_in_jsonrpc_error_renews_session(self) -> None:
        transport = ScriptedTransport(
            [
                (
                    200,
                    {
                        "jsonrpc": "2.0",
                        "error": {"code": 401, "message": "Необходима авторизация"},
                        "id": 1,
                    },
                ),
                envelope("sid-new"),
                envelope({"Документ": [], "Навигация": {"ЕстьЕще": "Нет"}}),
            ]
        )
        client = SabyClient(config(), transport)
        client.session_id = "sid-old"
        result = client.list_my_tasks_legacy(limit=5)
        self.assertEqual(result["tasks"], [])
        self.assertEqual(transport.calls[2]["headers"]["X-SBISSessionID"], "sid-new")


class ListTests(unittest.TestCase):
    def test_request_and_parsed_fields(self) -> None:
        client, transport = client_with(
            [envelope({"Документ": [document()], "Навигация": {"ЕстьЕще": "Да", "РазмерСтраницы": "50"}})]
        )
        result = client.list_my_tasks_legacy(limit=5)
        body = transport.calls[0]["body"]
        self.assertEqual(body["method"], "СБИС.СписокЗадач")
        filt = body["params"]["Фильтр"]
        self.assertEqual(filt["ТипСписка"], "НаМне")
        self.assertEqual(filt["ДопПоля"], "ДополнительныеПоля")
        self.assertEqual(filt["Навигация"]["РазмерСтраницы"], str(PAGE_SIZE))
        task = result["tasks"][0]
        self.assertEqual(task["id"], "doc-1")
        self.assertEqual(task["title"], "Починить отчёт")
        self.assertEqual(task["status"], {"code": "10", "name": "В обработке"})
        self.assertEqual(task["priority"], "Высокая")
        self.assertEqual(task["deadline"], "10.12.2026")
        self.assertEqual(task["author"]["name"], "Петров Пётр Петрович")
        self.assertEqual(task["link"], "https://online.saby.ru/opendoc.html?guid=doc-1")
        self.assertTrue(result["has_more"])
        self.assertIn("НаМне", result["caveat"])

    def test_deadline_falls_back_to_regulation_and_single_object(self) -> None:
        row = document(Срок=None, Регламент={"Название": "Задача", "Срок": "11.12.2026"})
        row.pop("Срок")
        client, _transport = client_with(
            [envelope({"Документ": row, "Навигация": {"ЕстьЕще": "Нет"}})]
        )
        result = client.list_my_tasks_legacy(limit=5)
        self.assertEqual(result["tasks"][0]["deadline"], "11.12.2026")

    def test_status_filter_pages_with_cursor_and_drops_deleted(self) -> None:
        first = document(Идентификатор="open-1", Состояние={"Код": "10", "Название": "В обработке"})
        deleted = document(Идентификатор="gone", Удален="Да")
        second = document(
            Идентификатор="wait-1",
            Название="Подписать",
            Состояние={"Код": "23", "Название": "Ожидает подписания"},
        )
        client, transport = client_with(
            [
                envelope(
                    {
                        "Документ": [first, deleted],
                        "Навигация": {
                            "ЕстьЕще": "Да",
                            "СледующаяПозиция": {"ДатаВремя": "02.12.2026 10.00.00"},
                        },
                    }
                ),
                envelope({"Документ": [second], "Навигация": {"ЕстьЕще": "Нет"}}),
            ]
        )
        result = client.list_my_tasks_legacy(status="подписан", limit=5)
        self.assertEqual([task["id"] for task in result["tasks"]], ["wait-1"])
        self.assertFalse(result["has_more"])
        second_filter = transport.calls[1]["body"]["params"]["Фильтр"]
        self.assertEqual(
            second_filter["Навигация"]["Позиция"],
            {"ДатаВремя": "02.12.2026 10.00.00"},
        )

    def test_code_filter_is_exact(self) -> None:
        client, _transport = client_with(
            [
                envelope(
                    {
                        "Документ": [
                            document(),
                            document(
                                Идентификатор="done",
                                Состояние={"Код": "7", "Название": "Выполнение завершено успешно"},
                            ),
                        ],
                        "Навигация": {"ЕстьЕще": "Нет"},
                    }
                )
            ]
        )
        result = client.list_my_tasks_legacy(status="7", limit=10)
        self.assertEqual([task["id"] for task in result["tasks"]], ["done"])

    def test_limit_validation(self) -> None:
        client, transport = client_with([])
        with self.assertRaises(ValueError):
            client.list_my_tasks_legacy(limit=0)
        with self.assertRaises(ValueError):
            client.list_my_tasks_legacy(limit=51)
        self.assertEqual(transport.calls, [])


TASK_COLUMNS = [
    "@Документ", "Начало", "ПорНомер", "Дата", "Номер", "Удален", "ДокументРасширение.Срок",
    "ДокументРасширение.Название", "ЧислоПодзадач", "КоличествоВложений", "Лицо.Название",
    "РП.Документ", "РП.ПоляДляРендера", "ПапкаДокументов.Название",
]
DOC_COLUMNS = [{"n": "ИдО", "t": "Строка"}, {"n": "Состояние", "t": "Запись"}, {"n": "Пометки", "t": "Запись"}]
STATE_FORMAT = [{"n": "Обработка", "t": "Запись"}]
PROCESSING_FORMAT = [
    {"n": "СостояниеКраткое", "t": "Число целое"},
    {"n": "Ответственный", "t": "Запись"},
    {"n": "АктивныйЭтап", "t": "Запись"},
]
PERSON_FORMAT = [{"n": "Лицо", "t": "Число целое"}, {"n": "ФИО", "t": "Строка"}]
STAGE_FORMAT = [{"n": "Название", "t": "Строка"}, {"n": "Начало", "t": "Строка"}]
MARKS_FORMAT = [{"n": "Важный", "t": "Логическое"}]


def task_row(doc_id: int, started: str, *, milestone: dict[str, Any] | None = None,
             stage: str = "Выполнение", first_use: bool = True, folder: str | None = None,
             comment: dict[str, Any] | None = None) -> list[Any]:
    """One row shaped like «Задача.Список». Later rows reuse record formats by `f` only."""

    def record(fid: int, values: list[Any], schema: list[dict[str, str]]) -> dict[str, Any]:
        out: dict[str, Any] = {"f": fid, "d": values, "_type": "record"}
        if first_use:
            out["s"] = schema
        return out

    state = record(
        4,
        [record(5, [10, record(6, [1, "Иванов Иван"], PERSON_FORMAT), record(7, [stage, started], STAGE_FORMAT)],
                PROCESSING_FORMAT)],
        STATE_FORMAT,
    )
    document = record(2, [str(doc_id), state, record(8, [doc_id % 2 == 0], MARKS_FORMAT)], DOC_COLUMNS)
    fields = {
        "Description": f"Задача {doc_id}\nвторая строка",
        "ВехаДокумента": milestone or {},
        "НазваниеРегламента": "Задача в разработку",
        "Срок": {"Дата": "2026-12-08T23:59:00", "Просрочено": False},
        "ПредыдущееСостояние": comment,
    }
    return [doc_id, started, 1000 + doc_id, "2026-12-01", str(doc_id), False, "2026-12-08 23:59:00+03", None, 2, 1,
            "Петров Пётр", document, fields, folder]


def task_result(rows: list[list[Any]], more: bool) -> dict[str, Any]:
    return {
        "s": [{"n": name, "t": "Строка"} for name in TASK_COLUMNS],
        "d": rows,
        "n": more,
        "_type": "recordset",
    }


MILESTONE = {"count": 1, "name": "26.6204 online/inside (26.6200 Platforma)", "term": "08.12.26"}


class InternalTaskListTests(unittest.TestCase):
    def test_request_shape_and_parsed_task(self) -> None:
        rows = [task_row(11, "2026-12-03 18:00:00.100000+03", milestone=MILESTONE)]
        client, transport = client_with([envelope(task_result(rows, False))])
        result = client.list_my_tasks()
        call = transport.calls[0]
        self.assertEqual(call["url"], "https://online.saby.ru/service/")
        self.assertEqual(call["body"]["method"], "Задача.Список")
        self.assertEqual(call["body"]["protocol"], 7)
        self.assertEqual(call["headers"]["Content-Type"], "application/json; charset=UTF-8")
        self.assertEqual(call["headers"]["X-SBISSessionID"], "sid-existing")
        flt = call["body"]["params"]["Фильтр"]
        values = {col["n"]: value for col, value in zip(flt["s"], flt["d"])}
        self.assertEqual(values["ТипСписка"], "НаМне")
        self.assertIs(values["ПлоскийСписок"], True)
        self.assertEqual(values["ПапкаДокументов"], "-1,ПапкаДокументов")
        nav = call["body"]["params"]["Навигация"]
        self.assertEqual(nav["d"], ["forward", True, 100, None])
        task = result["tasks"][0]
        self.assertEqual(task["id"], "11")
        self.assertEqual(task["title"], "Задача 11")
        self.assertEqual(task["deadline"], "2026-12-08")
        self.assertEqual(task["person"], "Петров Пётр")
        self.assertEqual(task["stage"], "Выполнение")
        self.assertEqual(task["responsible"], "Иванов Иван")
        self.assertEqual(task["milestone"], {"name": MILESTONE["name"], "date": "2026-12-08", "count": 1})
        self.assertIs(task["important"], False)
        self.assertTrue(result["complete"])
        self.assertEqual(result["total_in_saby"], 1)
        self.assertEqual(result["with_milestone"], 1)
        self.assertEqual(result["milestones"], [{"name": MILESTONE["name"], "date": "2026-12-08", "tasks": 1}])
        self.assertTrue(result["milestones_available"])

    def test_pages_with_a_position_record_until_nothing_is_left(self) -> None:
        page1 = [task_row(21, "2026-12-03 18:00:00.300000+03", milestone=MILESTONE),
                 task_row(22, "2026-12-03 17:00:00.200000+03")]
        page2 = [task_row(23, "2026-12-02 12:00:00.100000+03", first_use=False)]
        client, transport = client_with(
            [envelope(task_result(page1, True)), envelope(task_result(page2, False))]
        )
        result = client.list_my_tasks()
        self.assertEqual([task["id"] for task in result["tasks"]], ["21", "22", "23"])
        self.assertEqual(result["pages_read"], 2)
        self.assertTrue(result["complete"])
        nav = transport.calls[1]["body"]["params"]["Навигация"]
        self.assertEqual(nav["d"][0], "forward")
        position = nav["d"][3]
        self.assertEqual(position["d"], ["2026-12-03 18:00:00.300000+03"])
        self.assertEqual(position["s"], [{"t": "Дата и время", "n": "Начало"}])
        self.assertEqual(position["_type"], "record")
        self.assertEqual(position["f"], 1)
        self.assertEqual(nav["s"][3], {"t": "Запись", "n": "Position"})
        self.assertIsNone(transport.calls[0]["body"]["params"]["Навигация"]["d"][3])

    def test_formats_defined_on_an_earlier_page_are_reused(self) -> None:
        page1 = [task_row(31, "2026-12-03 18:00:00.300000+03")]
        page2 = [task_row(32, "2026-12-02 12:00:00.100000+03", stage="Проверка", first_use=False)]
        client, _transport = client_with(
            [envelope(task_result(page1, True)), envelope(task_result(page2, False))]
        )
        # Page two has no schemas at all, so its stage cannot be named. The task is still listed.
        result = client.list_my_tasks()
        self.assertEqual(len(result["tasks"]), 2)
        self.assertIsNone(result["tasks"][1]["stage"])

    def test_a_tied_start_time_at_the_page_end_is_read_again_and_deduplicated(self) -> None:
        tie = "2026-12-03 10:00:00.500000+03"
        page1 = [task_row(41, "2026-12-03 18:00:00.000000+03"), task_row(42, tie)]
        page2 = [task_row(42, tie), task_row(43, tie), task_row(44, "2026-12-01 09:00:00.000000+03")]
        client, transport = client_with(
            [envelope(task_result(page1, True)), envelope(task_result(page2, False))]
        )
        result = client.list_my_tasks()
        self.assertEqual([task["id"] for task in result["tasks"]], ["41", "42", "43", "44"])
        position = transport.calls[1]["body"]["params"]["Навигация"]["d"][3]
        self.assertEqual(position["d"], ["2026-12-03 18:00:00.000000+03"])

    def test_stops_when_a_page_adds_nothing_new(self) -> None:
        page = [task_row(51, "2026-12-03 18:00:00.000000+03")]
        client, transport = client_with(
            [envelope(task_result(page, True)), envelope(task_result(page, True))]
        )
        result = client.list_my_tasks()
        self.assertEqual(result["count"], 1)
        self.assertFalse(result["complete"])
        self.assertTrue(result["has_more"])
        self.assertEqual(len(transport.calls), 2)

    def test_filters_and_limit_when_not_include_all(self) -> None:
        rows = [
            task_row(61, "2026-12-03 18:00:00.000000+03", milestone=MILESTONE, stage="На приёмке"),
            task_row(62, "2026-12-03 17:00:00.000000+03", stage="Разработка"),
            task_row(63, "2026-12-03 16:00:00.000000+03", milestone=MILESTONE, stage="Разработка"),
        ]
        client, _t = client_with([envelope(task_result(rows, False))])
        by_milestone = client.list_my_tasks(milestone="26.6204")
        self.assertEqual([task["id"] for task in by_milestone["tasks"]], ["61", "63"])
        self.assertEqual(by_milestone["total_in_saby"], 3)
        client, _t = client_with([envelope(task_result(rows, False))])
        by_stage = client.list_my_tasks(status="приёмк")
        self.assertEqual([task["id"] for task in by_stage["tasks"]], ["61"])
        client, _t = client_with([envelope(task_result(rows, False))])
        limited = client.list_my_tasks(limit=2, include_all=False)
        self.assertEqual(limited["count"], 2)
        self.assertTrue(limited["has_more"])
        with self.assertRaises(ValueError):
            client.list_my_tasks(limit=0, include_all=False)

    def test_folder_rows_and_deleted_rows_are_skipped(self) -> None:
        rows = [task_row(71, "2026-12-03 18:00:00.000000+03"), task_row(-5, "2026-12-03 17:00:00.000000+03")]
        deleted = task_row(72, "2026-12-03 16:00:00.000000+03")
        deleted[TASK_COLUMNS.index("Удален")] = True
        client, _t = client_with([envelope(task_result(rows + [deleted], False))])
        self.assertEqual([task["id"] for task in client.list_my_tasks()["tasks"]], ["71"])

    def test_falls_back_to_the_public_list_when_the_internal_call_fails(self) -> None:
        client, transport = client_with(
            [
                (200, {"jsonrpc": "2.0", "error": {"code": -32603, "message": "Внутренняя ошибка сервера."}, "id": 1}),
                envelope({"Документ": [document()], "Навигация": {"ЕстьЕще": "Нет"}}),
            ]
        )
        result = client.list_my_tasks()
        self.assertEqual([call["body"]["method"] for call in transport.calls], ["Задача.Список", "СБИС.СписокЗадач"])
        self.assertFalse(result["milestones_available"])
        self.assertEqual(result["api"]["method"], "СБИС.СписокЗадач")
        self.assertIn("Внутренняя ошибка", result["api"]["fallback_reason"])
        self.assertEqual(result["tasks"][0]["id"], "doc-1")

    def test_a_login_problem_is_not_hidden_by_the_fallback(self) -> None:
        client, _transport = client_with([twofa_error(), envelope("vldn_type(auth)_new")])
        with self.assertRaises(SabyCodeRequired):
            client.list_my_tasks()


def milestone_result(rows: list[list[Any]], more: Any = None) -> dict[str, Any]:
    cols = ["@Документ", "ИдентификаторДокумента", "ДокументРасширение.Название", "Веха.Дата",
            "Веха.Состояние", "Вх.КоличествоЗадач", "Сотрудник.Название"]
    return {"s": [{"n": name, "t": "Строка"} for name in cols], "d": rows,
            "n": more if more is not None else {"before": False, "after": False}, "_type": "recordset"}


class MilestoneTests(unittest.TestCase):
    def test_request_shape_and_filtering(self) -> None:
        rows = [
            [101, "guid-1", "26.6204 online/inside (26.6200 Platforma)", "2026-12-08", 1, 12, "Петров Пётр"],
            [102, "guid-2", "26.6204 1c vo2", "2026-12-08", 1, 3, None],
            [-1, None, "folder", None, None, None, None],
            [103, "guid-3", "26.5100 online/inside", "2026-11-30", 1, 1, None],
        ]
        client, transport = client_with([envelope(milestone_result(rows))])
        result = client.list_milestones("2026-12-01", "2026-12-31")
        call = transport.calls[0]
        self.assertEqual(call["body"]["method"], "Веха.СписокВех")
        self.assertEqual(call["body"]["protocol"], 7)
        self.assertEqual(call["url"], "https://online.saby.ru/service/")
        params = call["body"]["params"]
        flt = {col["n"]: value for col, value in zip(params["Фильтр"]["s"], params["Фильтр"]["d"])}
        self.assertEqual(flt["ФильтрДатаНач"], "2026-12-01")
        self.assertEqual(flt["ФильтрДатаКнц"], "2026-12-31")
        self.assertEqual(flt["Раздел"], -1)
        self.assertIs(flt["position_on_today"], False)
        nav = params["Навигация"]["d"]
        self.assertEqual(nav[:3], ["bothways", True, 2000])
        self.assertEqual(nav[3]["d"], ["2026-12-01 00:00:00+03"])
        self.assertEqual(nav[3]["f"], 1)
        self.assertEqual([item["id"] for item in result["milestones"]], ["101"])
        self.assertEqual(result["milestones"][0]["task_count"], 12)
        self.assertEqual(result["by_month"], {"2026-12": 1})
        self.assertTrue(result["complete"])

    def test_splits_a_range_that_has_more_rows_and_reads_month_by_month(self) -> None:
        first = [[201, "g", "26.6 online/inside", "2026-12-02", 1, 1, None]]
        second = [[202, "g2", "26.7 online/inside", "2026-12-20", 1, 1, None]]
        client, transport = client_with(
            [
                envelope(milestone_result([], {"before": False, "after": True})),
                envelope(milestone_result(first)),
                envelope(milestone_result(second)),
                envelope(milestone_result([[203, "g3", "27.1 online/inside", "2027-01-05", 1, 1, None]])),
            ]
        )
        result = client.list_milestones("2026-12-01", "2027-01-31", name_contains="online/inside")
        self.assertEqual([item["id"] for item in result["milestones"]], ["201", "202", "203"])
        self.assertEqual(result["by_month"], {"2026-12": 2, "2027-01": 1})
        self.assertEqual(result["requests"], 4)
        halves = [
            (call["body"]["params"]["Фильтр"]["d"][7], call["body"]["params"]["Фильтр"]["d"][6])
            for call in transport.calls[:3]
        ]
        self.assertEqual(halves, [("2026-12-01", "2026-12-31"), ("2026-12-01", "2026-12-16"), ("2026-12-17", "2026-12-31")])

    def test_bad_arguments(self) -> None:
        client, transport = client_with([])
        for args in (("2026-13-01", "2026-12-31"), ("2026-12-31", "2026-12-01"), ("2024-01-01", "2027-12-31")):
            with self.assertRaises(ValueError):
                client.list_milestones(*args)
        self.assertEqual(transport.calls, [])


class ReadTests(unittest.TestCase):
    def test_read_request_and_wrapped_document(self) -> None:
        client, transport = client_with([envelope({"Документ": document()})])
        detail = client.get_task("  doc-1 ")
        body = transport.calls[0]["body"]
        self.assertEqual(body["method"], "СБИС.ПрочитатьДокумент")
        self.assertEqual(body["params"], {"Документ": {"Идентификатор": "doc-1"}})
        self.assertEqual(detail["description"], "падает выгрузка")
        self.assertEqual(detail["comments"][0]["text"], "смотрю логи")
        self.assertEqual(detail["comments"][0]["author"], "Иванов Иван Иванович")
        self.assertEqual(detail["responsible"]["name"], "Сидоров Сидор")
        self.assertEqual(detail["executors"][0]["name"], "Иванов Иван Иванович")
        self.assertEqual(detail["attachments"][0]["file_name"], "Задача.xml")
        self.assertIn("XML", detail["caveat"])

    def test_read_accepts_a_flat_document(self) -> None:
        client, _transport = client_with([envelope(document(Идентификатор="flat"))])
        self.assertEqual(client.get_task("flat")["id"], "flat")

    def test_empty_id(self) -> None:
        client, transport = client_with([])
        with self.assertRaises(ValueError):
            client.get_task("  ")
        self.assertEqual(transport.calls, [])

    LINK_GUID = "01a24131-87ef-71ec-bbb7-3fe48fcc160b"

    def _not_found(self) -> tuple[int, Any]:
        return 200, {"jsonrpc": "2.0", "error": {"code": -32000, "message": "Не найден документ с идентификатором 'x'"}, "id": 1}

    def test_link_is_resolved_to_the_document_id_and_read_by_primary_key(self) -> None:
        links = (
            f"https://online.saby.ru/opendoc.html?guid={self.LINK_GUID}&client=3",
            f"https://online.sbis.ru/opendoc.html?guid={self.LINK_GUID.upper()}&client=3",
            f"https://online.saby.ru/doc/{self.LINK_GUID}",
        )
        for link in links:
            client, transport = client_with([envelope(645180770), envelope({"Документ": document()})])
            detail = client.get_task(f"  {link} ")
            find, read = (call["body"] for call in transport.calls)
            self.assertEqual(find["method"], "Документооборот.НайтиПоИдентификатору")
            self.assertEqual(find["params"], {"вхИД": self.LINK_GUID})
            self.assertEqual(read["method"], "СБИС.ПрочитатьДокумент")
            self.assertEqual(read["params"], {"Документ": {"ПервичныйКлюч": "645180770"}})
            self.assertEqual(detail["description"], "падает выгрузка")
            self.assertEqual(detail["lookup"], {"by": "link", "guid": self.LINK_GUID, "document_id": 645180770})

    def test_numeric_document_id_is_read_by_primary_key(self) -> None:
        client, transport = client_with([envelope({"Документ": document()})])
        detail = client.get_task(" 645180770 ")
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(transport.calls[0]["body"]["params"], {"Документ": {"ПервичныйКлюч": "645180770"}})
        self.assertEqual(detail["lookup"], {"by": "document_id", "document_id": 645180770})

    def test_bare_guid_tries_the_api_identifier_first(self) -> None:
        client, transport = client_with([envelope({"Документ": document()})])
        detail = client.get_task(self.LINK_GUID)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(transport.calls[0]["body"]["params"], {"Документ": {"Идентификатор": self.LINK_GUID}})
        self.assertNotIn("lookup", detail)

    def test_bare_guid_falls_back_to_the_link_lookup_when_not_found(self) -> None:
        client, transport = client_with([self._not_found(), envelope(645180770), envelope({"Документ": document()})])
        detail = client.get_task(self.LINK_GUID)
        methods = [call["body"]["method"] for call in transport.calls]
        self.assertEqual(methods, ["СБИС.ПрочитатьДокумент", "Документооборот.НайтиПоИдентификатору", "СБИС.ПрочитатьДокумент"])
        self.assertEqual(detail["lookup"]["by"], "guid")

    def test_bare_guid_does_not_fall_back_on_other_errors(self) -> None:
        client, transport = client_with(
            [(200, {"jsonrpc": "2.0", "error": {"code": -32603, "message": "Внутренняя ошибка сервера."}, "id": 1})]
        )
        with self.assertRaises(SabyApiError):
            client.get_task(self.LINK_GUID)
        self.assertEqual(len(transport.calls), 1)

    def test_unknown_guid_is_an_error(self) -> None:
        for answer in (None, 0, "x"):
            client, transport = client_with([envelope(answer)])
            with self.assertRaises(SabyApiError) as caught:
                client.get_task(f"https://online.saby.ru/doc/{self.LINK_GUID}")
            self.assertIn("no document", str(caught.exception))
            self.assertEqual(len(transport.calls), 1)

    def test_link_without_a_guid_is_rejected(self) -> None:
        client, transport = client_with([])
        with self.assertRaises(ValueError):
            client.get_task("https://online.saby.ru/")
        self.assertEqual(transport.calls, [])

    def test_find_method_is_a_read_only_method_sent_on_the_service_url(self) -> None:
        self.assertIn("Документооборот.НайтиПоИдентификатору", READ_ONLY_METHODS)
        client, transport = client_with([envelope(7), envelope({"Документ": document()})])
        client.get_task(f"https://online.saby.ru/doc/{self.LINK_GUID}")
        self.assertTrue(transport.calls[0]["url"].endswith("/service/"))


class CompletedTests(unittest.TestCase):
    def _now(self) -> datetime:
        return datetime(2026, 12, 6, 15, 0, tzinfo=SABY_TZ)

    def _change(self, ident: str, when: str, code: str, name: str, **extra: Any) -> dict[str, Any]:
        event = {
            "ДатаВремя": when,
            "Название": name,
            "Идентификатор": f"evt-{ident}",
            "Комментарий": extra.pop("comment", None),
            "Состояние": {"Код": code, "Название": name},
            "Исполнитель": {"Фамилия": "Иванов", "Имя": "Иван"},
        }
        return document(
            Идентификатор=ident,
            Событие=[event],
            Состояние={"Код": code, "Название": name},
            **extra,
        )

    def test_keeps_success_events_inside_today_and_builds_the_request(self) -> None:
        rows = [
            self._change("today", "06.12.2026 11.05.00", "7", "Выполнение завершено успешно", comment="готово"),
            self._change("yesterday", "05.12.2026 23.00.00", "7", "Выполнение завершено успешно"),
            self._change("busy", "06.12.2026 12.00.00", "10", "В обработке"),
            self._change("removed", "06.12.2026 12.30.00", "7", "Выполнение завершено успешно", Удален="Да"),
        ]
        client, transport = client_with(
            [envelope({"Документ": rows, "Навигация": {"ЕстьЕще": "Нет"}})]
        )
        result = client.list_completed_since(limit=10, now=self._now())
        filt = transport.calls[0]["body"]["params"]["Фильтр"]
        self.assertEqual(transport.calls[0]["body"]["method"], "СБИС.СписокИзменений")
        self.assertEqual(filt["Тип"], "СлужЗап")
        self.assertEqual(filt["ДатаВремяС"], "06.12.2026 00.00.00")
        self.assertEqual(filt["ДатаВремяПо"], "06.12.2026 15.00.00")
        self.assertEqual([task["id"] for task in result["tasks"]], ["today"])
        self.assertEqual(result["tasks"][0]["closed_at"], "06.12.2026 11.05.00")
        self.assertEqual(result["tasks"][0]["closed_by"]["name"], "Иванов Иван")
        self.assertEqual(result["tasks"][0]["close_comment"], "готово")
        self.assertEqual(result["tasks"][0]["matched_on"], "event_state_code")
        self.assertIn("код состояния 7", result["caveat"])
        self.assertFalse(result["has_more"])

    def test_since_includes_the_earlier_day(self) -> None:
        rows = [
            self._change("today", "06.12.2026 11.05.00", "7", "Выполнение завершено успешно"),
            self._change("yesterday", "05.12.2026 09.00.00", "7", "Выполнение завершено успешно"),
        ]
        client, _transport = client_with(
            [envelope({"Документ": rows, "Навигация": {"ЕстьЕще": "Нет"}})]
        )
        result = client.list_completed_since(since="2026-12-05", limit=10, now=self._now())
        self.assertEqual([task["id"] for task in result["tasks"]], ["today", "yesterday"])

    def test_dotted_since_and_custom_document_type(self) -> None:
        client, transport = client_with(
            [envelope({"Документ": [], "Навигация": {"ЕстьЕще": "Нет"}})],
            SABY_TASK_DOC_TYPE="Задача",
        )
        result = client.list_completed_since(since="05.12.2026", limit=1, now=self._now())
        self.assertEqual(result["tasks"], [])
        self.assertEqual(transport.calls[0]["body"]["params"]["Фильтр"]["Тип"], "Задача")
        self.assertEqual(transport.calls[0]["body"]["params"]["Фильтр"]["ДатаВремяС"], "05.12.2026 00.00.00")

    def test_later_event_on_the_same_task_wins(self) -> None:
        row = document(
            Идентификатор="doc-1",
            Событие=[
                {
                    "ДатаВремя": "06.12.2026 09.00.00",
                    "Название": "Выполнение завершено успешно",
                    "Идентификатор": "evt-a",
                    "Состояние": {"Код": "7", "Название": "Выполнение завершено успешно"},
                },
                {
                    "ДатаВремя": "06.12.2026 14.00.00",
                    "Название": "ещё",
                    "Идентификатор": "evt-b",
                    "Состояние": {"Код": "7", "Название": "Выполнение завершено успешно"},
                },
            ],
        )
        client, _transport = client_with(
            [envelope({"Документ": [row], "Навигация": {"ЕстьЕще": "Нет"}})]
        )
        result = client.list_completed_since(limit=5, now=self._now())
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["tasks"][0]["closed_at"], "06.12.2026 14.00.00")

    def test_future_since_is_rejected(self) -> None:
        client, transport = client_with([])
        with self.assertRaises(ValueError):
            client.list_completed_since(since="2026-12-07", now=self._now())
        self.assertEqual(transport.calls, [])



class TextHelperTests(unittest.TestCase):
    def test_rich_text_is_flattened(self) -> None:
        raw = json.dumps(
            [["p", {"version": "2"}, "Привет, "], ["p", {}, "как дела?"], ["a", {"href": "h"}, ["span", "https://x.test"]]],
            ensure_ascii=False,
        )
        self.assertEqual(rich_text_plain(raw), "Привет, как дела? https://x.test")
        self.assertEqual(rich_text_plain("просто  текст\nв две строки"), "просто текст в две строки")
        self.assertIsNone(rich_text_plain('[["p", {"version": "2"}]]'))
        self.assertIsNone(rich_text_plain(None))
        self.assertEqual(rich_text_plain("[[сломано"), "[[сломано")

    def test_moments_get_an_offset(self) -> None:
        self.assertEqual(iso_moment("2026-12-07 11:54:57.734+03"), "2026-12-07T11:54:57+03:00")
        self.assertEqual(iso_moment("2026-12-07T09:51:43"), "2026-12-07T09:51:43+03:00")
        self.assertEqual(iso_moment("2026-12-07 11:54:57+05:30"), "2026-12-07T11:54:57+05:30")
        self.assertIsNone(iso_moment("07.12.2026"))
        self.assertIsNone(iso_moment(None))

    def test_clip(self) -> None:
        self.assertEqual(clip("abc", 5), "abc")
        self.assertEqual(clip("abcdefgh", 5), "abcd…")
        self.assertIsNone(clip(None, 5))


class TaskFolderAndCommentTests(unittest.TestCase):
    def rows(self) -> list[list[Any]]:
        comment = {"Дата": "2026-12-07 09:51:43", "Текст": '[["p", {"version": "2"}, "уже на бою"]]', "Состояние": 2}
        old = {"Дата": "2026-11-01 10:00:00", "Текст": "старое", "Состояние": 0}
        return [
            task_row(31, "2026-12-03 18:00:00.300000+03", folder="Мержи", comment=comment),
            task_row(32, "2026-12-03 17:00:00.200000+03", folder="Ревью кода", comment=old),
            task_row(33, "2026-12-03 16:00:00.100000+03"),
        ]

    def test_folder_is_always_there_and_counted(self) -> None:
        client, _ = client_with([envelope(task_result(self.rows(), False))])
        result = client.list_my_tasks()
        self.assertEqual([task["folder"] for task in result["tasks"]], ["Мержи", "Ревью кода", None])
        self.assertEqual(result["folders"], {"Мержи": 1, "Ревью кода": 1, "(без папки)": 1})
        self.assertNotIn("last_comment", result["tasks"][0])

    def test_folder_filter(self) -> None:
        client, _ = client_with([envelope(task_result(self.rows(), False))])
        result = client.list_my_tasks(folder=" мерж ")
        self.assertEqual([task["id"] for task in result["tasks"]], ["31"])
        self.assertEqual(result["total_in_saby"], 3)

    def test_last_comment_is_opt_in_and_flattened(self) -> None:
        client, _ = client_with([envelope(task_result(self.rows(), False))])
        result = client.list_my_tasks(with_last_comment=True)
        self.assertEqual(
            result["tasks"][0]["last_comment"],
            {"at": "2026-12-07T09:51:43+03:00", "author": "Петров Пётр", "text": "уже на бою", "state_code": 2},
        )
        self.assertIsNone(result["tasks"][2]["last_comment"])

    def test_commented_since_filters_and_turns_the_comment_on(self) -> None:
        client, _ = client_with([envelope(task_result(self.rows(), False))])
        result = client.list_my_tasks(commented_since="2026-12-01")
        self.assertEqual([task["id"] for task in result["tasks"]], ["31"])
        self.assertIn("last_comment", result["tasks"][0])
        with self.assertRaises(ValueError):
            client_with([])[0].list_my_tasks(commented_since="вчера")

    def test_long_comment_is_clipped(self) -> None:
        comment = {"Дата": "2026-12-07 09:51:43", "Текст": "я" * 500, "Состояние": 0}
        client, _ = client_with([envelope(task_result([task_row(41, "2026-12-03 18:00:00.1+03", comment=comment)], False))])
        text = client.list_my_tasks(with_last_comment=True)["tasks"][0]["last_comment"]["text"]
        self.assertEqual(len(text), server.COMMENT_SNIPPET_CHARS)
        self.assertTrue(text.endswith("…"))


DIALOG_COLUMNS = [
    "theme", "themeType", "themeTitle", "themeUnreadCount", "themeDatetime", "themeParticipantsCount",
    "themeParticipantsNames", "messageText", "messageDatetime", "messagePersonName", "messageIsOutgoing",
    "messageFiles", "isImportant", "documentId", "documentName", "documentLink", "cursor",
]


def dialog_row(n: int, *, unread: int = 1, text: str | None = None, doc: bool = True) -> list[Any]:
    body = text if text is not None else f"Сообщение номер {n}"
    return [
        f"theme-{n}", "dialog", None, unread, f"2026-12-07 11:{60 - n:02d}:57.734+03", 2, ["Иванов Иван"],
        json.dumps([["p", {"version": "2"}, body]], ensure_ascii=False), f"2026-12-07 11:{60 - n:02d}:57.734+03",
        "Петров Пётр", False, {"d": [["f"]] if n % 2 else [], "s": [], "_type": "recordset"}, False,
        600000 + n if doc else None, f"Пункт плана {n}" if doc else None,
        f"/opendoc.html?guid=guid-{n}" if doc else None, {"t": n},
    ]


def dialog_result(rows: list[list[Any]], more: bool, *, total_unread: int = 7, next_cursor: Any = None) -> dict[str, Any]:
    result: dict[str, Any] = {
        "s": [{"n": name, "t": "Строка"} for name in DIALOG_COLUMNS],
        "d": rows,
        "n": more,
        "r": {"s": [{"n": "total_unread", "t": "Число целое"}], "d": [total_unread], "_type": "record"},
        "_type": "recordset",
    }
    if next_cursor is not None:
        result["m"] = {"s": [{"n": "nextPosition", "t": "JSON-объект"}], "d": [[next_cursor]], "_type": "record"}
    return result


class DialogTests(unittest.TestCase):
    def test_request_shape_and_parsed_dialog(self) -> None:
        client, transport = client_with([envelope(dialog_result([dialog_row(1, text="Привет " * 50)], False))])
        result = client.list_unread_dialogs(snippet_chars=40)
        call = transport.calls[0]
        self.assertEqual(call["url"], "https://online.saby.ru/msg/service/")
        self.assertEqual(call["body"]["method"], "MessageDialogs.List")
        self.assertEqual(call["body"]["protocol"], 7)
        self.assertEqual(call["headers"]["X-SBISSessionID"], "sid-existing")
        flt = call["body"]["params"]["Фильтр"]
        values = {col["n"]: value for col, value in zip(flt["s"], flt["d"])}
        self.assertEqual(values["reestr"], 2)
        self.assertIs(values["fromDialogs"], True)
        self.assertEqual(call["body"]["params"]["Навигация"]["d"], ["forward", True, 20, None])
        dialog = result["dialogs"][0]
        self.assertEqual(dialog["id"], "theme-1")
        self.assertEqual(dialog["unread"], 1)
        self.assertEqual(dialog["updated"], "2026-12-07T11:59:57+03:00")
        self.assertEqual(dialog["participants"], {"count": 2, "names": ["Иванов Иван"]})
        self.assertEqual(dialog["last_message"]["author"], "Петров Пётр")
        self.assertIs(dialog["last_message"]["outgoing"], False)
        self.assertEqual(len(dialog["last_message"]["text"]), 40)
        self.assertTrue(dialog["last_message"]["text"].endswith("…"))
        self.assertEqual(dialog["last_message"]["files"], 1)
        self.assertEqual(
            dialog["document"],
            {"id": "600001", "name": "Пункт плана 1", "url": "https://online.saby.ru/opendoc.html?guid=guid-1"},
        )
        self.assertEqual(result["unread_dialogs_total"], 7)
        self.assertTrue(result["complete"])
        self.assertFalse(result["has_more"])
        self.assertEqual(result["count"], 1)

    def test_dialog_without_a_document(self) -> None:
        client, _ = client_with([envelope(dialog_result([dialog_row(2, doc=False)], False))])
        self.assertIsNone(client.list_unread_dialogs()["dialogs"][0]["document"])

    def test_default_snippet_is_200_characters(self) -> None:
        client, _ = client_with([envelope(dialog_result([dialog_row(3, text="а" * 500)], False))])
        self.assertEqual(len(client.list_unread_dialogs()["dialogs"][0]["last_message"]["text"]), 200)

    def test_pages_continue_from_the_cursor(self) -> None:
        page1 = [dialog_row(n) for n in range(1, 21)]
        page2 = [dialog_row(n) for n in range(21, 26)]
        cursor = {"k": "page-2"}
        client, transport = client_with(
            [envelope(dialog_result(page1, True, next_cursor=cursor)), envelope(dialog_result(page2, False))]
        )
        result = client.list_unread_dialogs(limit=100)
        self.assertEqual(result["count"], 25)
        self.assertEqual(result["pages_read"], 2)
        self.assertTrue(result["complete"])
        position = transport.calls[1]["body"]["params"]["Навигация"]["d"][3]
        self.assertEqual(position["d"], [cursor])
        self.assertEqual(position["f"], 1)

    def test_cursor_falls_back_to_the_last_row(self) -> None:
        page1 = [dialog_row(n) for n in range(1, 21)]
        client, transport = client_with([envelope(dialog_result(page1, True)), envelope(dialog_result([], False))])
        client.list_unread_dialogs()
        position = transport.calls[1]["body"]["params"]["Навигация"]["d"][3]
        self.assertEqual(position["d"], [{"t": 20}])

    def test_limit_cuts_the_list(self) -> None:
        page1 = [dialog_row(n) for n in range(1, 21)]
        client, transport = client_with([envelope(dialog_result(page1, True, next_cursor={"k": 1}))])
        result = client.list_unread_dialogs(limit=5)
        self.assertEqual(result["count"], 5)
        self.assertTrue(result["has_more"])
        self.assertFalse(result["complete"])
        self.assertEqual(len(transport.calls), 1)

    def test_missing_cursor_stops_paging_and_says_not_complete(self) -> None:
        row = dialog_row(1)
        row[-1] = None
        client, transport = client_with([envelope(dialog_result([row], True))])
        result = client.list_unread_dialogs()
        self.assertEqual(len(transport.calls), 1)
        self.assertFalse(result["complete"])
        self.assertTrue(result["has_more"])

    def test_unread_only_drops_read_rows_and_all_uses_reestr_0(self) -> None:
        rows = [dialog_row(1, unread=0), dialog_row(2, unread=3)]
        client, transport = client_with([envelope(dialog_result(rows, False))])
        self.assertEqual([d["id"] for d in client.list_unread_dialogs()["dialogs"]], ["theme-2"])
        client, transport = client_with([envelope(dialog_result(rows, False))])
        result = client.list_unread_dialogs(unread_only=False)
        self.assertEqual(result["count"], 2)
        flt = transport.calls[0]["body"]["params"]["Фильтр"]
        self.assertEqual(dict(zip([c["n"] for c in flt["s"]], flt["d"]))["reestr"], 0)

    def test_validation(self) -> None:
        client, transport = client_with([])
        for bad in ({"limit": 0}, {"limit": 101}, {"limit": True}, {"snippet_chars": 5}, {"snippet_chars": 5000}):
            with self.assertRaises(ValueError):
                client.list_unread_dialogs(**bad)
        self.assertEqual(transport.calls, [])


EVENT_COLUMNS = [
    "event_uuid", "ДатаНачала", "ДатаОкончания", "ТекстБезРегламента", "НазваниеКалендаря", "ТипДокумента.Название",
    "Автор.Название", "IsAuthor", "is_full_day", "Документ.ИдентификаторДокумента", "DataObject", "AddInfo",
]


def event(uid: str, start: str, end: str, title: str, *, mine: bool = True, guid: str | None = None,
          people: int = 0, full_day: bool = False) -> list[Any]:
    info = [{"FullName": f"Участник {i}"} for i in range(people)]
    return [
        uid, start, end, title + "\nвторая строка", "Рабочий календарь" if mine else "Дежурства", "Совещание" if guid else None,
        "Иванов И.И.", mine, full_day, guid,
        {"ParticipantCount": people, "ParticipantsInfo": info}, {"auth_person_is_calendar_owner": mine},
    ]


def recordset(fid: int, schema: list[str], rows: list[list[Any]], *, first: bool) -> dict[str, Any]:
    out: dict[str, Any] = {"f": fid, "d": rows, "_type": "recordset"}
    if first:
        out["s"] = [{"n": name, "t": "Строка"} for name in schema]
    return out


DAY_COLUMNS = ["key", "hourEvents", "dayEvents"]


def calendar_result(days: list[tuple[int, list[list[Any]], list[list[Any]]]]) -> dict[str, Any]:
    day_rows = []
    for index, (key, hours, whole) in enumerate(days):
        day_rows.append([key, recordset(3, EVENT_COLUMNS, hours, first=index == 0), recordset(3, EVENT_COLUMNS, whole, first=False)])
    grid = recordset(2, DAY_COLUMNS, day_rows, first=True)
    return {
        "s": [{"n": "key", "t": "Строка"}, {"n": "dynamicColumnsData", "t": "Выборка"}],
        "d": [[1, grid]],
        "_type": "recordset",
        "f": 1,
    }


class CalendarTests(unittest.TestCase):
    def test_request_shape_and_parsed_events(self) -> None:
        hours = [
            event("e2", "2026-12-07 13:30:00+03", "2026-12-07 14:00:00+03", "Мувер", guid="g-2", people=3),
            event("e1", "2026-12-07 08:00:00+03", "2026-12-07 09:00:00+03", "Дежурный", mine=False),
        ]
        client, transport = client_with([envelope(calendar_result([(20261207, hours, [])]))])
        result = client.list_calendar_events("2026-12-07")
        call = transport.calls[0]
        self.assertEqual(call["url"], "https://online.saby.ru/service/")
        self.assertEqual(call["body"]["method"], "EventAggregator.EventListDayDynamic")
        self.assertEqual(call["body"]["protocol"], 7)
        flt = call["body"]["params"]["Фильтр"]
        values = {col["n"]: value for col, value in zip(flt["s"], flt["d"])}
        self.assertEqual(values["ShiftMinutes"], 180)
        self.assertEqual(values["dynamicColumnsData"]["d"], [1, 20261207, "forward"])
        self.assertEqual([e["id"] for e in result["events"]], ["e1", "e2"])
        mover = result["events"][1]
        self.assertEqual(mover["title"], "Мувер")
        self.assertEqual(mover["start"], "2026-12-07T13:30:00+03:00")
        self.assertEqual(mover["end"], "2026-12-07T14:00:00+03:00")
        self.assertEqual(mover["type"], "Совещание")
        self.assertTrue(mover["mine"])
        self.assertEqual(mover["organizer"], "Иванов И.И.")
        self.assertEqual(mover["participants"], {"count": 3, "names": ["Участник 0", "Участник 1", "Участник 2"]})
        self.assertEqual(mover["url"], "https://online.saby.ru/opendoc.html?guid=g-2&client=3")
        self.assertFalse(result["events"][0]["mine"])
        self.assertIsNone(result["events"][0]["url"])
        self.assertEqual(result["by_day"], {"2026-12-07": 2})
        self.assertTrue(result["complete"])

    def test_default_is_today_and_one_day(self) -> None:
        client, transport = client_with([envelope(calendar_result([]))])
        result = client.list_calendar_events()
        today = datetime.now(SABY_TZ).date()
        self.assertEqual(result["from"], today.isoformat())
        self.assertEqual(result["to"], today.isoformat())
        flt = transport.calls[0]["body"]["params"]["Фильтр"]
        self.assertEqual(flt["d"][2]["d"], [1, today.year * 10000 + today.month * 100 + today.day, "forward"])

    def test_later_days_reuse_the_event_format_and_all_day_is_marked(self) -> None:
        day1 = [event("a", "2026-12-07 10:00:00+03", "2026-12-07 11:00:00+03", "Первый")]
        day2 = [event("b", "2026-12-08 09:00:00+03", "2026-12-08 10:00:00+03", "Второй")]
        whole = [event("c", "2026-12-08 00:00:00+03", "2026-12-09 00:00:00+03", "Отпуск", full_day=True)]
        client, _ = client_with([envelope(calendar_result([(20261207, day1, []), (20261208, day2, whole)]))])
        result = client.list_calendar_events("2026-12-07", "2026-12-08")
        self.assertEqual([(e["day"], e["title"], e["all_day"]) for e in result["events"]],
                         [("2026-12-07", "Первый", False), ("2026-12-08", "Отпуск", True), ("2026-12-08", "Второй", False)])
        self.assertEqual(result["by_day"], {"2026-12-07": 1, "2026-12-08": 2})

    def test_long_range_is_read_in_chunks(self) -> None:
        client, transport = client_with([envelope(calendar_result([])), envelope(calendar_result([]))])
        result = client.list_calendar_events("2026-12-01", "2026-12-20")
        positions = [call["body"]["params"]["Фильтр"]["d"][2]["d"] for call in transport.calls]
        self.assertEqual(positions, [[14, 20261201, "forward"], [6, 20261215, "forward"]])
        self.assertFalse(result["complete"])
        self.assertEqual(result["api"]["requests"], 2)

    def test_only_mine(self) -> None:
        hours = [
            event("x", "2026-12-07 08:00:00+03", "2026-12-07 09:00:00+03", "Дежурный", mine=False),
            event("y", "2026-12-07 10:00:00+03", "2026-12-07 11:00:00+03", "Свой"),
        ]
        client, _ = client_with([envelope(calendar_result([(20261207, hours, [])]))])
        result = client.list_calendar_events("2026-12-07", only_mine=True)
        self.assertEqual([e["id"] for e in result["events"]], ["y"])

    def test_validation(self) -> None:
        client, transport = client_with([])
        for args in (("2026-12-08", "2026-12-07"), ("2026-12-01", "2027-02-01"), ("07.12.2026",)):
            with self.assertRaises(ValueError):
                client.list_calendar_events(*args)
        self.assertEqual(transport.calls, [])

    def test_unexpected_answer_is_an_api_error(self) -> None:
        client, _ = client_with([envelope({"nothing": True})])
        with self.assertRaises(SabyApiError):
            client.list_calendar_events("2026-12-07")


class GuardTests(unittest.TestCase):
    def test_write_method_never_hits_the_transport(self) -> None:
        client, transport = client_with([])
        with self.assertRaises(SabyApiError) as caught:
            client.call("СБИС.ЗаписатьДокумент", {"Документ": {}})
        self.assertIn("Refused method", str(caught.exception))
        self.assertEqual(transport.calls, [])

    def test_allowlist_is_read_only(self) -> None:
        self.assertEqual(
            READ_ONLY_METHODS,
            {
                "СБИС.Аутентифицировать",
                "СБИС.ОтправитьКодАутентификации",
                "СБИС.ПодтвердитьВход",
                "СБИС.СписокЗадач",
                "СБИС.ПрочитатьДокумент",
                "СБИС.СписокИзменений",
                "Задача.Список",
                "СтатистикаЭДО.КоличествоЗавершенныхСобытийПоРегламентам",
                "СлужЗап.СписокВнутренних",
                "Веха.СписокВех",
                "MessageDialogs.List",
                "EventAggregator.EventListDayDynamic",
                "ПланРабот.СписокПланов",
                "ПланРабот.ПрочитатьДляУчастника",
                "ПунктПлана.СписокПунктов",
                "ПланРабот.UnplannedTime",
                "Проект.ПроектыСотрудника",
                "Проект.ПрочитатьДляУчастника",
                "Проект.ParticipantList",
                "Проект.StageTaskList",
                "Проект.СписокАктивныхЗадач",
                "WorkCalendar.GetDaysByPeriod",
                "Message.List",
                "СлужЗап.AttachList",
                "MergeRequest.ReadByExternalDocVersion",
                "MergeRequest.GetDescriptionByVersion",
                "MergeRequest.ChangeMileNameByVerId",
                "MergeRequest.CheckBranches",
                "Веха.НайтиВехиДокумента",
                "Документооборот.НайтиПоИдентификатору",
                "ФЭД.Получить",
            },
        )
        self.assertNotIn("Веха.ЗаписатьВехуДокумента", READ_ONLY_METHODS)
        self.assertIn("Веха.ЗаписатьВехуДокумента", server.WRITE_METHODS)
        for name in server.WRITE_METHODS:
            self.assertNotIn(name, READ_ONLY_METHODS)
        self.assertNotIn("PublicMsgApi.СПометитьДиалогПрочитанным", READ_ONLY_METHODS)
        self.assertNotIn("PublicMsgApi.СПометитьДиалогПрочитанным", server.WRITE_METHODS)
        for name in READ_ONLY_METHODS:
            self.assertNotIn("Записать", name)
            self.assertNotIn("Удалить", name)
            self.assertNotIn("Выполнить", name)

    def test_registered_tools_are_read_only(self) -> None:
        tools = {tool.name: tool for tool in server.mcp._tool_manager.list_tools()}
        self.assertEqual(
            set(tools),
            {
                "list_my_tasks",
                "list_milestones",
                "list_unread_dialogs",
                "list_calendar_events",
                "get_task",
                "list_completed_today",
                "auth_status",
                "send_auth_code",
                "confirm_auth_code",
                "list_work_plans",
                "get_work_plan",
                "list_employee_projects",
                "get_project",
                "work_calendar",
                "read_dialog_messages",
                "preview_merge_request",
                "create_merge_request",
                "add_task_to_milestone",
                "save_merge_request_links",
                "create_merge_request_document",
                "task_report",
            },
        )
        for name in ("report", "year", "date_from", "date_to", "regulations", "include_items", "max_items", "employee_id"):
            self.assertIn(name, tools["task_report"].parameters["properties"])
        self.assertIn("status", tools["list_my_tasks"].parameters["properties"])
        self.assertIn("limit", tools["list_my_tasks"].parameters["properties"])
        self.assertIn("milestone", tools["list_my_tasks"].parameters["properties"])
        self.assertIn("include_all", tools["list_my_tasks"].parameters["properties"])
        for name in ("folder", "with_last_comment", "commented_since"):
            self.assertIn(name, tools["list_my_tasks"].parameters["properties"])
        self.assertIn("snippet_chars", tools["list_unread_dialogs"].parameters["properties"])
        self.assertIn("date_from", tools["list_calendar_events"].parameters["properties"])
        self.assertIn("date_from", tools["list_milestones"].parameters["properties"])
        self.assertTrue(tools["list_milestones"].annotations.read_only_hint)
        self.assertIn("task_id", tools["get_task"].parameters["properties"])
        self.assertIn("since", tools["list_completed_today"].parameters["properties"])
        self.assertIn("code", tools["confirm_auth_code"].parameters["properties"])
        for name in ("list_my_tasks", "list_milestones", "list_unread_dialogs", "list_calendar_events", "get_task", "list_completed_today", "auth_status"):
            self.assertTrue(tools[name].annotations.read_only_hint)
            self.assertFalse(tools[name].annotations.destructive_hint)
        for name in ("read_dialog_messages", "preview_merge_request"):
            self.assertTrue(tools[name].annotations.read_only_hint)
        self.assertFalse(tools["create_merge_request"].annotations.read_only_hint)
        self.assertIn("confirm", tools["create_merge_request"].parameters["properties"])
        self.assertFalse(tools["add_task_to_milestone"].annotations.read_only_hint)
        for name in ("task_id", "milestone_id", "milestone_name", "confirm"):
            self.assertIn(name, tools["add_task_to_milestone"].parameters["properties"])
        self.assertIn("before", tools["read_dialog_messages"].parameters["properties"])
        for name in ("send_auth_code", "confirm_auth_code"):
            self.assertFalse(tools[name].annotations.read_only_hint)
            self.assertFalse(tools[name].annotations.destructive_hint)

    def test_tool_error_includes_the_auth_message(self) -> None:
        server.set_client(None)
        env = {key: value for key, value in os.environ.items() if not key.startswith("SABY_")}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(ToolError) as caught:
                asyncio.run(server.mcp.call_tool("list_my_tasks", {}))
        text = str(caught.exception)
        self.assertIn("SABY_LOGIN", text)
        self.assertIn("SABY_PASSWORD", text)
        server.set_client(None)

    def test_tool_call_returns_parsed_json_text(self) -> None:
        transport = ScriptedTransport(
            [envelope({"Документ": [document()], "Навигация": {"ЕстьЕще": "Нет"}})]
        )
        client = SabyClient(config(), transport)
        client.session_id = "sid"
        server.set_client(client)
        try:
            result = asyncio.run(server.mcp.call_tool("get_task", {"task_id": "doc-1"}))
        finally:
            server.set_client(None)
        self.assertFalse(result.is_error)
        self.assertIn("Починить отчёт", result.content[0].text)
        self.assertIn("смотрю логи", result.content[0].text)


PENDING_SESSION = "pending-session-secret"
PENDING_IDENTIFIER = "vldn_type(auth)_old"
MASKED_PHONE = "+7 *** ** 12"


def twofa_error(
    *,
    identifier: str = PENDING_IDENTIFIER,
    session: str = PENDING_SESSION,
    phone: str = MASKED_PHONE,
    message: str = "Код будет отправлен",
    status: int = 200,
    send_method: str = "СБИС.ОтправитьКодАутентификации",
    check_method: str = "СБИС.ПодтвердитьВход",
) -> tuple[int, Any]:
    return (
        status,
        {
            "jsonrpc": "2.0",
            "error": {
                "code": -32000,
                "message": "Требуется подтверждение действия",
                "data": {
                    "classid": "{00000000-0000-0000-0000-1FA000001002}",
                    "addinfo": {
                        "Сообщение": message,
                        "Телефон": phone,
                        "Идентификатор": identifier,
                        "МетодОтправкиКодаПодтверждения": send_method,
                        "МетодПроверкиКодаИсключения": check_method,
                        "ИдентификаторСессии": session,
                    },
                },
            },
            "id": 1,
        },
    )


class SmsAuthTests(unittest.TestCase):
    def test_task_tool_sends_one_code_and_names_the_next_step(self) -> None:
        transport = ScriptedTransport(
            [twofa_error(status=500), envelope("vldn_type(auth)_new")]
        )
        client = SabyClient(config(), transport)
        with self.assertRaises(SabyCodeRequired) as caught:
            client.list_my_tasks_legacy(limit=1)
        text = str(caught.exception)
        self.assertIn("confirm_auth_code", text)
        self.assertIn(MASKED_PHONE, text)
        self.assertIn("send_auth_code", text)
        self.assertNotIn(PENDING_SESSION, text)
        self.assertNotIn(PENDING_IDENTIFIER, text)
        self.assertNotIn("vldn_type(auth)_new", text)
        self.assertNotIn("secret-pass", text)
        self.assertEqual(len(transport.calls), 2)
        auth, send = transport.calls
        self.assertEqual(auth["body"]["method"], "СБИС.Аутентифицировать")
        self.assertNotIn("X-SBISSessionID", auth["headers"])
        self.assertEqual(send["url"], "https://online.saby.ru/auth/service/")
        self.assertEqual(send["body"]["method"], "СБИС.ОтправитьКодАутентификации")
        self.assertEqual(send["body"]["params"], {"Идентификатор": PENDING_IDENTIFIER})
        self.assertNotIn("Параметр", send["body"]["params"])
        self.assertEqual(send["headers"]["X-SBISSessionID"], PENDING_SESSION)
        self.assertNotIn("secret-pass", json.dumps(send["body"]))
        status = client.auth_status()
        self.assertFalse(status["logged_in"])
        self.assertTrue(status["code_required"])
        self.assertEqual(status["phone"], MASKED_PHONE)
        self.assertTrue(status["code_sent"])
        self.assertNotIn(PENDING_SESSION, json.dumps(status))
        with self.assertRaises(SabyCodeRequired):
            client.get_task("doc-1")
        self.assertEqual(len(transport.calls), 2)

    def test_resend_replaces_the_identifier_and_confirm_uses_it(self) -> None:
        transport = ScriptedTransport(
            [
                twofa_error(),
                envelope("vldn_type(auth)_new"),
                envelope("vldn_type(auth)_newer"),
                envelope("sid-after-confirm"),
                envelope({"Документ": [document()], "Навигация": {"ЕстьЕще": "Нет"}}),
            ]
        )
        client = SabyClient(config(), transport)
        with self.assertRaises(SabyCodeRequired):
            client.list_my_tasks_legacy(limit=1)
        resent = client.send_auth_code()
        self.assertTrue(resent["sent"])
        self.assertEqual(resent["phone"], MASKED_PHONE)
        self.assertNotIn(PENDING_SESSION, json.dumps(resent))
        resend = transport.calls[2]
        self.assertEqual(resend["body"]["params"], {"Идентификатор": "vldn_type(auth)_new"})
        self.assertEqual(resend["headers"]["X-SBISSessionID"], PENDING_SESSION)
        self.assertNotIn("Параметр", resend["body"]["params"])
        confirmed = client.confirm_auth_code("12 34-56")
        self.assertEqual(confirmed, {"ok": True, "logged_in": True, "code_required": False})
        confirm = transport.calls[3]
        self.assertEqual(confirm["url"], "https://online.saby.ru/auth/service/")
        self.assertEqual(confirm["body"]["method"], "СБИС.ПодтвердитьВход")
        self.assertEqual(
            confirm["body"]["params"],
            {"Идентификатор": "vldn_type(auth)_newer", "Код": "123456"},
        )
        self.assertEqual(confirm["headers"]["X-SBISSessionID"], PENDING_SESSION)
        result = client.list_my_tasks_legacy(limit=1)
        self.assertEqual(result["count"], 1)
        self.assertEqual(transport.calls[4]["headers"]["X-SBISSessionID"], "sid-after-confirm")
        self.assertEqual(transport.calls[4]["body"]["method"], "СБИС.СписокЗадач")
        self.assertNotIn("sid-after-confirm", json.dumps(result))
        self.assertTrue(client.auth_status()["logged_in"])

    def test_confirm_without_a_string_result_keeps_the_challenge_session(self) -> None:
        transport = ScriptedTransport(
            [
                twofa_error(),
                envelope("vldn_type(auth)_new"),
                envelope(None),
                envelope({"Документ": [], "Навигация": {"ЕстьЕще": "Нет"}}),
            ]
        )
        client = SabyClient(config(), transport)
        with self.assertRaises(SabyCodeRequired):
            client.list_my_tasks_legacy(limit=1)
        client.confirm_auth_code("1234")
        client.list_my_tasks_legacy(limit=1)
        self.assertEqual(transport.calls[3]["headers"]["X-SBISSessionID"], PENDING_SESSION)

    def test_wrong_code_keeps_the_challenge_and_hides_secrets(self) -> None:
        transport = ScriptedTransport(
            [
                twofa_error(),
                envelope("vldn_type(auth)_new"),
                (
                    200,
                    {
                        "jsonrpc": "2.0",
                        "error": {
                            "code": -32000,
                            "message": "неверный код 123456 " + PENDING_SESSION,
                            "data": {"addinfo": {"ИдентификаторСессии": PENDING_SESSION}},
                        },
                        "id": 1,
                    },
                ),
            ]
        )
        client = SabyClient(config(), transport)
        with self.assertRaises(SabyCodeRequired):
            client.list_my_tasks_legacy(limit=1)
        with self.assertRaises(SabyAuthError) as caught:
            client.confirm_auth_code("123456")
        text = str(caught.exception)
        self.assertIn("rejected the confirmation code", text)
        self.assertIn("send_auth_code", text)
        self.assertNotIn("123456", text)
        self.assertNotIn(PENDING_SESSION, text)
        self.assertNotIn("vldn_type(auth)_new", text)
        self.assertNotIn("secret-pass", text)
        self.assertTrue(client.auth_status()["code_required"])
        self.assertIsNone(client.session_id)

    def test_unknown_sms_method_is_not_called(self) -> None:
        transport = ScriptedTransport(
            [twofa_error(send_method="СБИС.ЗаписатьДокумент")]
        )
        client = SabyClient(config(), transport)
        with self.assertRaises(SabyAuthError) as caught:
            client.list_my_tasks_legacy(limit=1)
        self.assertIn("does not call", str(caught.exception))
        self.assertEqual(len(transport.calls), 1)
        self.assertNotIn(PENDING_SESSION, str(caught.exception))

    def test_send_without_a_challenge_starts_login(self) -> None:
        transport = ScriptedTransport([twofa_error(), envelope("vldn_type(auth)_new")])
        client = SabyClient(config(), transport)
        result = client.send_auth_code()
        self.assertTrue(result["code_required"])
        self.assertTrue(result["sent"])
        self.assertEqual(result["phone"], MASKED_PHONE)
        self.assertEqual(len(transport.calls), 2)

    def test_send_stores_a_session_when_sms_is_not_required(self) -> None:
        transport = ScriptedTransport([envelope("sid-direct")])
        client = SabyClient(config(), transport)
        result = client.send_auth_code()
        self.assertTrue(result["logged_in"])
        self.assertFalse(result["sent"])
        self.assertNotIn("sid-direct", json.dumps(result))
        self.assertEqual(client.session_id, "sid-direct")

    def test_confirm_before_login_explains_the_order(self) -> None:
        client = SabyClient(config(), ScriptedTransport([]))
        with self.assertRaises(SabyAuthError) as caught:
            client.confirm_auth_code("1234")
        self.assertIn("send_auth_code", str(caught.exception))

    def test_code_must_be_digits(self) -> None:
        client = SabyClient(config(), ScriptedTransport([]))
        with self.assertRaises(ValueError):
            client.confirm_auth_code("12ab")
        with self.assertRaises(ValueError):
            client.confirm_auth_code("   ")

    def test_tool_error_tells_the_client_to_ask_for_the_code(self) -> None:
        transport = ScriptedTransport([twofa_error(), envelope("vldn_type(auth)_new")])
        client = SabyClient(config(), transport)
        server.set_client(client)
        try:
            with self.assertRaises(ToolError) as caught:
                asyncio.run(server.mcp.call_tool("list_my_tasks", {"limit": 1}))
        finally:
            server.set_client(None)
        text = str(caught.exception)
        self.assertIn("Ask the user", text)
        self.assertIn("confirm_auth_code", text)
        self.assertIn(MASKED_PHONE, text)
        self.assertNotIn(PENDING_SESSION, text)
        self.assertNotIn("secret-pass", text)


class SessionFileTests(unittest.TestCase):
    def test_roundtrip_permissions_and_reload_skips_login(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session"
            store = server.SessionStore(path)
            store.save("sid-stored")
            self.assertEqual(store.load(), "sid-stored")
            if os.name == "posix":
                self.assertTrue(path.read_bytes().startswith(server.PLAIN_SESSION_PREFIX))
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            transport = ScriptedTransport(
                [envelope({"Документ": [document()], "Навигация": {"ЕстьЕще": "Нет"}})]
            )
            client = SabyClient(config(), transport, session_store=store)
            result = client.list_my_tasks_legacy(limit=1)
            self.assertEqual(result["tasks"][0]["id"], "doc-1")
            self.assertEqual(len(transport.calls), 1)
            self.assertEqual(transport.calls[0]["headers"]["X-SBISSessionID"], "sid-stored")
            self.assertNotIn("sid-stored", json.dumps(client.auth_status()))
            store.clear()
            self.assertFalse(path.exists())
            self.assertIsNone(store.load())

    def test_sms_challenge_is_not_written(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session"
            store = server.SessionStore(path)
            transport = ScriptedTransport([twofa_error(), envelope("vldn_type(auth)_new")])
            client = SabyClient(config(), transport, session_store=store)
            with self.assertRaises(SabyCodeRequired):
                client.list_my_tasks_legacy(limit=1)
            self.assertFalse(path.exists())
            self.assertIsNone(client.session_id)

    def test_confirm_persists_the_session_for_the_next_process(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session"
            store = server.SessionStore(path)
            transport = ScriptedTransport(
                [twofa_error(), envelope("vldn_type(auth)_new"), envelope("sid-confirmed")]
            )
            client = SabyClient(config(), transport, session_store=store)
            with self.assertRaises(SabyCodeRequired):
                client.list_my_tasks_legacy(limit=1)
            client.confirm_auth_code("9999")
            self.assertEqual(store.load(), "sid-confirmed")
            self.assertNotIn("sid-confirmed", json.dumps(client.auth_status()))
            follow = ScriptedTransport(
                [envelope({"Документ": [], "Навигация": {"ЕстьЕще": "Нет"}})]
            )
            revived = SabyClient(config(), follow, session_store=server.SessionStore(path))
            revived.list_my_tasks_legacy(limit=1)
            self.assertEqual(follow.calls[0]["headers"]["X-SBISSessionID"], "sid-confirmed")
            self.assertEqual(follow.calls[0]["body"]["method"], "СБИС.СписокЗадач")

    def test_null_confirm_result_persists_the_challenge_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session"
            store = server.SessionStore(path)
            transport = ScriptedTransport(
                [twofa_error(), envelope("vldn_type(auth)_new"), envelope(None)]
            )
            client = SabyClient(config(), transport, session_store=store)
            with self.assertRaises(SabyCodeRequired):
                client.list_my_tasks_legacy(limit=1)
            client.confirm_auth_code("9999")
            self.assertEqual(store.load(), PENDING_SESSION)

    def test_expired_session_is_replaced_on_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session"
            store = server.SessionStore(path)
            store.save("sid-old")
            transport = ScriptedTransport(
                [
                    (401, "Not authorized"),
                    envelope("sid-new"),
                    envelope({"Документ": [], "Навигация": {"ЕстьЕще": "Нет"}}),
                ]
            )
            client = SabyClient(config(), transport, session_store=store)
            self.assertEqual(client.session_id, "sid-old")
            client.list_my_tasks_legacy(limit=1)
            self.assertEqual(store.load(), "sid-new")
            self.assertEqual(transport.calls[2]["headers"]["X-SBISSessionID"], "sid-new")

    def test_expired_session_then_sms_clears_the_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session"
            store = server.SessionStore(path)
            store.save("sid-old")
            transport = ScriptedTransport(
                [(401, "Not authorized"), twofa_error(), envelope("vldn_type(auth)_new")]
            )
            client = SabyClient(config(), transport, session_store=store)
            with self.assertRaises(SabyCodeRequired) as caught:
                client.list_my_tasks_legacy(limit=1)
            self.assertIn("confirm_auth_code", str(caught.exception))
            self.assertFalse(path.exists())
            self.assertIsNone(store.load())
            self.assertTrue(client.auth_status()["code_required"])

    def test_custom_protector_hides_the_id_and_roundtrips(self) -> None:
        def protect(data: bytes) -> bytes:
            return bytes(byte ^ 0xA5 for byte in data)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session"
            store = server.SessionStore(path, protect=protect, unprotect=protect)
            store.save("sid-hidden-value")
            raw = path.read_bytes()
            self.assertTrue(raw.startswith(server.DPAPI_SESSION_PREFIX))
            self.assertNotIn(b"sid-hidden-value", raw)
            self.assertEqual(store.load(), "sid-hidden-value")

    def test_dpapi_file_is_refused_on_this_platform(self) -> None:
        if os.name == "nt":
            self.skipTest("Windows can decrypt a DPAPI session file.")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session"
            path.write_bytes(server.DPAPI_SESSION_PREFIX + b"not-the-session")
            store = server.SessionStore(path)
            with self.assertRaises(SabyAuthError) as caught:
                store.load()
            self.assertIn("DPAPI", str(caught.exception))
            self.assertNotIn("not-the-session", str(caught.exception))

    def test_session_path_from_env_and_defaults(self) -> None:
        custom = server.session_file_from_env({"SABY_SESSION_FILE": "~/saby-session"})
        self.assertEqual(custom, Path.home() / "saby-session")
        windows = server.default_session_path(
            {"LOCALAPPDATA": r"C:\Users\ivan\AppData\Local"},
            platform="win32",
            home=Path("/home/ivan"),
        )
        self.assertEqual(
            windows,
            Path(r"C:\Users\ivan\AppData\Local") / "saby-tasks-mcp" / "session",
        )
        linux = server.default_session_path(
            {"XDG_DATA_HOME": "/data"},
            platform="linux",
            home=Path("/home/ivan"),
        )
        self.assertEqual(linux, Path("/data/saby-tasks-mcp/session"))

    def test_dotenv_fills_gaps_and_does_not_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "\n".join(
                    [
                        "# comment",
                        "SABY_LOGIN=from-file",
                        "export SABY_PASSWORD='from-file'",
                        'SABY_ACCOUNT="900"',
                        "SABY_MCP_TOKEN=already-set-should-stay",
                        "NOT A LINE",
                    ]
                ),
                encoding="utf-8",
            )
            env = {"SABY_LOGIN": "already", "SABY_MCP_TOKEN": ""}
            server.load_dotenv(path, env)
            self.assertEqual(env["SABY_LOGIN"], "already")
            self.assertEqual(env["SABY_PASSWORD"], "from-file")
            self.assertEqual(env["SABY_ACCOUNT"], "900")
            self.assertEqual(env["SABY_MCP_TOKEN"], "already-set-should-stay")


class HttpAuthTests(unittest.TestCase):
    def test_http_mode_refuses_a_missing_or_short_token(self) -> None:
        secret = "short-token-value"
        with self.assertRaises(SystemExit) as caught:
            server.activate([], {"SABY_MCP_TRANSPORT": "http", "SABY_MCP_TOKEN": secret})
        self.assertIn("SABY_MCP_TOKEN", str(caught.exception))
        self.assertNotIn(secret, str(caught.exception))
        with self.assertRaises(SystemExit):
            server.activate([], {"SABY_MCP_TRANSPORT": "http"})
        with self.assertRaises(SystemExit):
            server.activate([], {"SABY_MCP_TRANSPORT": "http", "SABY_MCP_TOKEN": "x" * 31})
        with self.assertRaises(SystemExit):
            server.activate([], {"SABY_MCP_TRANSPORT": "http", "SABY_MCP_TOKEN": ("y" * 32) + " z"})

    def test_defaults_and_flag_override(self) -> None:
        defaults = server.resolve_serve_settings([], {})
        self.assertEqual(defaults.transport, "stdio")
        self.assertEqual(defaults.host, "127.0.0.1")
        self.assertEqual(defaults.port, 8765)
        token = "a" * 32
        http = server.activate([], {"SABY_MCP_TRANSPORT": "streamable-http", "SABY_MCP_TOKEN": token})
        self.assertEqual(http.transport, "http")
        self.assertEqual(http.token, token)
        self.assertEqual(http.host, "127.0.0.1")
        self.assertEqual(http.port, 8765)
        overridden = server.activate(
            ["--transport", "stdio", "--host", "127.0.0.1", "--port", "9000"],
            {
                "SABY_MCP_TRANSPORT": "http",
                "SABY_MCP_HOST": "0.0.0.0",
                "SABY_MCP_PORT": "1",
                "SABY_MCP_TOKEN": token,
            },
        )
        self.assertEqual(overridden.transport, "stdio")
        self.assertEqual(overridden.host, "127.0.0.1")
        self.assertEqual(overridden.port, 9000)
        self.assertNotIn(token, repr(overridden))

    def test_token_compare(self) -> None:
        good = "b" * 40
        self.assertTrue(server.token_matches(good, good))
        self.assertFalse(server.token_matches(good, "c" * 40))
        self.assertFalse(server.token_matches(good, good + "x"))
        self.assertFalse(server.token_matches("", good))
        self.assertFalse(server.token_matches("Bearer " + good, good))

    def test_bearer_middleware_rejects_and_accepts(self) -> None:
        token = "d" * 32
        seen: list[str] = []

        async def ok_app(scope: dict[str, Any], receive: Any, send: Any) -> None:
            del receive
            seen.append(scope["path"])
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        app = server.BearerTokenMiddleware(ok_app, token)

        async def statuses() -> list[tuple[int, str]]:
            found = []
            for headers in (
                {},
                {"authorization": "Basic " + token},
                {"authorization": "Bearer " + ("e" * 32)},
                {"authorization": "Bearer " + token},
            ):
                found.append(await _asgi_status(app, headers))
            return found

        results = asyncio.run(statuses())
        self.assertEqual([item[0] for item in results], [401, 401, 401, 204])
        self.assertIn("Bearer", results[0][1])
        self.assertNotIn("resource_metadata", results[0][1])
        self.assertEqual(seen, ["/mcp"])
        self.assertNotIn(token, repr(app))

    def test_streamable_app_requires_the_bearer_on_the_mcp_path(self) -> None:
        from starlette.testclient import TestClient

        token = "f" * 48
        app = server.build_http_app(token, host="127.0.0.1", allowed_hosts=[])
        paths = [getattr(route, "path", None) for route in app.routes]
        self.assertIn("/mcp", paths)
        with TestClient(app) as client:
            denied = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
            self.assertEqual(denied.status_code, 401)
            self.assertIn("Bearer", denied.headers.get("www-authenticate", ""))
            self.assertNotIn("resource_metadata", denied.headers.get("www-authenticate", ""))
            wrong = client.get(
                "/not-a-route",
                headers={"Authorization": "Bearer " + ("g" * 48)},
            )
            self.assertEqual(wrong.status_code, 401)
            opened = client.get("/not-a-route", headers={"Authorization": "Bearer " + token})
            self.assertEqual(opened.status_code, 404)

    def test_tunnel_host_is_allowed_until_an_allowlist_is_set(self) -> None:
        from mcp.server.transport_security import TransportSecurityMiddleware
        from starlette.requests import Request

        def request_for(host: str) -> Request:
            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": "/mcp",
                "raw_path": b"/mcp",
                "query_string": b"",
                "headers": [
                    (b"host", host.encode("ascii")),
                    (b"content-type", b"application/json"),
                ],
                "client": ("127.0.0.1", 1),
                "server": ("127.0.0.1", 8765),
            }
            return Request(scope)

        async def check() -> tuple[Any, Any, Any]:
            open_gate = TransportSecurityMiddleware(server.transport_security_for([]))
            closed = TransportSecurityMiddleware(
                server.transport_security_for(["xyz.trycloudflare.com"])
            )
            tunnel = await open_gate.validate_request(
                request_for("xyz.trycloudflare.com"), is_post=True
            )
            allowed = await closed.validate_request(
                request_for("xyz.trycloudflare.com"), is_post=True
            )
            rejected = await closed.validate_request(request_for("evil.example"), is_post=True)
            return tunnel, allowed, rejected

        tunnel, allowed, rejected = asyncio.run(check())
        self.assertIsNone(tunnel)
        self.assertIsNone(allowed)
        self.assertIsNotNone(rejected)
        self.assertEqual(rejected.status_code, 421)


async def _asgi_status(app: Any, headers: dict[str, str]) -> tuple[int, str]:
    status: dict[str, Any] = {}

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            status["code"] = message["status"]
            pairs = []
            for key, value in message.get("headers", []):
                pairs.append(key.decode("latin-1") + ": " + value.decode("latin-1"))
            status["headers"] = "\n".join(pairs)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/mcp",
        "raw_path": b"/mcp",
        "query_string": b"",
        "headers": [(key.encode("latin-1"), value.encode("latin-1")) for key, value in headers.items()],
        "client": ("127.0.0.1", 9),
        "server": ("127.0.0.1", 8765),
    }
    await app(scope, receive, send)
    return int(status["code"]), str(status.get("headers", ""))


def plan_recordset(names: list[str], rows: list[list[Any]], n: Any = False) -> dict[str, Any]:
    return {"f": 0, "d": rows, "s": [{"n": c, "t": "Строка"} for c in names], "_type": "recordset", "n": n}


class WorkPlanTests(unittest.TestCase):
    def plan_head(self) -> dict[str, Any]:
        names = ["@Документ", "Проект.ПланДатаНач", "Проект.ПланДатаКнц", "Проект.ОбъектПланирования", "РП.Название"]
        return {"f": 0, "d": [500, "2026-12-01", "2026-12-31", 977, "декабрь 2026, Списки"], "s": [{"n": c, "t": "Строка"} for c in names], "_type": "record"}

    def test_plan_items_are_grouped_by_employee_with_capacity(self) -> None:
        sched = {
            "f": 3,
            "d": [2, None, 0.5, 18.0, 18.0, 0, 4, 0, {"f": 5, "d": [[{"ВсеДни": 3, "Период": "28.12 - 30.12", "РабочиеДни": 3}]], "s": [{"n": "Ежегодный отпуск", "t": "x"}], "_type": "record"}, {}, {"f": 4, "d": [], "_type": "recordset"}, 4],
            "s": [{"n": n, "t": "x"} for n in ["КоличествоРабот", "ВремяВДругихПланах", "ПрочееФактВремя", "РабочиеДни", "РабочиеДниПоГрафику", "БольничныеДни", "ОтпускПланДни", "ОтпускФактДни", "ОтпускПодсказка", "БольничныйПодсказка", "События", "СобытияФактДни"]],
            "_type": "record",
        }
        names = ["Ид", "Раздел@", "@СвязьДокументов", "ДокументСледствие", "РП.Название", "РП.ПланВремя", "РП.ФактВремя", "ПунктПлана.Состояние", "РП.ГрафикиРабот", "РП.СписокИсполнителей"]
        items = plan_recordset(
            names,
            [
                ["777", True, None, None, "Петров Пётр", 3.0, 0.5, None, sched, None],
                ["11777", None, 11, 9001, "Горячие клавиши", 2.5, None, 1, None, None],
                ["12777", None, 12, 9002, "Статья в wi", 0.5, None, 2, None, None],
                ['{"s": 777}', True, None, None, "Вне плана", None, 0.5, None, None, None],
            ],
        )
        unplanned = plan_recordset(["@Лицо", "Название", "Время", "Всего", "ВремяВТекущемПлане", "ВремяВДругихПланах"], [[[777], "Петров Пётр", 15.0, 18.0, 3.0, 0.0]])
        client, transport = client_with([envelope(self.plan_head()), envelope(items), envelope(unplanned)])
        result = client.get_work_plan(500)
        methods = [c["body"]["method"] for c in transport.calls]
        self.assertEqual(methods, ["ПланРабот.ПрочитатьДляУчастника", "ПунктПлана.СписокПунктов", "ПланРабот.UnplannedTime"])
        self.assertTrue(all(c["body"]["protocol"] == 7 for c in transport.calls))
        flt = transport.calls[1]["body"]["params"]["Фильтр"]
        types = {col["n"]: col["t"] for col in flt["s"]}
        self.assertEqual(types["ПланДатаНач"], "Дата")
        values = dict(zip([col["n"] for col in flt["s"]], flt["d"]))
        self.assertEqual((values["ИдПлана"], values["ИдОП"], values["ПланДатаКнц"]), (500, 977, "2026-12-31"))
        self.assertEqual(len(result["employees"]), 1)
        person = result["employees"][0]
        self.assertEqual(person["name"], "Петров Пётр")
        self.assertEqual(person["capacity"]["working_days"], 18.0)
        self.assertEqual(person["capacity"]["vacation_plan_days"], 4)
        self.assertEqual(person["capacity"]["vacation_periods"], ["28.12 - 30.12 (3 раб.)"])
        self.assertEqual([i["planned_days"] for i in person["items"]], [2.5, 0.5])
        self.assertEqual(person["fact_days_outside_plan"], 0.5)
        self.assertEqual(result["capacity"][0]["free_days"], 15.0)
        result = None
        client, _ = client_with([envelope(self.plan_head()), envelope(items), envelope(unplanned)])
        open_only = client.get_work_plan(500, include_done=False)
        self.assertEqual([i["name"] for i in open_only["employees"][0]["items"]], ["Горячие клавиши"])

    def test_list_work_plans_filters_by_period(self) -> None:
        names = ["@Документ", "Название", "ПериодПлана", "Проект.ПланДатаНач", "Проект.ПланДатаКнц", "Проект.ОбъектПланирования", "РП.ПроцентВыполнения"]
        rows = [
            [500, "Списки", "декабрь 2026", "2026-12-01", "2026-12-31", 977, {"Выполнено": 5}],
            [501, "Списки", "январь 2027", "2027-01-01", "2027-01-31", 977, None],
        ]
        client, transport = client_with([envelope(plan_recordset(names, rows))])
        result = client.list_work_plans(977, "2026-12-01", "2026-12-31")
        self.assertEqual([p["id"] for p in result["plans"]], [500])
        self.assertEqual(result["plans"][0]["name"], "декабрь 2026, Списки")
        self.assertEqual(result["plans"][0]["percent_done"], 5)
        flt = transport.calls[0]["body"]["params"]["Фильтр"]
        values = dict(zip([col["n"] for col in flt["s"]], flt["d"]))
        self.assertEqual((values["МастерФильтр"], values["ФильтрДатаС"], values["ФильтрДатаП"]), (977, "2026-12-01", "2026-12-31"))

    def test_bad_ids_do_not_call_saby(self) -> None:
        client, transport = client_with([])
        for call in (
            lambda: client.get_work_plan(0),
            lambda: client.get_project(True),
            lambda: client.list_employee_projects(-5),
            lambda: client.list_work_plans(977, "2026-12-31", "2026-12-01"),
            lambda: client.work_calendar("2026-12-01", "2026-12-31", calendar="bad"),
        ):
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(transport.calls, [])


class ProjectTests(unittest.TestCase):
    def test_employee_projects_keep_active_and_sort_by_deadline(self) -> None:
        names = ["@Документ", "Название", "СостояниеПроекта", "Срок", "Роль", "СуммПланДни", "Ресурсы", "Фамилия", "Имя"]
        rows = [
            [1, "Старый", 7, "2024-01-01", None, None, 1.0, "Петров", "Пётр"],
            [2, "Поздний", 10, "2027-02-06", "Руководитель", "67.5", 89.9, "Иванов", "Иван"],
            [3, "Ранний", 10, "2026-12-13", None, "3", 1.8, "Иванов", "Иван"],
        ]
        client, transport = client_with([envelope(plan_recordset(names, rows))])
        result = client.list_employee_projects(12345)
        self.assertEqual([p["id"] for p in result["projects"]], [3, 2])
        self.assertEqual(result["projects"][1]["person_planned_days"], 67.5)
        self.assertEqual(result["projects"][0]["owner"], "Иванов Иван")
        flt = transport.calls[0]["body"]["params"]["Фильтр"]
        self.assertEqual(dict(zip([c["n"] for c in flt["s"]], flt["d"]))["Лицо"], 12345)
        client, _ = client_with([envelope(plan_recordset(names, rows))])
        self.assertEqual(client.list_employee_projects(12345, active_only=False)["count"], 3)

    def test_project_reads_participants_stages_and_active_tasks(self) -> None:
        participants = plan_recordset(["Лицо", "Название", "Метка", "Лицо.Подразделение"], [[12345, "Иванов Иван", "Руководитель проекта", "Отдел разработки"]])
        stages = plan_recordset(
            ["Ид", "ДокументРасширение.Название", "Проект.ПланДатаКнц", "СуммПланДни", "СуммФактДни", "РП.ПоляДляРендера", "stage_errors"],
            [["10", "Разработка ТЗ", "2026-05-29", "5", "7.1", {"Срок": {"Просрочено": True, "ПросроченоДней": 193}}, [{"error_description": "Этап просрочен"}]]],
        )
        tasks = plan_recordset(["@Документ", "Исполнитель.Название", "ДокументРасширение.Срок", "Веха.Название"], [[1, "Сигалевская Анна", "2026-12-10 23:59:00+03", None], [2, "Сигалевская Анна", None, None]])
        client, transport = client_with([envelope(participants), envelope(stages), envelope(tasks)])
        result = client.get_project(500000001)
        self.assertEqual([c["body"]["method"] for c in transport.calls], ["Проект.ParticipantList", "Проект.StageTaskList", "Проект.СписокАктивныхЗадач"])
        self.assertEqual(result["participants"][0]["role"], "Руководитель проекта")
        self.assertEqual(result["stages"][0]["overdue_days"], 193)
        self.assertEqual(result["stages"][0]["planned_days"], 5.0)
        self.assertEqual(result["active_tasks"][0]["deadline"], "2026-12-10")
        self.assertEqual(result["active_tasks_by_executor"], {"Сигалевская Анна": 2})

    def test_work_calendar_uses_business_calendar_service(self) -> None:
        cal = {"f": 0, "d": [["2026-12-31", 1, ""], ["2026-12-30", 0, None]], "s": [{"n": "Дата", "t": "Дата"}, {"n": "Тип", "t": "Число целое"}, {"n": "Название", "t": "Строка"}], "_type": "recordset"}
        client, transport = client_with([envelope(cal)])
        result = client.work_calendar("2026-12-30", "2026-12-31")
        self.assertEqual(transport.calls[0]["url"], "https://online.saby.ru/business-calendar/service/")
        self.assertEqual(result["working_days"], 1)

    def test_new_methods_are_on_the_allowlist_and_nothing_writes(self) -> None:
        for method in server.PLAN_METHODS:
            self.assertIn(method, READ_ONLY_METHODS)
            self.assertNotRegex(method, r"(Записать|Создать|Удалить|Изменить|Save|Create|Delete|Update|Set)")


THEME = "01a00000-0000-7000-8000-000000000005"
MESSAGE_COLUMNS = ["id", "cursor", "datetime", "files", "text", "recipientNames", "personName", "readIsMy", "isOutgoing", "replyMessageId"]
FILE_SCHEMA = [{"n": "attachId", "t": "Строка"}, {"n": "fileName", "t": "Строка"}, {"n": "size", "t": "Число целое"}, {"n": "Deleted", "t": "Логическое"}]


def message_row(n: int, *, minute: int, text: Any = None, outgoing: bool = False, files: list[list[Any]] | None = None) -> list[Any]:
    stamp = f"2026-12-08 12:{minute:02d}:00.000+03"
    return [
        f"msg-{n}",
        {"field": "ДатаВремя", "timestamp": stamp, "value": stamp},
        stamp,
        {"f": 1, "d": files or [], "s": FILE_SCHEMA, "_type": "recordset"},
        text,
        ["Иванов Иван"],
        "Петров Пётр",
        True,
        outgoing,
        None,
    ]


def message_result(rows: list[list[Any]], more: Any) -> dict[str, Any]:
    return {"f": 0, "s": [{"n": n, "t": "Строка"} for n in MESSAGE_COLUMNS], "d": rows, "n": more, "_type": "recordset"}


def rpc_error(message: str) -> tuple[int, Any]:
    return 200, {"jsonrpc": "2.0", "error": {"code": -32000, "message": message, "details": "", "type": "warning"}, "id": 1}


class DialogMessagesTests(unittest.TestCase):
    def test_request_shape_parsing_and_no_mark_read(self) -> None:
        rich = json.dumps([["p", {"version": "2"}, "Привет, ", ["b", "мир"]]], ensure_ascii=False)
        rows = [
            message_row(1, minute=1, text=rich, files=[["a1", "лог.txt", 120, False], ["a2", "old.png", 5, True]]),
            message_row(2, minute=5, text="ответ", outgoing=True),
        ]
        client, transport = client_with([envelope(message_result(rows, {"before": True, "after": False}))])
        result = client.read_dialog_messages(THEME, limit=2)
        self.assertEqual(len(transport.calls), 1)
        call = transport.calls[0]
        self.assertEqual(call["url"], "https://online.saby.ru/msg/service/")
        self.assertEqual(call["body"]["method"], "Message.List")
        self.assertEqual(call["body"]["protocol"], 7)
        flt = call["body"]["params"]["Фильтр"]
        values = {col["n"]: value for col, value in zip(flt["s"], flt["d"])}
        self.assertEqual(values["fromTheme"], THEME)
        self.assertEqual((values["order"], values["orderField"], values["scrollDirection"]), ("desc", "datetime", "up"))
        self.assertIs(values["textAsTemplate"], True)
        self.assertEqual(call["body"]["params"]["Навигация"]["d"], ["bothways", True, 2, None])
        self.assertEqual([m["id"] for m in result["messages"]], ["msg-1", "msg-2"])
        first, second = result["messages"]
        self.assertEqual(first["text"], "Привет, мир")
        self.assertEqual(first["files"], [{"name": "лог.txt", "size": 120}])
        self.assertEqual(first["at"], "2026-12-08T12:01:00+03:00")
        self.assertEqual(first["author"], "Петров Пётр")
        self.assertIs(first["outgoing"], False)
        self.assertIs(second["outgoing"], True)
        self.assertIs(first["read_by_me"], True)
        self.assertTrue(result["has_older"])
        self.assertEqual(server.decode_cursor(result["older_cursor"])["value"], "2026-12-08 12:01:00.000+03")
        for c in transport.calls:
            self.assertNotIn("Пометить", c["body"]["method"])

    def test_older_pages_use_backward_cursor_of_oldest_row(self) -> None:
        page1 = [message_row(n, minute=n) for n in range(10, 30)]
        page2 = [message_row(n, minute=n) for n in range(1, 6)]
        client, transport = client_with(
            [envelope(message_result(page1, {"before": True, "after": False})), envelope(message_result(page2, False))]
        )
        result = client.read_dialog_messages(THEME, limit=25)
        self.assertEqual(result["count"], 25)
        nav = transport.calls[1]["body"]["params"]["Навигация"]
        self.assertEqual(nav["d"][0], "backward")
        self.assertEqual(nav["d"][2], 5)
        self.assertEqual(nav["d"][3]["d"][0]["value"], "2026-12-08 12:10:00.000+03")
        self.assertEqual(result["messages"][0]["id"], "msg-1")
        self.assertEqual(result["messages"][-1]["id"], "msg-29")
        self.assertFalse(result["has_older"])
        self.assertIsNone(result["older_cursor"])

    def test_limit_inside_a_page_keeps_has_older(self) -> None:
        rows = [message_row(n, minute=n) for n in range(1, 6)]
        client, _transport = client_with([envelope(message_result(rows, {"before": False, "after": False}))])
        result = client.read_dialog_messages(THEME, limit=2)
        self.assertEqual([m["id"] for m in result["messages"]], ["msg-4", "msg-5"])
        self.assertTrue(result["has_older"])
        self.assertEqual(server.decode_cursor(result["older_cursor"])["value"], "2026-12-08 12:04:00.000+03")

    def test_before_cursor_is_sent_on_first_call(self) -> None:
        cursor = server.encode_cursor({"field": "ДатаВремя", "value": "2026-12-08 12:00:00+03"})
        self.assertFalse(cursor.startswith("{"))
        client, transport = client_with([envelope(message_result([], False))])
        result = client.read_dialog_messages(THEME, limit=5, before=cursor)
        nav = transport.calls[0]["body"]["params"]["Навигация"]
        self.assertEqual(nav["d"][0], "backward")
        self.assertEqual(nav["d"][3]["d"][0]["value"], "2026-12-08 12:00:00+03")
        self.assertEqual(result["messages"], [])

    def test_bad_input_sends_nothing(self) -> None:
        client, transport = client_with([])
        with self.assertRaises(ValueError):
            client.read_dialog_messages("not-a-theme")
        with self.assertRaises(ValueError):
            client.read_dialog_messages(THEME, limit=0)
        with self.assertRaises(ValueError):
            client.read_dialog_messages(THEME, before="{oops")
        self.assertEqual(transport.calls, [])


MR_VERSION = "500000009"
MR_TITLE = "Ошибка на стенде №12085276 от 2026-12-08 Есина А.В."
MR_DESC = "https://online.saby.ru/doc/01a00000-0000-7000-8000-000000000003?client=3"
MR_MILESTONE = "27.1000 online/inside (27.1000 Platforma)"
BRANCH = "26.6200/feature/dev/eip-light"


def attach_result(version: str = MR_VERSION) -> dict[str, Any]:
    return {
        "f": 0,
        "s": [{"n": "attachId", "t": "Строка"}, {"n": "redactionId", "t": "Строка"}, {"n": "fileName", "t": "Строка"}, {"n": "typeDoc", "t": "Строка"}, {"n": "Deleted", "t": "Логическое"}],
        "d": [["500000008", version, "merge request.xml", "MergeRequest", False]],
        "n": False,
        "_type": "recordset",
    }


def mr_read_result(params: str = "") -> dict[str, Any]:
    state = {"f": 3, "d": [{"f": 4, "d": ["На выполнение"], "s": [{"n": "Название", "t": "Строка"}], "_type": "record"}], "s": [{"n": "АктивныйЭтап", "t": "Запись"}], "_type": "record"}
    doc = {"f": 1, "d": [True, {"f": 2, "d": [state], "s": [{"n": "Обработка", "t": "Запись"}], "_type": "record"}], "s": [{"n": "Черновик", "t": "Логическое"}, {"n": "Состояние", "t": "Запись"}], "_type": "record"}
    mile = {"f": 5, "d": [[500000002, "27.1100 online/inside (27.1000 Platforma)", "2027-02-06"]], "s": [{"n": "ИдВехи", "t": "Число целое"}, {"n": "ДокументРасширение.Название", "t": "Строка"}, {"n": "ДокументРасширение.Срок", "t": "Дата"}], "_type": "recordset"}
    return {
        "f": 0,
        "d": [500000007, "01a00000-0000-7000-8000-000000000004", params, doc, mile],
        "s": [{"n": "@Документ", "t": "Число целое"}, {"n": "ИдентификаторДокумента", "t": "UUID"}, {"n": "ДокументРасширение.Параметры", "t": "Строка"}, {"n": "РП.Документ", "t": "Запись"}, {"n": "РП.ВехаДокумента", "t": "Выборка"}],
        "_type": "record",
    }


def mr_description() -> dict[str, Any]:
    return {"f": 0, "d": [MR_TITLE, MR_DESC], "s": [{"n": "Заголовок", "t": "Строка"}, {"n": "Описание", "t": "Строка"}], "_type": "record"}


def mr_read_script(params: str = "") -> list[tuple[int, Any]]:
    return [envelope(attach_result()), envelope(mr_read_result(params)), envelope(mr_description()), envelope(MR_MILESTONE)]


class MergeRequestTests(unittest.TestCase):
    def methods(self, transport: ScriptedTransport) -> list[str]:
        return [c["body"]["method"] for c in transport.calls]

    def test_preview_reads_and_checks_branch_without_writes(self) -> None:
        client, transport = client_with(mr_read_script() + [envelope(3663)])
        result = client.preview_merge_request(mr_document_id=500000007, branch=BRANCH)
        self.assertEqual(
            self.methods(transport),
            ["СлужЗап.AttachList", "MergeRequest.ReadByExternalDocVersion", "MergeRequest.GetDescriptionByVersion", "MergeRequest.ChangeMileNameByVerId", "MergeRequest.CheckBranches"],
        )
        for method in self.methods(transport):
            self.assertNotIn(method, server.WRITE_METHODS)
        self.assertEqual(transport.calls[0]["body"]["params"]["Фильтр"]["d"], ["500000007", None])
        self.assertEqual(transport.calls[1]["body"]["params"], {"ВерсияДокумента": MR_VERSION})
        self.assertEqual(transport.calls[3]["body"]["params"], {"ИмяХранилища": "saby/wasaby-controls", "ВерсияДокумента": MR_VERSION})
        self.assertEqual(transport.calls[4]["url"], "https://online.saby.ru/automerge-facade/service/")
        self.assertEqual(transport.calls[4]["body"]["params"], {"ИмяПроекта": "saby/wasaby-controls", "ИмяВетки": BRANCH, "ИмяВехи": MR_MILESTONE})
        self.assertEqual(transport.calls[1]["url"], "https://online.saby.ru/service/")
        self.assertTrue(result["ready_to_create"])
        self.assertEqual(result["title"], MR_TITLE)
        self.assertEqual(result["stage"], "На выполнение")
        self.assertIs(result["draft"], True)
        self.assertEqual(result["document_milestone"], "27.1100 online/inside (27.1000 Platforma)")
        self.assertEqual(result["would_call"]["params"]["Заголовок"], MR_TITLE)
        self.assertEqual(result["would_call"]["params"]["ИмяВехи"], MR_MILESTONE)
        self.assertEqual(result["writes_done"], [])

    def test_preview_reports_missing_branch(self) -> None:
        client, _transport = client_with(mr_read_script() + [rpc_error("Не найдена ветка 27.1000/feature/dev/tests-right")])
        result = client.preview_merge_request(mr_document_id=500000007, branch="27.1000/feature/dev/tests-right")
        self.assertFalse(result["branch_check"]["ok"])
        self.assertIn("Не найдена ветка", result["branch_check"]["error"])
        self.assertFalse(result["ready_to_create"])

    def test_preview_shows_existing_merge_requests(self) -> None:
        params = '"FirstTerm"=>"2026-12-15", "MergeRequest1"=>"https://git/mr/2", "MergeRequest0"=>"https://git/mr/1"'
        client, _transport = client_with(mr_read_script(params))
        result = client.preview_merge_request(mr_document_id=500000004)
        self.assertEqual(result["existing_merge_requests"], ["https://git/mr/1", "https://git/mr/2"])
        self.assertFalse(result["ready_to_create"])

    def test_preview_without_document_sends_nothing_unless_milestone(self) -> None:
        client, transport = client_with([envelope(3663)])
        result = client.preview_merge_request(branch=BRANCH)
        self.assertEqual(transport.calls, [])
        self.assertIsNone(result["branch_check"])
        result = client.preview_merge_request(branch=BRANCH, milestone=MR_MILESTONE)
        self.assertEqual(self.methods(transport), ["MergeRequest.CheckBranches"])
        self.assertTrue(result["branch_check"]["ok"])

    def test_create_requires_confirm(self) -> None:
        client, transport = client_with([])
        with self.assertRaises(ValueError):
            client.create_merge_request(branch=BRANCH, task_id=500000005)
        with self.assertRaises(ValueError):
            client.create_merge_request(branch=BRANCH, confirm=True)
        with self.assertRaises(ValueError):
            client.create_merge_request(branch="bad branch", task_id=1, confirm=True)
        self.assertEqual(transport.calls, [])

    def test_write_methods_are_refused_on_the_read_path(self) -> None:
        client, transport = client_with([])
        for method in server.WRITE_METHODS:
            with self.assertRaises(SabyApiError):
                client.call(method, {})
        with self.assertRaises(SabyApiError):
            client.call("PublicMsgApi.СПометитьДиалогПрочитанным", {"Тема": THEME})
        self.assertEqual(transport.calls, [])
        with self.assertRaises(SabyApiError):
            client.call_write("MergeRequest.CheckBranches", {})

    def test_create_from_task_follows_the_recorded_flow(self) -> None:
        card = {"f": 0, "d": [500000005, "2026-12-08"], "s": [{"n": "@Документ", "t": "Число целое"}, {"n": "Дата", "t": "Дата"}], "_type": "record"}
        created = {"f": 0, "d": [500000007, "2026-12-08"], "s": [{"n": "@Документ", "t": "Число целое"}, {"n": "Дата", "t": "Дата"}], "_type": "record"}
        urls = ["https://git.sbis.ru/saby/wasaby-controls/-/merge_requests/1", "https://git.sbis.ru/saby/wasaby-controls/-/merge_requests/2"]
        saved = '"MergeRequest0"=>"%s", "MergeRequest1"=>"%s"' % tuple(urls)
        check = [envelope(attach_result()), envelope(fed_result(urls))] + mr_read_script(saved)[1:]
        client, transport = client_with(
            [envelope(card), envelope(created)] + mr_read_script() + [envelope(3663), envelope(urls), envelope(urls)] + check
        )
        result = client.create_merge_request(branch=BRANCH, task_id=500000005, confirm=True)
        self.assertEqual(
            self.methods(transport),
            [
                "СлужЗап.ПрочитатьДляУчастника",
                "Документ.CreateLinkedDocument",
                "СлужЗап.AttachList",
                "MergeRequest.ReadByExternalDocVersion",
                "MergeRequest.GetDescriptionByVersion",
                "MergeRequest.ChangeMileNameByVerId",
                "MergeRequest.CheckBranches",
                "MergeRequest.CreateRequests",
                "MergeRequest.RefreshMRTemplate",
                "СлужЗап.AttachList",
                "ФЭД.Получить",
                "MergeRequest.ReadByExternalDocVersion",
                "MergeRequest.GetDescriptionByVersion",
                "MergeRequest.ChangeMileNameByVerId",
            ],
        )
        self.assertEqual(
            transport.calls[8]["body"]["params"],
            {"Документ": 500000007, "Ссылки": urls, "ЧтоОбновлять": [], "ЧтоТестировать": None},
        )
        self.assertEqual(transport.calls[8]["url"], "https://online.saby.ru/service/")
        self.assertTrue(result["links_saved"])
        self.assertIsNone(result["note"])
        self.assertEqual(result["links_check"]["parameter_links"], urls)
        self.assertEqual(transport.calls[0]["body"]["params"], {"ИдО": "500000005", "ИмяМетода": "СлужЗап.Список", "ДопПоля": {"ИмяОбъекта": "СлужЗап"}})
        linked = transport.calls[1]["body"]["params"]
        values = {col["n"]: value for col, value in zip(linked["Params"]["s"], linked["Params"]["d"])}
        self.assertEqual(values["ИдРегламентаСледствие"], "f3384eb8-bc07-11e4-8552-00505691577e")
        self.assertEqual(values["НазваниеРегламента"], "Merge request")
        self.assertEqual(linked["BaseDocument"], card)
        self.assertEqual(transport.calls[2]["body"]["params"]["Фильтр"]["d"][0], "500000007")
        self.assertEqual(
            transport.calls[7]["body"]["params"],
            {"ИмяПроекта": "saby/wasaby-controls", "ИмяВетки": BRANCH, "Заголовок": MR_TITLE, "Описание": MR_DESC, "ИмяВехи": MR_MILESTONE},
        )
        self.assertEqual(transport.calls[7]["url"], "https://online.saby.ru/automerge-facade/service/")
        self.assertTrue(result["created"])
        self.assertEqual(result["merge_requests"], urls)
        self.assertEqual(
            [w["method"] for w in result["writes_done"]],
            ["Документ.CreateLinkedDocument", "MergeRequest.CreateRequests", "MergeRequest.RefreshMRTemplate"],
        )
        self.assertFalse(client._write_scope)

    def test_create_stops_before_create_requests_when_branch_is_missing(self) -> None:
        client, transport = client_with(mr_read_script() + [rpc_error("Не найдена ветка x/y")])
        result = client.create_merge_request(branch="x/y", mr_document_id=500000007, confirm=True)
        self.assertFalse(result["created"])
        self.assertIn("Не найдена ветка", result["reason"])
        self.assertNotIn("MergeRequest.CreateRequests", self.methods(transport))
        self.assertEqual(result["writes_done"], [])

    def test_create_refuses_document_with_merge_requests_and_wrong_milestone(self) -> None:
        client, transport = client_with(mr_read_script('"MergeRequest0"=>"https://git/mr/1"'))
        result = client.create_merge_request(branch=BRANCH, mr_document_id=500000004, confirm=True)
        self.assertFalse(result["created"])
        self.assertNotIn("MergeRequest.CheckBranches", self.methods(transport))
        client, transport = client_with(mr_read_script())
        result = client.create_merge_request(branch=BRANCH, mr_document_id=500000007, expected_milestone="27.2000 x", confirm=True)
        self.assertFalse(result["created"])
        self.assertIn("27.2000 x", result["reason"])


TASK_DOC = 500000003
MILESTONE_NEW = 500000002
MILESTONE_NEW_NAME = "27.1100 online/inside (27.1000 Platforma)"


def milestone_recordset(rows: list[tuple[int, str]], name_column: str = "ДокументРасширение.Название") -> dict[str, Any]:
    return {
        "_type": "recordset",
        "s": [{"n": "@Документ", "t": "Число целое"}, {"n": name_column, "t": "Текст"}],
        "d": [[doc_id, name] for doc_id, name in rows],
    }


OLD_MILESTONES = [(600000001, "27.1000 online/inside (27.1000 Platforma)"), (600000002, "Другая веха")]


class MilestoneWriteTests(unittest.TestCase):
    def methods(self, transport: ScriptedTransport) -> list[str]:
        return [c["body"]["method"] for c in transport.calls]

    def test_read_and_write_methods_are_split(self) -> None:
        self.assertIn(server.MILESTONE_DOC_READ_METHOD, READ_ONLY_METHODS)
        self.assertNotIn(server.MILESTONE_DOC_WRITE_METHOD, READ_ONLY_METHODS)
        self.assertNotIn(server.MILESTONE_DOC_WRITE_METHOD, server.MR_WRITE_METHODS)
        client, transport = client_with([])
        with self.assertRaises(SabyApiError):
            client.call(server.MILESTONE_DOC_WRITE_METHOD, {})
        with self.assertRaises(SabyApiError):  # the merge request tool may not send it
            client.call_write(server.MILESTONE_DOC_WRITE_METHOD, {})
        for method in server.MR_WRITE_METHODS:  # the milestone tool may not send merge request methods
            with self.assertRaises(SabyApiError):
                client.call_write(method, {}, allowed=server.MILESTONE_WRITE_METHODS)
        self.assertEqual(transport.calls, [])

    def test_validates_ids_before_any_call(self) -> None:
        client, transport = client_with([])
        for task, mile in ((0, 1), (-5, 1), (True, 1), ("12", 1), (1, 0), (1, -1), (1, False), (1, 1.5)):
            with self.assertRaises(ValueError):
                client.add_task_to_milestone(task_id=task, milestone_id=mile, confirm=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            client.add_task_to_milestone(task_id=1, milestone_id=2, confirm="yes")  # type: ignore[arg-type]
        self.assertEqual(transport.calls, [])

    def test_without_confirm_reads_and_plans_the_full_list(self) -> None:
        client, transport = client_with([envelope(milestone_recordset(OLD_MILESTONES))])
        result = client.add_task_to_milestone(task_id=TASK_DOC, milestone_id=MILESTONE_NEW, milestone_name=MILESTONE_NEW_NAME)
        self.assertEqual(self.methods(transport), ["Веха.НайтиВехиДокумента"])
        call = transport.calls[0]
        self.assertEqual(call["body"]["params"], {"ДокументСледствие": TASK_DOC})
        self.assertEqual(call["body"]["protocol"], server.INTERNAL_PROTOCOL)
        self.assertEqual(call["url"], "https://online.saby.ru/service/")
        self.assertFalse(result["written"])
        self.assertFalse(result["already_included"])
        self.assertEqual([m["id"] for m in result["current_milestones"]], [600000001, 600000002])
        self.assertEqual(
            result["would_write"],
            {
                "method": "Веха.ЗаписатьВехуДокумента",
                "params": {"ДокументСледствие": str(TASK_DOC), "Вехи": [600000001, 600000002, MILESTONE_NEW], "Добавить": False},
            },
        )
        self.assertFalse(getattr(client, "_write_scope", False))

    def test_already_included_writes_nothing_even_with_confirm(self) -> None:
        rows = OLD_MILESTONES + [(MILESTONE_NEW, MILESTONE_NEW_NAME)]
        client, transport = client_with([envelope(milestone_recordset(rows))])
        result = client.add_task_to_milestone(task_id=TASK_DOC, milestone_id=MILESTONE_NEW, confirm=True)
        self.assertTrue(result["already_included"])
        self.assertFalse(result["written"])
        self.assertEqual(self.methods(transport), ["Веха.НайтиВехиДокумента"])

    def test_same_name_with_another_id_is_refused(self) -> None:
        client, transport = client_with([envelope(milestone_recordset([(1, MILESTONE_NEW_NAME)]))])
        with self.assertRaises(SabyApiError):
            client.add_task_to_milestone(task_id=TASK_DOC, milestone_id=MILESTONE_NEW, milestone_name=MILESTONE_NEW_NAME, confirm=True)
        self.assertEqual(self.methods(transport), ["Веха.НайтиВехиДокумента"])

    def test_confirm_writes_old_plus_new_then_rereads(self) -> None:
        after = OLD_MILESTONES + [(MILESTONE_NEW, MILESTONE_NEW_NAME)]
        client, transport = client_with(
            [
                envelope(milestone_recordset(OLD_MILESTONES)),
                envelope(milestone_recordset(after, name_column="Название")),
                envelope(milestone_recordset(after)),
            ]
        )
        result = client.add_task_to_milestone(task_id=TASK_DOC, milestone_id=MILESTONE_NEW, milestone_name=MILESTONE_NEW_NAME, confirm=True)
        self.assertEqual(self.methods(transport), ["Веха.НайтиВехиДокумента", "Веха.ЗаписатьВехуДокумента", "Веха.НайтиВехиДокумента"])
        self.assertEqual(
            transport.calls[1]["body"]["params"],
            {"ДокументСледствие": str(TASK_DOC), "Вехи": [600000001, 600000002, MILESTONE_NEW], "Добавить": False},
        )
        self.assertEqual(transport.calls[1]["body"]["protocol"], server.INTERNAL_PROTOCOL)
        self.assertTrue(result["written"])
        self.assertTrue(result["milestone_present"])
        self.assertTrue(result["name_matches"])
        self.assertEqual(result["lost_milestone_ids"], [])
        self.assertIsNone(result["note"])
        self.assertEqual(len(result["resulting_milestones"]), 3)
        self.assertEqual(len(result["write_answer_milestones"]), 3)
        self.assertFalse(client._write_scope)
        self.assertIsNone(client._write_method)
        with self.assertRaises(SabyApiError):  # the write scope is closed again
            client.call(server.MILESTONE_DOC_WRITE_METHOD, {})

    def test_confirm_with_empty_current_set_and_missing_result_is_flagged(self) -> None:
        client, _transport = client_with(
            [envelope(milestone_recordset([])), envelope(milestone_recordset([], name_column="Название")), envelope(milestone_recordset([]))]
        )
        result = client.add_task_to_milestone(task_id=TASK_DOC, milestone_id=MILESTONE_NEW, confirm=True)
        self.assertTrue(result["written"])
        self.assertFalse(result["milestone_present"])
        self.assertIn("Check the result", result["note"])

    def test_flags_lost_milestone_and_wrong_name(self) -> None:
        client, _transport = client_with(
            [
                envelope(milestone_recordset(OLD_MILESTONES)),
                envelope(milestone_recordset([], name_column="Название")),
                envelope(milestone_recordset([OLD_MILESTONES[0], (MILESTONE_NEW, "Не та")])),
            ]
        )
        result = client.add_task_to_milestone(task_id=TASK_DOC, milestone_id=MILESTONE_NEW, milestone_name=MILESTONE_NEW_NAME, confirm=True)
        self.assertEqual(result["lost_milestone_ids"], [600000002])
        self.assertFalse(result["name_matches"])
        self.assertIn("Check the result", result["note"])

    def test_write_error_propagates_and_closes_scope(self) -> None:
        client, transport = client_with([envelope(milestone_recordset(OLD_MILESTONES)), rpc_error("Нет прав")])
        with self.assertRaises(SabyApiError):
            client.add_task_to_milestone(task_id=TASK_DOC, milestone_id=MILESTONE_NEW, confirm=True)
        self.assertEqual(len(transport.calls), 2)
        self.assertFalse(client._write_scope)

    def test_tool_wrapper_uses_the_client(self) -> None:
        client, transport = client_with([envelope(milestone_recordset(OLD_MILESTONES))])
        server.set_client(client)
        try:
            result = server.add_task_to_milestone(task_id=TASK_DOC, milestone_id=MILESTONE_NEW)
            self.assertFalse(result["written"])
            self.assertEqual(len(transport.calls), 1)
            with self.assertRaises(ToolError):
                server.add_task_to_milestone(task_id=0, milestone_id=MILESTONE_NEW)
        finally:
            server.set_client(None)


def _meta(extra: list[dict[str, Any]]) -> list[dict[str, Any]]:
    head = ["@Родитель", "@Страницы", "@Статус", "@Спецификация", "@Поиск", "@id"]
    return [{"n": n, "t": "Число целое"} for n in head] + extra


def fed_result(links: list[str] | None = None, *, with_git: bool = True) -> dict[str, Any]:
    """A small ФЭД.Получить answer shaped like the recorded one: Модель -> Доброска -> GIT rows."""

    links = links or []
    rows = [[1, [], 4, 33, -1, "g-0", None]] if not links else [[1, [], 0, 4, -1, f"g-{i}", x] for i, x in enumerate(links)]
    git = {"f": 3, "d": rows, "s": _meta([{"n": "MergeRequest", "t": "Строка"}]), "tp": "GIT", "_type": "recordset"}
    cols = [{"n": "ВыборСервиса", "t": "Строка"}, {"n": "ЧтоПротестировать", "t": "Строка"}]
    data: list[Any] = [1, [1], 0, 0, -1, "d-1", "online", None]
    if with_git:
        cols.append({"n": "GIT", "t": "Выборка"})
        data.append(git)
    dob = {"f": 2, "d": data, "s": _meta(cols), "tp": "Доброска", "_type": "record"}
    model = {"f": 1, "d": [[None, [1], 0, None, -1, "m-1", dob]], "s": _meta([{"n": "Доброска", "t": "Запись"}]), "tp": "Модель", "_type": "recordset"}
    return {"f": 0, "d": [model, ""], "s": [{"n": "Модель", "t": "Выборка"}, {"n": "Настройки", "t": "Строка"}], "_type": "record"}


MR_DOC = 500000006
LINK_OLD = "https://git.sbis.ru/saby/wasaby-controls/-/merge_requests/500001"
NEW_LINKS = [f"https://git.sbis.ru/saby/wasaby-controls/-/merge_requests/50001{i}" for i in range(3)]
RECORDING = Path("/workspace/saby-mrlinks")


def hstore(links: list[str]) -> str:
    return ", ".join(f'"MergeRequest{i}"=>"{x}"' for i, x in enumerate(links))


class MergeRequestLinksTests(unittest.TestCase):
    def methods(self, transport: ScriptedTransport) -> list[str]:
        return [c["body"]["method"] for c in transport.calls]

    def preview_script(self, form: list[str], params: list[str] | None = None) -> list[tuple[int, Any]]:
        return mr_read_script(hstore(params or [])) + [envelope(fed_result(form))]

    def test_write_sets_are_separate(self) -> None:
        self.assertIn("ФЭД.Получить", READ_ONLY_METHODS)
        for name in ("MergeRequest.RefreshMRTemplate", "MergeRequest.CreateRequest"):
            self.assertIn(name, server.WRITE_METHODS)
            self.assertNotIn(name, READ_ONLY_METHODS)
            self.assertNotIn(name, server.MR_WRITE_METHODS)
            self.assertNotIn(name, server.MILESTONE_WRITE_METHODS)
        self.assertFalse(server.MR_LINK_WRITE_METHODS & server.MR_DOC_WRITE_METHODS)
        self.assertNotIn("ФЭД.Обновить", server.WRITE_METHODS | READ_ONLY_METHODS)
        client, transport = client_with([])
        with self.assertRaises(SabyApiError):
            client.call_write(server.MR_LINKS_WRITE_METHOD, {})  # default set is the old MR set
        with self.assertRaises(SabyApiError):
            client.call_write(server.MR_LINKS_WRITE_METHOD, {}, allowed=server.MILESTONE_WRITE_METHODS)
        with self.assertRaises(SabyApiError):
            client.call_write(server.MR_CREATE_DOC_METHOD, {}, allowed=server.MR_LINK_WRITE_METHODS)
        with self.assertRaises(SabyApiError):
            client.call_write(server.MR_CREATE_METHOD, {}, allowed=server.MR_DOC_WRITE_METHODS)
        for name in ("MergeRequest.RefreshMRTemplate", "MergeRequest.CreateRequest"):
            with self.assertRaises(SabyApiError):
                client.call(name, {})
        self.assertEqual(transport.calls, [])

    def test_fed_git_links(self) -> None:
        self.assertEqual(server.fed_git_links(fed_result()), ([], True))
        self.assertEqual(server.fed_git_links(fed_result(NEW_LINKS)), (NEW_LINKS, True))
        self.assertEqual(server.fed_git_links(fed_result(with_git=False)), ([], False))

    @unittest.skipUnless((RECORDING / "resp291.json").exists(), "web UI recording not on this machine")
    def test_fed_git_links_on_the_recording(self) -> None:
        read = json.loads((RECORDING / "resp291.json").read_text(encoding="utf-8"))["result"]
        self.assertEqual(server.fed_git_links(read), ([], True))
        saved = json.loads((RECORDING / "body306.json").read_text(encoding="utf-8"))["params"]["Данные"]
        wrapped = {"d": [saved], "s": [{"n": "Модель", "t": "Выборка"}], "_type": "record"}
        links, found = server.fed_git_links(wrapped)
        self.assertTrue(found)
        self.assertEqual([x.rsplit("/", 1)[1] for x in links], ["522249", "522250", "522251", "522252", "522253"])

    def test_preview_plans_without_writing_and_keeps_stored_links(self) -> None:
        client, transport = client_with(self.preview_script([LINK_OLD], [LINK_OLD]))
        result = client.save_merge_request_links(mr_document_id=MR_DOC, links=NEW_LINKS + [LINK_OLD])
        self.assertEqual(
            self.methods(transport),
            ["СлужЗап.AttachList", "MergeRequest.ReadByExternalDocVersion", "MergeRequest.GetDescriptionByVersion", "MergeRequest.ChangeMileNameByVerId", "ФЭД.Получить"],
        )
        fed = transport.calls[4]
        self.assertEqual(fed["url"], "https://online.saby.ru/service/")
        self.assertEqual(fed["body"]["protocol"], server.INTERNAL_PROTOCOL)
        self.assertEqual(fed["body"]["params"]["ИдО"], MR_VERSION)
        self.assertEqual(fed["body"]["params"]["ИмяОбъекта"], "Документ")
        self.assertFalse(result["written"])
        self.assertEqual(result["already_stored"], [LINK_OLD])
        self.assertEqual(result["to_add"], NEW_LINKS)
        self.assertEqual(
            result["would_write"],
            {
                "method": "MergeRequest.RefreshMRTemplate",
                "params": {"Документ": MR_DOC, "Ссылки": [LINK_OLD] + NEW_LINKS, "ЧтоОбновлять": [], "ЧтоТестировать": None},
            },
        )
        self.assertIn("none is dropped", result["note"])

    def test_links_only_in_parameters_are_kept_too(self) -> None:
        client, _transport = client_with(self.preview_script([], [LINK_OLD]))
        result = client.save_merge_request_links(mr_document_id=MR_DOC, links=NEW_LINKS[:1])
        self.assertEqual(result["would_write"]["params"]["Ссылки"], [LINK_OLD, NEW_LINKS[0]])

    def test_nothing_missing_writes_nothing_even_with_confirm(self) -> None:
        client, transport = client_with(self.preview_script(NEW_LINKS))
        result = client.save_merge_request_links(mr_document_id=MR_DOC, links=NEW_LINKS, confirm=True)
        self.assertFalse(result["written"])
        self.assertTrue(result["links_saved"])
        self.assertNotIn("MergeRequest.RefreshMRTemplate", self.methods(transport))

    def test_confirm_writes_then_rereads(self) -> None:
        final = [LINK_OLD] + NEW_LINKS
        check = [envelope(attach_result()), envelope(fed_result(final))] + mr_read_script(hstore(final))[1:]
        client, transport = client_with(self.preview_script([LINK_OLD], [LINK_OLD]) + [envelope(final)] + check)
        result = client.save_merge_request_links(mr_document_id=MR_DOC, links=NEW_LINKS, confirm=True, what_to_update=["online"])
        write = transport.calls[5]
        self.assertEqual(write["body"]["method"], "MergeRequest.RefreshMRTemplate")
        self.assertEqual(write["url"], "https://online.saby.ru/service/")
        self.assertEqual(write["body"]["protocol"], server.INTERNAL_PROTOCOL)
        self.assertEqual(write["body"]["params"], {"Документ": MR_DOC, "Ссылки": final, "ЧтоОбновлять": ["online"], "ЧтоТестировать": None})
        self.assertTrue(result["written"])
        self.assertTrue(result["links_saved"])
        self.assertEqual(result["lost_links"], [])
        self.assertIsNone(result["note"])
        self.assertEqual(len(transport.script), 0)
        self.assertFalse(client._write_scope)

    def test_confirm_flags_lost_links(self) -> None:
        final = [LINK_OLD] + NEW_LINKS[:1]
        after = [envelope(attach_result()), envelope(fed_result(NEW_LINKS[:1]))] + mr_read_script(hstore(NEW_LINKS[:1]))[1:]
        client, _transport = client_with(self.preview_script([LINK_OLD]) + [envelope(final)] + after + after)
        with patch.object(server.time, "sleep"):
            result = client.save_merge_request_links(mr_document_id=MR_DOC, links=NEW_LINKS[:1], confirm=True)
        self.assertFalse(result["links_saved"])
        self.assertEqual(result["lost_links"], [LINK_OLD])
        self.assertIn("Check the document", result["note"])

    def test_refuses_form_without_git(self) -> None:
        client, transport = client_with(mr_read_script() + [envelope(fed_result(with_git=False))])
        with self.assertRaises(SabyApiError):
            client.save_merge_request_links(mr_document_id=MR_DOC, links=NEW_LINKS, confirm=True)
        self.assertNotIn("MergeRequest.RefreshMRTemplate", self.methods(transport))

    def test_validates_before_any_call(self) -> None:
        client, transport = client_with([])
        for links in ([], "https://git.sbis.ru/a/b/-/merge_requests/1", ["https://example.com/x"], [1], ["https://git.sbis.ru/a/b/-/merge_requests/1 x"]):
            with self.assertRaises(ValueError):
                client.save_merge_request_links(mr_document_id=MR_DOC, links=links)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            client.save_merge_request_links(mr_document_id=0, links=NEW_LINKS)
        with self.assertRaises(ValueError):
            client.save_merge_request_links(mr_document_id=MR_DOC, links=NEW_LINKS, confirm="yes")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            client.save_merge_request_links(mr_document_id=MR_DOC, links=NEW_LINKS, what_to_update="online")  # type: ignore[arg-type]
        self.assertEqual(transport.calls, [])

    def test_create_links_failure_does_not_hide_the_created_requests(self) -> None:
        urls = NEW_LINKS[:2]
        client, _transport = client_with(mr_read_script() + [envelope(3663), envelope(urls), rpc_error("Нет прав")])
        result = client.create_merge_request(branch=BRANCH, mr_document_id=500000007, confirm=True)
        self.assertTrue(result["created"])
        self.assertEqual(result["merge_requests"], urls)
        self.assertFalse(result["links_saved"])
        self.assertIn("Нет прав", result["links_error"])
        self.assertIn("save_merge_request_links", result["note"])
        self.assertFalse(client._write_scope)


TASK_URL = "https://online.saby.ru/opendoc.html?guid=01a1e822-0000-7000-8000-000000000001&client=3"
TASK_GUID = "01a1e822-0000-7000-8000-000000000001"


class MergeRequestDocumentTests(unittest.TestCase):
    def methods(self, transport: ScriptedTransport) -> list[str]:
        return [c["body"]["method"] for c in transport.calls]

    def test_preview_reads_milestones_and_checks_branch(self) -> None:
        client, transport = client_with([envelope(milestone_recordset(OLD_MILESTONES)), envelope(3663)])
        result = client.create_merge_request_document(task_url=TASK_URL, task_id=TASK_DOC, branch=BRANCH, milestone=OLD_MILESTONES[0][1])
        self.assertEqual(self.methods(transport), ["Веха.НайтиВехиДокумента", "MergeRequest.CheckBranches"])
        self.assertFalse(result["created"])
        self.assertTrue(result["will_start_document"])
        call = result["would_call"]
        self.assertEqual(call["method"], "MergeRequest.CreateRequest")
        self.assertEqual(call["url"], "https://online.saby.ru/automerge-facade/service/")
        record = call["params"]["Фильтр"]
        self.assertEqual([c["n"] for c in record["s"]], ["СсылкаНаЗадачу", "ВеткаGit", "Репозиторий", "ИмяВехи", "ЧтоОбновлять", "ЧтоТестировать", "СоздатьЧерновик"])
        self.assertEqual(record["s"][4]["t"], {"n": "Массив", "t": "Строка"})
        self.assertEqual(record["d"], [f"https://online.saby.ru/doc/{TASK_GUID}", BRANCH, "saby/wasaby-controls", OLD_MILESTONES[0][1], ["online"], None, False])

    def test_refuses_milestone_the_task_is_not_in(self) -> None:
        client, transport = client_with([envelope(milestone_recordset(OLD_MILESTONES))])
        result = client.create_merge_request_document(task_url=TASK_URL, task_id=TASK_DOC, branch=BRANCH, milestone="27.9999 x", confirm=True)
        self.assertFalse(result["created"])
        self.assertIn("not in the milestone", result["reason"])
        self.assertEqual(self.methods(transport), ["Веха.НайтиВехиДокумента"])
        client, transport = client_with([envelope(milestone_recordset([]))])
        result = client.create_merge_request_document(task_url=TASK_URL, task_id=TASK_DOC, branch=BRANCH, confirm=True)
        self.assertIn("no milestone", result["reason"])

    def test_confirm_sends_one_create_request(self) -> None:
        doc = "https://online.saby.ru/opendoc.html?guid=01a25700-0000-7000-8000-000000000002&client=3"
        client, transport = client_with([envelope(milestone_recordset(OLD_MILESTONES)), envelope(3663), envelope(doc)])
        result = client.create_merge_request_document(
            task_url=f"https://online.saby.ru/doc/{TASK_GUID}?client=3", task_id=TASK_DOC, branch=BRANCH, what_to_test="Демо", draft=True, confirm=True
        )
        write = transport.calls[2]
        self.assertEqual(write["body"]["method"], "MergeRequest.CreateRequest")
        self.assertEqual(write["url"], "https://online.saby.ru/automerge-facade/service/")
        self.assertEqual(write["body"]["params"]["Фильтр"]["d"], [f"https://online.saby.ru/doc/{TASK_GUID}", BRANCH, "saby/wasaby-controls", None, ["online"], "Демо", True])
        self.assertEqual(transport.calls[1]["body"]["params"]["ИмяВехи"], OLD_MILESTONES[0][1])
        self.assertTrue(result["created"])
        self.assertEqual(result["document_url"], doc)
        self.assertFalse(result["will_start_document"])
        self.assertFalse(client._write_scope)

    def test_validates_before_any_call(self) -> None:
        client, transport = client_with([])
        bad = [
            dict(task_url="https://online.saby.ru/page/tasks", task_id=TASK_DOC, branch=BRANCH),
            dict(task_url=TASK_URL, task_id=0, branch=BRANCH),
            dict(task_url=TASK_URL, task_id=TASK_DOC, branch="bad branch"),
            dict(task_url=TASK_URL, task_id=TASK_DOC, branch=BRANCH, draft="no"),
            dict(task_url=TASK_URL, task_id=TASK_DOC, branch=BRANCH, confirm=1),
            dict(task_url=TASK_URL, task_id=TASK_DOC, branch=BRANCH, what_to_update=["a", "b", "c", "d", "e", "f"]),
        ]
        for kwargs in bad:
            with self.assertRaises(ValueError):
                client.create_merge_request_document(**kwargs)  # type: ignore[arg-type]
        self.assertEqual(transport.calls, [])

    def test_tool_wrappers_use_the_client(self) -> None:
        client, transport = client_with(mr_read_script() + [envelope(fed_result())])
        server.set_client(client)
        try:
            result = server.save_merge_request_links(mr_document_id=MR_DOC, links=NEW_LINKS)
            self.assertFalse(result["written"])
            with self.assertRaises(ToolError):
                server.create_merge_request_document(task_url="x", task_id=TASK_DOC, branch=BRANCH)
        finally:
            server.set_client(None)
        tools = {tool.name: tool for tool in server.mcp._tool_manager.list_tools()}
        for name in ("save_merge_request_links", "create_merge_request_document"):
            self.assertFalse(tools[name].annotations.read_only_hint)
            self.assertIn("confirm", tools[name].parameters["properties"])

ERR_ID = "11111111-0000-0000-0000-000000000001"
STAND_ID = "11111111-0000-0000-0000-000000000002"


def done_counters(rows: list[list[Any]]) -> dict[str, Any]:
    names = ["name", "counter", "regulation", "date", "Название", "Идентификатор"]
    return {"f": 0, "d": [[r[0], r[1], r[2], "2026-12-01 00:00:00+03", r[0], r[2]] for r in rows], "s": [{"n": c, "t": "Строка"} for c in names], "_type": "recordset", "n": False}


def done_rows(rows: list[list[Any]], more: Any = False) -> dict[str, Any]:
    names = ["Событие", "@Документ", "Номер", "Конец", "Событие.Срок", "Событие.Конец_pos_nav", "Событие.Срок_pos_nav", "Лицо.Название", "ИдентификаторДокумента", "РП.ПоляДляРендера"]
    return {"f": 0, "d": rows, "s": [{"n": c, "t": "Строка"} for c in names], "_type": "recordset", "n": more}


def done_row(event: int, doc: int, end: str, title: str = "Падает список") -> list[Any]:
    return [event, doc, f"N{doc}", end + "+03", None, end + ".5+03", None, "Иванов Иван", f"guid-{doc}", {"Description": title, "НазваниеРегламента": "Ошибка"}]


def inner_rows(docs: list[int], more: bool) -> dict[str, Any]:
    names = ["@Документ", "Номер", "Дата", "ЛицоСоздал.Название", "Сотрудник.Название", "Удален", "РП.ПоляДляРендера"]
    data = [[d, f"N{d}", "2026-03-01 10:00:00+03", "Иванов Иван", "Петров Пётр", None, {"Description": f"Ошибка {d}\nдалее", "НазваниеРегламента": "Ошибка"}] for d in docs]
    return {"f": 0, "d": data, "s": [{"n": c, "t": "Строка"} for c in names], "_type": "recordset", "n": more}


def nav_values(params: dict[str, Any]) -> dict[str, Any]:
    nav = params["Навигация"]
    return dict(zip([c["n"] for c in nav["s"]], nav["d"]))


class FakeReportSaby:
    """Answers the three methods of the report; the task list holds `tasks` rows per regulation id."""

    def __init__(
        self,
        tasks: dict[str, int],
        counters: list[list[Any]],
        person: Any = 12345,
        deleted: dict[str, int] | None = None,
        deleted_events: int = 0,
    ) -> None:
        self.tasks = tasks
        self.counters = counters
        self.person = person
        self.deleted = deleted or {}
        self.deleted_events = deleted_events
        self.calls: list[dict[str, Any]] = []

    def post(self, url: str, body: dict[str, Any], headers: dict[str, str]) -> tuple[int, Any]:
        self.calls.append({"url": url, "body": body})
        method, params = body["method"], body["params"]
        if method == "СтатистикаЭДО.КоличествоЗавершенныхСобытийПоРегламентам":
            return envelope(done_counters(self.counters))
        if method == "Задача.Список":
            flt = dict(zip([c["n"] for c in params["Фильтр"]["s"]], params["Фильтр"]["d"]))
            if "СписокИдО" in flt:
                rows = [done_row(900 + i, int(flt["СписокИдО"][0]), "2026-03-01 10:00:00") for i in range(self.deleted_events)]
                return envelope(done_rows(rows))
            result = done_rows([[1, 10, "N10", "2026-03-01 10:00:00+03", None, None, None, "Иванов", "g10", None]])
            result["s"].append({"n": "Исполнитель", "t": "Число целое"})
            result["d"][0].append(self.person)
            return envelope(result)
        if method == "СлужЗап.СписокВнутренних":
            flt = dict(zip([c["n"] for c in params["Фильтр"]["s"]], params["Фильтр"]["d"]))
            deleted = flt.get("ФильтрУдаленные") is True
            total = (self.deleted if deleted else self.tasks).get(flt["ИдРегламента"][0], 0)
            nav = nav_values(params)
            size, page = nav["РазмерСтраницы"], nav["Страница"]
            first = page * size
            docs = list(range(5000 if deleted else 1000, (5000 if deleted else 1000) + total))[first : first + size]
            return envelope(inner_rows(docs, first + size < total))
        raise AssertionError(f"unexpected call to {method}")


def report_client(
    tasks: dict[str, int],
    counters: list[list[Any]] | None = None,
    person: Any = 12345,
    deleted: dict[str, int] | None = None,
    deleted_events: int = 0,
) -> tuple[SabyClient, FakeReportSaby]:
    fake = FakeReportSaby(
        tasks, counters if counters is not None else TaskReportTests.COUNTERS, person, deleted, deleted_events
    )
    client = SabyClient(config(), fake)
    client.session_id = "sid-existing"
    return client, fake


class TaskReportTests(unittest.TestCase):
    COUNTERS = [["Все", 500, "overall"], ["Merge request", 300, "mr-id"], ["Ошибка на стенде", 150, STAND_ID], ["Ошибка", 90, ERR_ID], ["Отпуск", 0, "vac-id"]]

    def inner_calls(self, fake: FakeReportSaby) -> list[dict[str, Any]]:
        return [c for c in fake.calls if c["body"]["method"] == "СлужЗап.СписокВнутренних"]

    def test_tasks_are_counted_not_events(self) -> None:
        client, fake = report_client({ERR_ID: 50, STAND_ID: 7})
        result = client.task_report(year=2026, regulations=["Ошибка", "ошибка на стенде"])
        by_name = {r["name"]: r for r in result["regulations"]}
        self.assertEqual((by_name["Ошибка"]["tasks"], by_name["Ошибка"]["events"]), (50, 90))
        self.assertEqual((by_name["Ошибка на стенде"]["tasks"], by_name["Ошибка на стенде"]["events"]), (7, 150))
        self.assertEqual(result["total_tasks"], 57)
        self.assertEqual(result["total_events"], 240)
        self.assertEqual(result["all_regulations_events"], 500)
        self.assertEqual(result["unit"], "tasks (unique documents)")
        self.assertNotIn("items", result)

    def test_count_does_not_read_the_list(self) -> None:
        client, fake = report_client({ERR_ID: 1175})
        result = client.task_report(year=2026, regulations=["Ошибка"])
        self.assertEqual(result["total_tasks"], 1175)
        inner = self.inner_calls(fake)
        self.assertLessEqual(len(inner), 25)
        self.assertTrue(all(nav_values(c["body"]["params"])["РазмерСтраницы"] == 1 for c in inner))

    def test_probe_counts_for_small_and_boundary_sizes(self) -> None:
        for total in (0, 1, 2, 3, 4, 5, 8, 9, 64, 65, 1000):
            counters = [["Все", 500, "overall"], ["Ошибка", 90, ERR_ID]]
            client, _ = report_client({ERR_ID: total}, counters)
            self.assertEqual(client.task_report(year=2026, regulations=["Ошибка"])["total_tasks"], total, total)

    def test_zero_events_skip_the_list(self) -> None:
        counters = [["Все", 5, "overall"], ["Ошибка", 0, ERR_ID]]
        client, fake = report_client({ERR_ID: 0}, counters)
        result = client.task_report(year=2026, regulations=["Ошибка"])
        self.assertEqual(result["total_tasks"], 0)
        self.assertEqual([c["body"]["method"] for c in fake.calls], ["СтатистикаЭДО.КоличествоЗавершенныхСобытийПоРегламентам"])

    def test_filter_structure(self) -> None:
        client, fake = report_client({ERR_ID: 3})
        client.task_report(date_from="2026-01-01", date_to="2026-12-31", regulations=[ERR_ID])
        call = self.inner_calls(fake)[0]
        self.assertTrue(call["url"].endswith("/service/"))
        self.assertEqual(call["body"]["protocol"], 7)
        flt = call["body"]["params"]["Фильтр"]
        values = dict(zip([c["n"] for c in flt["s"]], flt["d"]))
        types = {c["n"]: c["t"] for c in flt["s"]}
        self.assertEqual(values["ИдРегламента"], [ERR_ID])
        self.assertEqual(values["ФильтрИсполнительСобытия"], ["12345"])
        self.assertEqual(types["ИдРегламента"], {"n": "Массив", "t": "Строка"})
        self.assertEqual(types["ФильтрИсполнительСобытия"], {"n": "Массив", "t": "Строка"})
        self.assertIs(values["ФильтрСтатистика"], True)
        self.assertEqual((values["ФильтрДатаС"], values["ФильтрДатаП"]), ("2026-01-01", "2026-12-31"))
        self.assertNotIn("ФильтрПоКраткомуСостоянию", values)
        self.assertNotIn("iterative_list", values)
        self.assertIs(values["ФильтрУдаленные"], False)

    def test_deleted_tasks_are_left_out_of_tasks_and_events(self) -> None:
        client, fake = report_client({ERR_ID: 50}, deleted={ERR_ID: 3}, deleted_events=2)
        result = client.task_report(year=2026, regulations=["Ошибка"])
        row = result["regulations"][0]
        self.assertEqual((row["tasks"], row["deleted_tasks"]), (50, 3))
        self.assertEqual((row["events"], row["deleted_events"]), (90 - 2, 2))
        self.assertEqual((result["total_tasks"], result["total_deleted_tasks"], result["total_events"]), (50, 3, 88))
        flags = [
            dict(zip([c["n"] for c in c_["body"]["params"]["Фильтр"]["s"]], c_["body"]["params"]["Фильтр"]["d"]))["ФильтрУдаленные"]
            for c_ in self.inner_calls(fake)
        ]
        self.assertIn(True, flags)
        live = [f for f in flags if f is False]
        self.assertGreaterEqual(len(live), 1)
        events_call = [c_ for c_ in fake.calls if c_["body"]["method"] == "Задача.Список" and "СписокИдО" in c_["body"]["params"]["Фильтр"]["s"][-1]["n"]]
        self.assertEqual(len(events_call), 1)
        ids = events_call[0]["body"]["params"]["Фильтр"]["d"][-1]
        self.assertEqual(ids, ["5000", "5001", "5002"])

    def test_no_deleted_tasks_means_no_events_lookup(self) -> None:
        client, fake = report_client({ERR_ID: 5})
        result = client.task_report(year=2026, regulations=["Ошибка"])
        self.assertEqual((result["total_deleted_tasks"], result["regulations"][0]["deleted_events"]), (0, 0))
        self.assertEqual(result["total_events"], 90)
        lists = [c_ for c_ in fake.calls if c_["body"]["method"] == "Задача.Список"]
        self.assertEqual(len(lists), 1)

    def test_employee_report_counts_tasks_only(self) -> None:
        client, fake = report_client({ERR_ID: 7, STAND_ID: 2}, deleted={ERR_ID: 1})
        result = client.task_report(year=2026, regulations=["Ошибка", "Ошибка на стенде"], employee_id=555)
        self.assertEqual(result["scope"], "employee")
        self.assertEqual((result["total_tasks"], result["total_deleted_tasks"]), (9, 1))
        self.assertIsNone(result["total_events"])
        self.assertTrue(all(r["events"] is None and r["deleted_events"] is None for r in result["regulations"]))
        self.assertEqual([c_ for c_ in fake.calls if c_["body"]["method"] == "Задача.Список"], [])
        for call in self.inner_calls(fake):
            self.assertIn(["555"], call["body"]["params"]["Фильтр"]["d"])

    def test_bad_employee_id_makes_no_call(self) -> None:
        client, fake = report_client({ERR_ID: 5})
        for bad in (0, -1, True):
            with self.assertRaises(ValueError):
                client.task_report(year=2026, regulations=["Ошибка"], employee_id=bad)
        self.assertEqual(fake.calls, [])

    def test_person_id_comes_from_the_done_list(self) -> None:
        client, fake = report_client({ERR_ID: 2, STAND_ID: 2}, person=777)
        client.task_report(year=2026, regulations=["Ошибка", "Ошибка на стенде"])
        lookups = [c for c in fake.calls if c["body"]["method"] == "Задача.Список"]
        self.assertEqual(len(lookups), 1)
        flt = self.inner_calls(fake)[0]["body"]["params"]["Фильтр"]
        self.assertIn(["777"], flt["d"])

    def test_missing_person_is_an_error(self) -> None:
        client, _ = report_client({ERR_ID: 2}, person=None)
        with self.assertRaises(SabyApiError):
            client.task_report(year=2026, regulations=["Ошибка"])

    def test_unknown_regulation_is_reported(self) -> None:
        client, _ = report_client({ERR_ID: 2})
        result = client.task_report(year=2026, regulations=[ERR_ID, "Нет такого"])
        self.assertEqual(result["not_found"], ["Нет такого"])
        self.assertEqual(result["total_tasks"], 2)

    def test_items_match_the_count(self) -> None:
        client, fake = report_client({ERR_ID: 5})
        result = client.task_report(year=2026, regulations=["Ошибка"], include_items=True)
        self.assertEqual(result["items_count"], 5)
        self.assertFalse(result["items_truncated"])
        self.assertTrue(result["regulations"][0]["items_match_count"])
        self.assertEqual(result["items"][0]["document_id"], 1000)
        self.assertEqual(result["items"][0]["title"], "Ошибка 1000")
        self.assertEqual(result["items"][0]["author"], "Иванов Иван")

    def test_items_are_capped(self) -> None:
        client, _ = report_client({ERR_ID: 5})
        result = client.task_report(year=2026, regulations=["Ошибка"], include_items=True, max_items=2)
        self.assertEqual(len(result["items"]), 2)
        self.assertTrue(result["items_truncated"])
        self.assertIsNone(result["regulations"][0]["items_match_count"])
        self.assertEqual(result["total_tasks"], 5)

    def test_bad_arguments_make_no_call(self) -> None:
        client, fake = report_client({ERR_ID: 5})
        for call in (
            lambda: client.task_report(report="nope", year=2026, regulations=["Ошибка"]),
            lambda: client.task_report(regulations=["Ошибка"]),
            lambda: client.task_report(year=2026),
            lambda: client.task_report(year=2026, date_from="2026-01-01", regulations=["Ошибка"]),
            lambda: client.task_report(date_from="2026-12-31", date_to="2026-01-01", regulations=["Ошибка"]),
            lambda: client.task_report(year=2026, regulations=[]),
            lambda: client.task_report(year=2026, regulations=["Ошибка"], include_items=True, max_items=0),
        ):
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(fake.calls, [])


class TimeoutRetryTest(unittest.TestCase):
    """A read gets one retry after a timeout; a write is sent only once."""

    def scripted(self, script: list[Any]) -> tuple[SabyClient, ScriptedTransport]:
        client, transport = client_with([])
        transport.script = list(script)
        original = transport.post

        def post(url: str, body: dict[str, Any], headers: dict[str, str]) -> tuple[int, Any]:
            if transport.script and isinstance(transport.script[0], Exception):
                transport.calls.append({"url": url, "body": body, "headers": dict(headers)})
                raise transport.script.pop(0)
            return original(url, body, headers)

        transport.post = post  # type: ignore[method-assign]
        return client, transport

    def test_read_is_retried_once(self) -> None:
        client, transport = self.scripted([server.SabyTimeoutError("slow"), envelope({"ok": 1})])
        self.assertEqual(client.call("СБИС.ПрочитатьДокумент", {"Документ": {"Идентификатор": "x"}}), {"ok": 1})
        self.assertEqual(len(transport.calls), 2)

    def test_second_timeout_is_raised(self) -> None:
        client, transport = self.scripted([server.SabyTimeoutError("slow"), server.SabyTimeoutError("slow")])
        with self.assertRaises(SabyApiError):
            client.call("СБИС.ПрочитатьДокумент", {"Документ": {"Идентификатор": "x"}})
        self.assertEqual(len(transport.calls), 2)

    def test_write_is_not_retried(self) -> None:
        client, transport = self.scripted([server.SabyTimeoutError("slow")])
        client._write_scope = True
        client._write_method = server.MR_CREATE_DOC_METHOD
        with self.assertRaises(SabyApiError):
            client._post(server.MR_CREATE_DOC_METHOD, {}, session_id="sid")
        self.assertEqual(len(transport.calls), 1)

    def test_default_timeout_is_20_seconds(self) -> None:
        self.assertEqual(server.UrllibTransport().timeout, 20.0)


if __name__ == "__main__":
    unittest.main()
