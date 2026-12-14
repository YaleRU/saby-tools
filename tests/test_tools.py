"""Тесты saby-tools без сети: uv run --no-project --python 3.13 -m unittest discover -s tests"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import jenkins_mcp  # noqa: E402
import jenkins_wait  # noqa: E402
import install_skills  # noqa: E402
import sabycfg  # noqa: E402
import saby_tools  # noqa: E402


class FakeClient:
    def __init__(self, seq):
        self.seq = list(seq)
        self.calls = []

    def get_build(self, job, number=None):
        self.calls.append(number)
        item = self.seq.pop(0) if len(self.seq) > 1 else self.seq[0]
        if isinstance(item, Exception):
            raise item
        return dict(item)


def b(n, building, result=None):
    return {"number": n, "building": building, "result": result, "url": f"http://ci/job/x/{n}/"}


def run_wait(client, **kw):
    out, sleeps = [], []
    kw.setdefault("interval", 10)
    kw.setdefault("timeout", 100)
    t = [0.0]

    def sleep(s):
        sleeps.append(s)
        t[0] += s
    code = jenkins_wait.cmd_wait(client, "x", kw.pop("number", 5), out=out.append, sleep=sleep, clock=lambda: t[0], **kw)
    return code, out, sleeps


class WaitTests(unittest.TestCase):
    def test_finished_success_exits_without_sleep(self):
        code, out, sleeps = run_wait(FakeClient([b(5, False, "SUCCESS")]))
        self.assertEqual(code, 0)
        self.assertEqual(sleeps, [])
        self.assertTrue(out[-1].startswith("RESULT=SUCCESS build=5"))

    def test_running_then_failure(self):
        code, out, sleeps = run_wait(FakeClient([b(5, True), b(5, True), b(5, False, "FAILURE")]))
        self.assertEqual(code, 1)
        self.assertEqual(len(sleeps), 2)
        self.assertIn("RESULT=FAILURE", out[-1])

    def test_timeout(self):
        code, out, _ = run_wait(FakeClient([b(5, True)]), timeout=35)
        self.assertEqual(code, 2)
        self.assertTrue(out[-1].startswith("RESULT=TIMEOUT"))

    def test_errors_reset_and_limit(self):
        err = RuntimeError("boom")
        code, _, _ = run_wait(FakeClient([err, b(5, True), err, b(5, False, "SUCCESS")]), max_errors=2)
        self.assertEqual(code, 0)
        code, out, _ = run_wait(FakeClient([err]), max_errors=3)
        self.assertEqual(code, 3)
        self.assertTrue(out[-1].startswith("RESULT=CHECK_FAILED"))

    def test_last_build_is_pinned(self):
        c = FakeClient([b(7, True), b(7, False, "SUCCESS")])
        code, _, _ = run_wait(c, number=None)
        self.assertEqual(code, 0)
        self.assertEqual(c.calls, [None, 7])

    def test_after_waits_for_new_build(self):
        c = FakeClient([b(12, False, "SUCCESS"), b(13, True), b(13, False, "UNSTABLE")])
        code, out, _ = run_wait(c, number=None, after=12)
        self.assertEqual(code, 1)
        self.assertEqual(c.calls, [None, None, 13])
        self.assertIn("RESULT=UNSTABLE build=13", out[-1])

    def test_after_started_only(self):
        c = FakeClient([b(12, False, "SUCCESS"), b(13, True)])
        code, out, _ = run_wait(c, number=None, after=12, started_only=True)
        self.assertEqual(code, 0)
        self.assertTrue(out[-1].startswith("RESULT=STARTED build=13"))


class StatusTests(unittest.TestCase):
    def test_status_lines(self):
        out = []
        self.assertEqual(jenkins_wait.cmd_status(FakeClient([b(10, False, "SUCCESS")]), "x", 10, None, out.append), 0)
        self.assertTrue(out[-1].startswith("finished=true result=SUCCESS build=10"))
        self.assertEqual(jenkins_wait.cmd_status(FakeClient([b(12, True)]), "x", 12, None, out.append), 1)
        self.assertTrue(out[-1].startswith("finished=false"))
        self.assertEqual(jenkins_wait.cmd_status(FakeClient([b(12, True)]), "x", None, 12, out.append), 1)
        self.assertIn("started=false", out[-1])
        self.assertEqual(jenkins_wait.cmd_status(FakeClient([RuntimeError("x")]), "x", 1, None, out.append), 3)

    def test_usage_errors(self):
        self.assertEqual(jenkins_wait.main(["wait", "job", "12", "--after", "3"]), 64)
        self.assertEqual(jenkins_wait.main(["wait", "job", "--started"]), 64)
        self.assertEqual(jenkins_wait.parse_duration("5m"), 300)
        self.assertEqual(jenkins_wait.parse_duration("90"), 90)


class JobRefTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(jenkins_mcp.parse_job_ref("a/b%2Fc"), ("a/b%2Fc", None))
        url = "http://ci-platform.sbis.ru/job/branch_x/job/26.6211%252Fbugfix%252Fu%252F1-x/12/"
        self.assertEqual(jenkins_mcp.parse_job_ref(url), ("branch_x/26.6211%2Fbugfix%2Fu%2F1-x", 12))
        self.assertEqual(jenkins_wait.resolve(url, None), ("branch_x/26.6211%2Fbugfix%2Fu%2F1-x", 12))
        self.assertEqual(jenkins_wait.resolve(url, "last")[1], None)

    def test_sse_body(self):
        body = 'id: 1\nevent: message\ndata: {"jsonrpc":"2.0","id":3,"result":{"ok":1}}\n\n'
        self.assertEqual(jenkins_mcp._parse_body(body)["result"], {"ok": 1})


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {"SABY_TOOLS_HOME": self.tmp.name}

    def tearDown(self):
        self.tmp.cleanup()

    def test_secret_goes_to_secrets_file_0600(self):
        p = sabycfg.set_value("JENKINS_API_TOKEN", "abc def", self.env)
        self.assertEqual(p.name, "secrets.env")
        if os.name == "posix":
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        p2 = sabycfg.set_value("JENKINS_USER", "ii.ivanov", self.env)
        self.assertEqual(p2.name, "config.env")
        s = sabycfg.load_settings(self.env)
        self.assertEqual(s["JENKINS_API_TOKEN"], "abc def")
        self.assertEqual(s["JENKINS_USER"], "ii.ivanov")
        s = sabycfg.load_settings({**self.env, "JENKINS_USER": "env.user"})
        self.assertEqual(s["JENKINS_USER"], "env.user")
        sabycfg.set_value("JENKINS_USER", "", self.env)
        self.assertNotIn("JENKINS_USER", sabycfg.load_env_file(p2))

    def test_parse_env(self):
        d = sabycfg.parse_env_text('# c\nexport A="x y"\nB=\'q\'\n1BAD=1\nnoeq\n')
        self.assertEqual(d, {"A": "x y", "B": "q"})

    def test_mask(self):
        self.assertEqual(sabycfg.mask("SABY_PASSWORD", "p"), "*** (задано)")
        self.assertEqual(sabycfg.mask("SABY_LOGIN", "l"), "l")


class McpConfigTests(unittest.TestCase):
    def test_no_secrets_and_merge(self):
        gen = saby_tools.mcp_config("cursor")
        self.assertEqual(set(gen["mcpServers"]), {"saby-tasks", "jenkins", "tensor-search", "sabyverter"})
        text = json.dumps(gen)
        for bad in ("PASSWORD", "TOKEN", "Basic ", "Bearer "):
            self.assertNotIn(bad, text)
        self.assertEqual(saby_tools.mcp_config("vscode")["servers"]["jenkins"]["type"], "stdio")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "mcp.json"
            p.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}))
            backup = saby_tools.merge_config(p, gen)
            data = json.loads(p.read_text())
            self.assertIn("other", data["mcpServers"])
            self.assertIn("jenkins", data["mcpServers"])
            self.assertTrue(backup.exists())


class InstallSkillsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)
        self.src = install_skills.REPO_SKILLS / "saby-code-quality"
        self.dest = self.home / ".cursor" / "skills" / "saby-code-quality" / "SKILL.md"
        self.root = self.home / ".cursor" / "skills"

    def test_source_has_matching_frontmatter(self):
        head = (self.src / "SKILL.md").read_text(encoding="utf-8").split("---")[1]
        self.assertIn("name: saby-code-quality", head)
        self.assertIn("description:", head)

    def test_install_copies_and_rerun_is_unchanged(self):
        self.assertEqual(install_skills.install_skill(self.src, self.root), "installed")
        self.assertEqual(self.dest.read_bytes(), (self.src / "SKILL.md").read_bytes())
        self.assertEqual(install_skills.install_skill(self.src, self.root), "unchanged")

    def test_user_edit_is_not_overwritten(self):
        install_skills.install_skill(self.src, self.root)
        self.dest.write_text("my edit", encoding="utf-8")
        self.assertEqual(install_skills.install_skill(self.src, self.root), "skipped")
        self.assertEqual(self.dest.read_text(encoding="utf-8"), "my edit")

    def test_foreign_existing_file_is_not_overwritten(self):
        self.dest.parent.mkdir(parents=True)
        self.dest.write_text("foreign", encoding="utf-8")
        self.assertEqual(install_skills.install_skill(self.src, self.root), "skipped")
        self.assertEqual(self.dest.read_text(encoding="utf-8"), "foreign")

    def test_force_makes_backup(self):
        self.dest.parent.mkdir(parents=True)
        self.dest.write_text("foreign", encoding="utf-8")
        self.assertEqual(install_skills.install_skill(self.src, self.root, force=True), "replaced")
        backups = list(self.dest.parent.glob("SKILL.md.bak-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "foreign")
        self.assertEqual(self.dest.read_bytes(), (self.src / "SKILL.md").read_bytes())

    def test_old_installed_version_is_updated(self):
        with tempfile.TemporaryDirectory() as t:
            old = Path(t) / "saby-code-quality"
            old.mkdir()
            (old / "SKILL.md").write_text("v1", encoding="utf-8")
            install_skills.install_skill(old, self.root)
            (old / "SKILL.md").write_text("v2", encoding="utf-8")
            self.assertEqual(install_skills.install_skill(old, self.root), "updated")
            self.assertEqual(self.dest.read_text(encoding="utf-8"), "v2")


class InstallAllSkillsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)
        self.root = self.home / ".cursor" / "skills"
        self.names = sorted(p.name for p in install_skills.REPO_SKILLS.iterdir() if (p / "SKILL.md").is_file())

    def test_repo_has_expected_skills_and_frontmatter_matches_dir(self):
        self.assertEqual(self.names, ["saby-code-quality", "saby-git", "saby-wasaby-cli"])
        for n in self.names:
            head = (install_skills.REPO_SKILLS / n / "SKILL.md").read_text(encoding="utf-8").split("---")[1]
            self.assertIn(f"name: {n}\n", head)
            self.assertIn("description:", head)

    def test_copied_skills_name_source_and_commit(self):
        for n in ("saby-git", "saby-wasaby-cli"):
            text = (install_skills.REPO_SKILLS / n / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("Источник: git.sbis.ru/on.elifantev/saby-skills (master acd9633)", text)

    def test_main_installs_every_skill_with_subfolders(self):
        self.assertEqual(install_skills.main(["--home", str(self.home)]), 0)
        for n in self.names:
            self.assertTrue((self.root / n / "SKILL.md").is_file(), n)
        cli = self.root / "saby-wasaby-cli"
        for f in ("COMMANDS.md", "BL_MOCKS.md"):
            self.assertEqual((cli / "references" / f).read_bytes(),
                             (install_skills.REPO_SKILLS / "saby-wasaby-cli" / "references" / f).read_bytes())

    def test_rerun_is_unchanged_for_all(self):
        install_skills.main(["--home", str(self.home)])
        for n in self.names:
            self.assertEqual(install_skills.install_skill(install_skills.REPO_SKILLS / n, self.root), "unchanged")

    def test_edited_reference_is_protected_and_force_backs_up(self):
        install_skills.main(["--home", str(self.home)])
        ref = self.root / "saby-wasaby-cli" / "references" / "COMMANDS.md"
        ref.write_text("my edit", encoding="utf-8")
        src = install_skills.REPO_SKILLS / "saby-wasaby-cli"
        details: list = []
        self.assertEqual(install_skills.install_skill(src, self.root, details=details), "skipped")
        self.assertIn(("references/COMMANDS.md", "skipped"), details)
        self.assertEqual(ref.read_text(encoding="utf-8"), "my edit")
        self.assertEqual(install_skills.install_skill(src, self.root, force=True), "replaced")
        backups = list(ref.parent.glob("COMMANDS.md.bak-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "my edit")
        self.assertEqual(ref.read_bytes(), (src / "references" / "COMMANDS.md").read_bytes())

    def test_new_file_in_source_is_added_and_old_updated(self):
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "demo"
            (src / "references").mkdir(parents=True)
            (src / "SKILL.md").write_text("v1", encoding="utf-8")
            install_skills.install_skill(src, self.root)
            (src / "SKILL.md").write_text("v2", encoding="utf-8")
            (src / "references" / "a.md").write_text("a", encoding="utf-8")
            self.assertEqual(install_skills.install_skill(src, self.root), "updated")
            self.assertEqual((self.root / "demo" / "SKILL.md").read_text(encoding="utf-8"), "v2")
            self.assertEqual((self.root / "demo" / "references" / "a.md").read_text(encoding="utf-8"), "a")

    def test_old_manifest_format_still_allows_update(self):
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "demo"
            src.mkdir()
            (src / "SKILL.md").write_text("v1", encoding="utf-8")
            install_skills.install_skill(src, self.root)
            import hashlib
            m = self.root / "demo" / install_skills.MANIFEST
            m.write_text(json.dumps({"sha256": hashlib.sha256(b"v1").hexdigest(), "source": "saby-tools"}))
            (src / "SKILL.md").write_text("v2", encoding="utf-8")
            self.assertEqual(install_skills.install_skill(src, self.root), "updated")

    def test_skill_files_have_no_secrets(self):
        import re
        bad = re.compile(r"(?i)(password|api[_-]?token|secret)\s*[=:]\s*['\"]?[A-Za-z0-9+/_-]{12,}")
        for f in install_skills.REPO_SKILLS.rglob("*.md"):
            self.assertIsNone(bad.search(f.read_text(encoding="utf-8")), str(f))

    def test_code_quality_has_severity_and_mistakes_table(self):
        text = (install_skills.REPO_SKILLS / "saby-code-quality" / "SKILL.md").read_text(encoding="utf-8")
        for code, lvl in (("SUB-01", "HIGH"), ("LIF-03", "MEDIUM"), ("CAP-01", "LOW")):
            self.assertIn(f"- {code} ({lvl}).", text)
        self.assertIn("Частые ошибки при ревью утечек", text)

    def test_wasaby_cli_has_stand_knowledge(self):
        text = (install_skills.REPO_SKILLS / "saby-wasaby-cli" / "SKILL.md").read_text(encoding="utf-8")
        for s in ("--maxWorkers=2", "--workerIdleMemoryLimit=512MB", "buildOnChangeWatcher", "ошибка окружения"):
            self.assertIn(s, text)

    def test_dev_tools_skill_is_installed_with_script_and_has_source(self):
        install_skills.main(["--home", str(self.home)])
        base = self.root / "saby-git"
        for f in ("SKILL.md", "references/dev-tools.md", "references/dev-tools-config.md", "references/dev-tools-mr-flow.md", "scripts/branch_rules.py"):
            self.assertTrue((base / f).is_file(), f)
        text = (install_skills.REPO_SKILLS / "saby-git" / "references" / "dev-tools.md").read_text(encoding="utf-8")
        self.assertIn("git.sbis.ru/sbis/dev-tools", text)
        self.assertIn("5a3a2d9", text)
        self.assertFalse(list((install_skills.REPO_SKILLS / "saby-git").rglob("secrets.json")))


class DevToolsBranchRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import importlib.util
        path = Path(__file__).resolve().parent.parent / "skills" / "saby-git" / "scripts" / "branch_rules.py"
        spec = importlib.util.spec_from_file_location("branch_rules", path)
        cls.br = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.br)

    def test_rc_exact_then_nearest_higher_then_none(self):
        b = ["rc-26.6100", "rc-26.6211", "rc-26.6250", "rc-26.6300", "rc-27.1000", "rc-26.5999"]
        self.assertEqual(self.br.target_rc_branch(b, "rc-26.6211"), "rc-26.6211")
        self.assertEqual(self.br.target_rc_branch(["rc-26.6300", "rc-26.6250"], "rc-26.6211"), "rc-26.6250")
        self.assertIsNone(self.br.target_rc_branch(["rc-26.6100", "rc-27.1000"], "rc-26.6211"))
        self.assertIsNone(self.br.target_rc_branch(["rc-26.5999"], "rc-26.6211"))

    def test_work_branch_and_mask(self):
        self.assertEqual(self.br.work_branch("rc-26.6211", "feature/u/t"), "26.6211/feature/u/t")
        self.assertEqual(self.br.work_branch("rc-26.6211", "/feature/u/t"), "26.6211/feature/u/t")
        self.assertEqual(self.br.branch_mask("26.6211/feature/u/t"), "26.6211")

    def test_milestone_order(self):
        ms = ["26.6211 Cloud-Control (26.6211 Platforma)", "26.6211 online/inside (26.6211 Platforma)",
              "26.6211 online/inside (x)", "26.6211 Other"]
        pick = self.br.pick_milestone
        self.assertEqual(pick("26.6211", "a/b", ms, platform=True), "26.6211 online/inside (26.6211 Platforma)")
        self.assertEqual(pick("26.6211", "a/b", ms), "26.6211 online/inside (26.6211 Platforma)")
        self.assertEqual(pick("26.6211", "a/b", ["26.6211 Cloud-Control (a)", "26.6211 online/inside (x)"]),
                         "26.6211 online/inside (x)")
        self.assertEqual(pick("26.6211", "sbis/cloud", ["26.6211 Cloud-Control (a)", "26.6211 online/inside (x)"]),
                         "26.6211 Cloud-Control (a)")
        self.assertEqual(pick("26.6211", "a/b", ["26.6211 Other"]), "26.6211 Other")
        self.assertIsNone(pick("26.6211", "a/b", ["26.6100 Other"]))


if __name__ == "__main__":
    unittest.main()
