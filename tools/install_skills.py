"""Установить навыки ИИ-агента (skills/<имя>/) в ~/.cursor/skills/<имя>/.

Ставится каждый навык из skills/, у которого есть SKILL.md, вместе со всеми вложенными файлами
(references/, scripts/ и так далее), а не только SKILL.md.
Cursor загружает пользовательские навыки из ~/.cursor/skills автоматически, во всех проектах.
Правила безопасности (для каждого файла отдельно):
  - файла нет                              -> копируем;
  - файл совпадает с источником            -> ничего не делаем;
  - файл отличается, но это наша прошлая
    установленная версия (хэш в манифесте) -> обновляем;
  - файл отличается и правили вы           -> НЕ трогаем, сообщаем (с --force: сначала копия .bak-<время>).
Файлы, которых нет в источнике, не удаляются. Повторный запуск безопасен. Секретов не касается.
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
IGNORED_DIRS = {"__pycache__", ".git"}
# от худшего к лучшему: общий статус навыка это первый подходящий
STATUS_ORDER = ("skipped", "replaced", "updated", "installed", "unchanged")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def skill_files(src_dir: Path) -> list[Path]:
    """Относительные пути всех файлов навыка (без кэша и служебных папок)."""
    out = []
    for p in sorted(src_dir.rglob("*")):
        rel = p.relative_to(src_dir)
        if p.is_file() and not (set(rel.parts) & IGNORED_DIRS) and rel.name != MANIFEST:
            out.append(rel)
    return out


def load_recorded(manifest: Path) -> dict[str, str]:
    """Хэши, записанные нашей прошлой установкой: {относительный путь: sha256}."""
    if not manifest.is_file():
        return {}
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    files = data.get("files")
    if isinstance(files, dict):
        return {str(k): str(v) for k, v in files.items()}
    if data.get("sha256"):  # старый формат: был только SKILL.md
        return {"SKILL.md": str(data["sha256"])}
    return {}


def install_file(src: Path, dest: Path, recorded: str | None, force: bool) -> str:
    """Вернуть статус файла: installed | updated | unchanged | skipped | replaced."""
    src_hash = sha(src)

    def write(status: str) -> str:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        return status

    if not dest.exists():
        return write("installed")
    cur = sha(dest)
    if cur == src_hash:
        return "unchanged"
    if cur == recorded:
        return write("updated")
    if not force:
        return "skipped"
    shutil.copyfile(dest, dest.with_name(f"{dest.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}"))
    return write("replaced")


def install_skill(src_dir: Path, dest_root: Path, force: bool = False, details: list | None = None) -> str:
    """Установить навык целиком. Вернуть общий статус; в details добавляются (путь, статус) по файлам."""
    dest_dir = dest_root / src_dir.name
    manifest = dest_dir / MANIFEST
    old = load_recorded(manifest)
    new: dict[str, str] = {}
    statuses = []
    for rel in skill_files(src_dir):
        key = rel.as_posix()
        st = install_file(src_dir / rel, dest_dir / rel, old.get(key), force)
        statuses.append(st)
        if details is not None:
            details.append((key, st))
        if st == "skipped":
            if key in old:
                new[key] = old[key]  # оставляем прошлую запись: файл правили вы
        else:
            new[key] = sha(src_dir / rel)
    dest_dir.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"source": "saby-tools", "files": new}, ensure_ascii=False, indent=1) + "\n",
                        encoding="utf-8")
    for st in STATUS_ORDER:
        if st in statuses:
            return st
    return "unchanged"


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
        details: list = []
        st = install_skill(s, dest_root, a.force, details)
        print(f"  {s.name}: {st} -> {dest_root / s.name}")
        for rel, fst in details:
            if fst == "skipped":
                print(f"    {rel}: изменён вручную, не перезаписан. Заменить с копией: --force")
    return rc


if __name__ == "__main__":
    sys.exit(main())
