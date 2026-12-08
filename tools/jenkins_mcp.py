#!/usr/bin/env python3
"""Мини-клиент Jenkins MCP (streamable HTTP, Basic auth), без зависимостей.

    python jenkins_mcp.py TOOL ['{"json": "args"}']
    python jenkins_mcp.py getBuild '{"jobFullName": "folder/job", "buildNumber": 12}'

Учётные данные: JENKINS_USER и JENKINS_API_TOKEN из окружения или из
каталога настроек saby-tools (см. sabycfg.py). Токен никогда не печатается.
"""
from __future__ import annotations

import base64
import json
import re
import sys
import urllib.parse
import urllib.request

import sabycfg


class McpError(RuntimeError):
    pass


def _parse_body(text: str) -> dict:
    """Ответ бывает JSON или SSE (строки `data: {...}`)."""
    text = text.strip()
    if not text:
        return {}
    if text.startswith("{"):
        return json.loads(text)
    datas = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
    for d in reversed(datas):
        if d.startswith("{"):
            return json.loads(d)
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        return json.loads(m.group(0))
    raise McpError("непонятный ответ MCP: " + text[:200])


def parse_job_ref(ref: str) -> tuple[str, int | None]:
    """Принимает jobFullName или URL сборки/джоба Jenkins. Возвращает (jobFullName, номер или None).

    URL вида .../job/a/job/b%252Fc/12/ -> ("a/b%2Fc", 12): Jenkins в URL экранирует `%` ещё раз.
    """
    ref = ref.strip()
    if "://" not in ref:
        return ref.strip("/"), None
    path = urllib.parse.urlparse(ref).path
    parts = [p for p in path.split("/") if p]
    names: list[str] = []
    number: int | None = None
    i = 0
    while i < len(parts):
        if parts[i] == "job" and i + 1 < len(parts):
            names.append(urllib.parse.unquote(parts[i + 1]))
            i += 2
            continue
        if parts[i].isdigit() and names:
            number = int(parts[i])
        i += 1
    if not names:
        raise ValueError(f"в URL нет /job/...: {ref}")
    return "/".join(names), number


class JenkinsMcp:
    def __init__(self, url: str, user: str, token: str, ctx=None, timeout: float = 60):
        self.url, self.ctx, self.timeout = url, ctx, timeout
        self._auth = "Basic " + base64.b64encode(f"{user}:{token}".encode()).decode()
        self.sid: str | None = None
        self._ids = 0

    def _post(self, body: dict, timeout: float | None = None) -> dict:
        h = {"Authorization": self._auth, "Content-Type": "application/json",
             "Accept": "application/json, text/event-stream"}
        if self.sid:
            h["Mcp-Session-Id"] = self.sid
        req = urllib.request.Request(self.url, json.dumps(body).encode(), h)
        with urllib.request.urlopen(req, timeout=timeout or self.timeout, context=self.ctx) as r:
            sid = r.headers.get("Mcp-Session-Id")
            if sid:
                self.sid = sid
            return _parse_body(r.read().decode("utf-8", "replace"))

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        self._ids += 1
        resp = self._post({"jsonrpc": "2.0", "id": self._ids, "method": method, "params": params or {}})
        if "error" in resp:
            raise McpError(json.dumps(resp["error"], ensure_ascii=False)[:500])
        return resp.get("result", {})

    def initialize(self) -> None:
        self._rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                 "clientInfo": {"name": "saby-tools", "version": "1"}})
        try:
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, timeout=10)
        except Exception:
            pass

    def list_tools(self) -> list[dict]:
        if not self.sid:
            self.initialize()
        return self._rpc("tools/list").get("tools", [])

    def call_tool(self, name: str, args: dict | None = None):
        """Возвращает разобранный JSON из текстового ответа инструмента (или текст)."""
        if not self.sid:
            self.initialize()
        try:
            res = self._rpc("tools/call", {"name": name, "arguments": args or {}})
        except McpError:
            self.sid = None  # сессия могла протухнуть: одна повторная попытка
            self.initialize()
            res = self._rpc("tools/call", {"name": name, "arguments": args or {}})
        texts = [c.get("text", "") for c in res.get("content") or [] if isinstance(c, dict)]
        text = "\n".join(texts)
        if res.get("isError"):
            raise McpError(text[:500] or "isError")
        try:
            return json.loads(text)
        except ValueError:
            return text

    def get_build(self, job: str, number: int | None = None) -> dict:
        args = {"jobFullName": job, "tree": "number,building,result,url,timestamp,duration"}
        if number is not None:
            args["buildNumber"] = int(number)
        data = self.call_tool("getBuild", args)
        if isinstance(data, dict) and isinstance(data.get("result"), dict):
            data = data["result"]
        if not isinstance(data, dict) or "building" not in data:
            raise McpError("getBuild вернул неожиданный ответ: " + str(data)[:300])
        return data


def from_settings(settings: dict | None = None) -> JenkinsMcp:
    s = settings or sabycfg.load_settings()
    user, token = s.get("JENKINS_USER"), s.get("JENKINS_API_TOKEN")
    if not user or not token:
        raise McpError("нет JENKINS_USER/JENKINS_API_TOKEN: выполните `saby-tools init`")
    return JenkinsMcp(s["JENKINS_MCP_URL"], user, token, ctx=sabycfg.ssl_context(s))


def main(argv: list[str]) -> int:
    if len(argv) < 1 or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 64
    tool = argv[0]
    args = json.loads(argv[1]) if len(argv) > 1 else {}
    client = from_settings()
    if tool == "tools/list":
        for t in client.list_tools():
            print(t["name"])
        return 0
    out = client.call_tool(tool, args)
    print(out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
