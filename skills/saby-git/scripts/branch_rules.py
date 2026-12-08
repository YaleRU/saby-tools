#!/usr/bin/env python3
"""Правила веток и вех из sbis/dev-tools (src/core/tensor/tensorFlow.js, src/online/mergeRequest.js).

Только чистые функции и CLI, без сети и без записи. Источник: git.sbis.ru/sbis/dev-tools (rc-27.1000, 5a3a2d9).
Логика переписана на Python, код оригинала не копировался.

  branch_rules.py rc-target rc-26.6211 rc-26.6100 rc-26.6300 ...   # какая RC-ветка будет выбрана
  branch_rules.py work-branch rc-26.6211 feature/ea.rodionov1/task  # 26.6211/feature/ea.rodionov1/task
  branch_rules.py mask 26.6211/feature/ea.rodionov1/task            # 26.6211
  branch_rules.py milestone MASK REPO_PATH [--platform] [--online-meta] --list "имя1" --list "имя2"
"""
from __future__ import annotations

import argparse
import sys

# Репозитории, для которых веха ищется по имени продукта, а не по online/inside.
REPO_MILESTONES = {
    "sbis/cloud": "Cloud-Control",
    "orchestration/admin": "Хоттабыч",
    "sbis/middleware": "Middleware",
    "sites/wi.sbis": "wi",
    "root/wi.sbis-doc": "wi",
}


def target_rc_branch(remote_rc_branches: list[str], wanted: str) -> str | None:
    """Точная RC-ветка, иначе ближайшая старшая с тем же префиксом «rc-ГГ.Ц»; иначе None."""
    dot = wanted.rfind(".")
    prefix = wanted[: dot + 2]
    same_prefix = [b for b in remote_rc_branches if b.startswith(prefix)]
    if wanted in same_prefix:
        return wanted
    wanted_num = int(wanted[dot + 1:]) if wanted[dot + 1:].isdigit() else None
    if wanted_num is None:
        return None
    higher = []
    for b in same_prefix:
        tail = b[b.rfind(".") + 1:]
        if tail.isdigit() and wanted_num < int(tail):
            higher.append(int(tail))
    if not higher:
        return None
    return f"{wanted[: dot + 1]}{min(higher)}"


def work_branch(rc_branch: str, user_branch: str) -> str:
    """«rc-26.6211» + «feature/user/task» → «26.6211/feature/user/task»."""
    return rc_branch.replace("rc-", "", 1) + (user_branch if user_branch.startswith("/") else "/" + user_branch)


def branch_mask(branch: str) -> str:
    """Префикс до первого «/» — по нему подбирается веха. Для имени без «/» срез как в оригинале: без последнего символа."""
    i = branch.find("/")
    return branch[:i] if i >= 0 else branch[:-1]


def _by_version(milestones: list[str], version: str, name: str = "", platform: bool = False) -> str | None:
    if platform:
        needle = f"{name} ({version} Platforma)"
        best, best_minor = None, 9999
        for m in milestones:
            if m.endswith(needle):
                part = m.split(" ")[0][3:8]
                if part.isdigit() and int(part) < best_minor:
                    best, best_minor = m, int(part)
        return best
    needle = f"{version} {name + ' (' if name else ''}"
    return next((m for m in milestones if m.startswith(needle)), None)


def pick_milestone(mask: str, repo_path: str, milestones: list[str], platform: bool = False,
                   online_meta: bool = False) -> str | None:
    """Порядок поиска как в dev-tools. `milestones` — имена вех, уже отфильтрованные по маске."""
    if repo_path in REPO_MILESTONES:
        found = _by_version(milestones, mask, REPO_MILESTONES[repo_path])
        if found:
            return found
    found = _by_version(milestones, mask, "online/inside", platform or online_meta)
    if found:
        return found
    found = _by_version(milestones, mask, "Cloud-Control", platform)
    if found:
        return found
    return _by_version(milestones, mask)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("rc-target"); p.add_argument("wanted"); p.add_argument("branches", nargs="*")
    p = sub.add_parser("work-branch"); p.add_argument("rc"); p.add_argument("branch")
    p = sub.add_parser("mask"); p.add_argument("branch")
    p = sub.add_parser("milestone"); p.add_argument("mask"); p.add_argument("repo")
    p.add_argument("--platform", action="store_true"); p.add_argument("--online-meta", action="store_true")
    p.add_argument("--list", action="append", default=[])
    a = ap.parse_args(argv)
    if a.cmd == "rc-target":
        out = target_rc_branch(a.branches, a.wanted)
    elif a.cmd == "work-branch":
        out = work_branch(a.rc, a.branch)
    elif a.cmd == "mask":
        out = branch_mask(a.branch)
    else:
        out = pick_milestone(a.mask, a.repo, a.list, a.platform, a.online_meta)
    print(out if out is not None else "")
    return 0 if out else 1


if __name__ == "__main__":
    sys.exit(main())
