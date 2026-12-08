#!/usr/bin/env python3
"""Ожидание сборки Jenkins через Jenkins MCP без участия агента.

Скрипт сам опрашивает сборку раз в --interval секунд и ЗАВЕРШАЕТСЯ, когда она закончилась.
Агент запускает его фоновой командой и смотрит результат только после выхода процесса:
пока скрипт спит, токены не тратятся.

  jenkins-wait wait   JOB [BUILD|last]          ждать конкретную/последнюю сборку
  jenkins-wait wait   JOB --after N             ждать первую сборку с номером > N и её окончания
  jenkins-wait wait   JOB --after N --started   выйти, как только сборка > N стартовала
  jenkins-wait status JOB [BUILD|last]          один опрос, одна строка, без ожидания

JOB — jobFullName (folder/job, слэши в имени ветки как %2F) или URL джоба/сборки из браузера.
BUILD по умолчанию — last.

Коды выхода wait:   0 SUCCESS · 1 сборка завершилась не SUCCESS (FAILURE/UNSTABLE/ABORTED/...)
                    2 таймаут ожидания · 3 подряд --max-errors ошибок опроса · 64 ошибка аргументов
                    (с --started: 0 — сборка стартовала)
Коды выхода status: 0 сборка завершена · 1 ещё идёт (или ещё не стартовала для --after) · 3 ошибка
Последняя строка всегда машиночитаемая:
  finished=true result=SUCCESS build=12 url=...      (status)
  RESULT=SUCCESS build=12 url=...                    (wait)
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime

EXIT_SUCCESS, EXIT_NOT_SUCCESS, EXIT_TIMEOUT, EXIT_ERRORS, EXIT_USAGE = 0, 1, 2, 3, 64
STATUS_FINISHED, STATUS_RUNNING = 0, 1


def parse_duration(text: str) -> float:
    text = str(text).strip().lower()
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    if text and text[-1] in mult:
        return float(text[:-1]) * mult[text[-1]]
    return float(text)


def now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def resolve(job_ref: str, build: str | None):
    from jenkins_mcp import parse_job_ref
    job, from_url = parse_job_ref(job_ref)
    if build is None or build == "":
        number = from_url
    elif str(build).lower() in ("last", "lastbuild"):
        number = None
    else:
        number = int(build)
    return job, number


def fmt(b: dict) -> str:
    return f"build={b.get('number')} url={b.get('url') or ''}".rstrip()


def cmd_status(client, job: str, number: int | None, after: int | None, out=print) -> int:
    try:
        b = client.get_build(job, None if after is not None else number)
    except Exception as e:  # noqa: BLE001
        out(f"finished=unknown error={str(e)[:200]!r}")
        return EXIT_ERRORS
    if after is not None and int(b.get("number") or 0) <= after:
        out(f"finished=false started=false last_build={b.get('number')} waiting_for=>{after}")
        return STATUS_RUNNING
    if b.get("building"):
        out(f"finished=false result=null {fmt(b)}")
        return STATUS_RUNNING
    out(f"finished=true result={b.get('result')} {fmt(b)}")
    return STATUS_FINISHED


def cmd_wait(client, job: str, number: int | None, *, after: int | None = None, started_only: bool = False,
             interval: float = 300, timeout: float = 4 * 3600, max_errors: int = 6, quiet: bool = False,
             out=print, sleep=time.sleep, clock=time.monotonic) -> int:
    deadline = clock() + timeout
    errors = 0
    target = number
    # для "last" номер фиксируется при первом успешном опросе, чтобы не перескочить на следующую сборку
    def log(msg):
        if not quiet:
            out(f"{now()} {msg}")

    while True:
        try:
            if after is not None and target is None:
                b = client.get_build(job, None)
                n = int(b.get("number") or 0)
                if n > after:
                    target = n
                    log(f"build #{n} started")
                    if started_only:
                        out(f"RESULT=STARTED {fmt(b)}")
                        return EXIT_SUCCESS
                else:
                    log(f"waiting for a build > #{after} (last #{n})")
                    b = None
            else:
                b = client.get_build(job, target)
                if target is None:
                    target = int(b["number"])
            errors = 0
            if b is not None:
                if b.get("building"):
                    log(f"build #{b.get('number')} still running")
                else:
                    res = b.get("result") or "UNKNOWN"
                    out(f"RESULT={res} {fmt(b)}")
                    return EXIT_SUCCESS if res == "SUCCESS" else EXIT_NOT_SUCCESS
        except Exception as e:  # noqa: BLE001
            errors += 1
            log(f"check failed ({errors}/{max_errors}): {str(e)[:200]}")
            if errors >= max_errors:
                out(f"RESULT=CHECK_FAILED build={target}")
                return EXIT_ERRORS
        if clock() + interval > deadline:
            out(f"RESULT=TIMEOUT build={target}")
            return EXIT_TIMEOUT
        sleep(interval)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="jenkins-wait", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("wait", "status"):
        sp = sub.add_parser(name)
        sp.add_argument("job", help="jobFullName или URL джоба/сборки")
        sp.add_argument("build", nargs="?", help="номер сборки или last (по умолчанию last)")
        sp.add_argument("--after", type=int, help="ждать сборку с номером больше N")
        if name == "wait":
            sp.add_argument("--started", action="store_true", help="с --after: выйти, когда сборка стартовала")
            sp.add_argument("--interval", default="300", help="пауза между опросами (сек или 30s/5m), по умолчанию 300")
            sp.add_argument("--timeout", default="4h", help="максимум ожидания (4h по умолчанию)")
            sp.add_argument("--max-errors", type=int, default=6, help="выход после N ошибок подряд")
            sp.add_argument("-q", "--quiet", action="store_true", help="печатать только итоговую строку")
    return p


def main(argv: list[str]) -> int:
    try:
        a = build_parser().parse_args(argv)
        job, number = resolve(a.job, a.build)
        if a.after is not None and a.build not in (None, "last"):
            raise ValueError("--after нельзя совмещать с номером сборки")
        if getattr(a, "started", False) and a.after is None:
            raise ValueError("--started работает только с --after")
    except SystemExit as e:
        return EXIT_USAGE if e.code else 0
    except ValueError as e:
        print(f"usage error: {e}", file=sys.stderr)
        return EXIT_USAGE
    import jenkins_mcp
    try:
        client = jenkins_mcp.from_settings()
    except jenkins_mcp.McpError as e:
        print(f"config error: {e}", file=sys.stderr)
        return EXIT_USAGE
    if a.cmd == "status":
        return cmd_status(client, job, number, a.after)
    return cmd_wait(client, job, number, after=a.after, started_only=a.started,
                    interval=parse_duration(a.interval), timeout=parse_duration(a.timeout),
                    max_errors=a.max_errors, quiet=a.quiet,
                    out=lambda s: print(s, flush=True))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
