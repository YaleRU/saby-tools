#!/usr/bin/env python3
"""Установить навыки ИИ-агента (skills/<имя>/SKILL.md) в ~/.cursor/skills/<имя>/.

Cursor загружает пользовательские навыки из ~/.cursor/skills автоматически, во всех проектах.
Правила безопасности:
  - файла нет                              -> копируем;
  - файл совпадает с источником            -> ничего не делаем;
  - файл отличается, но это наша прошлая
    установленная версия (хэш в манифесте) -> обновляем;
  - файл отличается и правили вы           -> НЕ трогаем, сообщаем (с --force: сначала копия .bak-<время>).
Повторный запуск безопасен. Секретов не касается.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

MANIFEST = ".saby-tools-installed.json"
REPO_SKILLS = Path(__file__).resolve().parent.parent / "skills"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def install_skill(src_dir: Path, dest_root: Path, force: bool = False) -> str:
    """Вернуть статус: installed | updated | unchanged | skipped | replaced."""
    name = src_dir.name
    src = src_dir / "SKILL.md"
    dest_dir = dest_root / name
    dest = dest_dir / "SKILL.md"
    manifest = dest_dir / MANIFEST
    src_hash = sha(src)
    recorded = None
    if manifest.is_file():
        try:
            recorded = json.loads(manifest.read_text(encoding="utf-8")).get("sha256")
        except (ValueError, OSError):
            recorded = None

    def write(status: str) -> str:
        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        manifest.write_text(json.dumps({"sha256": src_hash, "source": "saby-tools"}) + "\n", encoding="utf-8")
        return status

    if not dest.exists():
        return write("installed")
    cur = sha(dest)
    if cur == src_hash:
        if recorded != src_hash:
            manifest.write_text(json.dumps({"sha256": src_hash, "source": "saby-tools"}) + "\n", encoding="utf-8")
        return "unchanged"
    if cur == recorded:
        return write("updated")
    if not force:
        return "skipped"
    shutil.copyfile(dest, dest.with_name(f"SKILL.md.bak-{time.strftime('%Y%m%d-%H%M%S')}"))
    return write("replaced")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--home", type=Path, default=Path.home(), help="домашний каталог (для тестов)")
    ap.add_argument("--source", type=Path, default=REPO_SKILLS)
    ap.add_argument("--force", action="store_true", help="заменить изменённый вами файл, сделав копию .bak-<время>")
    a = ap.parse_args(argv)
    dest_root = a.home / ".cursor" / "skills"
    skills = sorted(p for p in a.source.iterdir() if (p / "SKILL.md").is_file()) if a.source.is_dir() else []
    if not skills:
        print(f"нет навыков в {a.source}", file=sys.stderr)
        return 1
    rc = 0
    for s in skills:
        st = install_skill(s, dest_root, a.force)
        print(f"  {s.name}: {st} -> {dest_root / s.name / 'SKILL.md'}")
        if st == "skipped":
            print("    файл отличается и изменён вручную — не перезаписан. Заменить с копией: --force")
    return rc


if __name__ == "__main__":
    sys.exit(main())
