"""The house shared test sets (tests/shared, copied byte for byte from the PMT shared-tests folder), run against
the guards and the MCP launcher. ADOPTION.json says which sets and cases apply to this plugin and why.

1. out-paths: the launcher's --log (the only option that writes a file the user names).
2. damaged-inputs: every damaged file as hook input (both guards must refuse it: fail closed), as a settings file and
   as stub MCP input, plus the mutations of a valid hook call.
3. terminal-text: names and commands the guards and the launcher print.
4. paths-and-programs: the launcher's program search (sfmod_config.safe_which).

Run: python -I tests/test_shared_cases.py   (or through selftest.py)
"""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHARED = ROOT / "tests" / "shared"
GUARD = ROOT / "hooks" / "guard_game.py"
CODE_GUARD = ROOT / "hooks" / "guard_game_code.py"
LAUNCHER = ROOT / "mcp" / "papyrus_ref_launcher.py"
sys.path.insert(0, str(ROOT / "hooks"))
import sfmod_config as cfg  # noqa: E402

STEAM_DATA = r"C:\Program Files (x86)\Steam\steamapps\common\Starfield\Data"
PROJECT = r"C:\Users\Someone\Mods\MyMod"
ADOPTION = json.loads((SHARED / "ADOPTION.json").read_text(encoding="utf-8"))
LINE_BREAKS = {"\n", "\r", "\x0b", "\x0c", "\x85", "\u2028", "\u2029"}


def load(name):
    return json.loads((SHARED / name).read_text(encoding="utf-8"))


def needs_escape(ch):
    return unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.empty_path = self.base / "emptybin"
        self.empty_path.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("SFMOD_", "SF_PAPYRUS", "CLAUDE_PLUGIN_OPTION_", "CLAUDE_PROJECT_DIR"))}
        env["PATH"] = str(self.empty_path)
        env["SFMOD_USER_CONFIG"] = str(self.base / "no-user-config.json")
        env["CLAUDE_PROJECT_DIR"] = str(self.base)
        env.update(extra)
        return env

    def run_script(self, script, args=(), stdin=b"", env=None, timeout=30):
        proc = subprocess.run([sys.executable, "-I", str(script), *args], input=stdin, capture_output=True,
                              env=env or self.env(), timeout=timeout)
        # The console's own CRLF line ends are not part of what a guard prints.
        return (proc.returncode, proc.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n"),
                proc.stderr.decode("utf-8", errors="replace").replace("\r\n", "\n"))

    def guard(self, script, doc, env=None):
        return self.run_script(script, stdin=json.dumps(doc).encode("utf-8"), env=env)


def call(command, tool="Bash"):
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command}, "cwd": PROJECT}


class Adoption(unittest.TestCase):
    def test_adoption_file_is_complete(self):
        self.assertEqual(ADOPTION["tool"], "starfield-agent")
        self.assertEqual(ADOPTION["shared_version"], 1)
        every = set(ADOPTION["sets"]) | set(ADOPTION["skipped_sets"])
        self.assertEqual(every, {"out-paths", "damaged-inputs", "damaged-plugins", "terminal-text", "paths-and-programs"})
        cases = {c["id"] for c in load("out-paths.json")["cases"]}
        pp = load("paths-and-programs.json")
        for key in ("lookup", "spellings", "case_twins", "policy"):
            cases |= {c["id"] for c in pp[key]}
        for case_id in list(ADOPTION["not_applicable"]) + list(ADOPTION["known_limits"]):
            self.assertIn(case_id, cases)


# ------------------------------------------------------------------------------------------------ set 1


class OutPaths(Base):
    def test_log_option(self):
        for case in load("out-paths.json")["cases"]:
            cid = case["id"]
            if cid in ADOPTION["not_applicable"] or cid in ADOPTION["known_limits"]:
                continue
            with self.subTest(case=cid):
                if case.get("only_if") == "windows" and os.name != "nt":
                    continue
                t = self.base / ("t-" + cid)
                t.mkdir()
                for d in case.get("dirs", []):
                    (t / d).mkdir(parents=True, exist_ok=True)
                for f in case.get("files", []):
                    (t / f).parent.mkdir(parents=True, exist_ok=True)
                    (t / f).write_text("input", encoding="utf-8")
                skip = False
                for link in case.get("links", []):
                    try:
                        if link["kind"] == "symlink":
                            os.symlink(t / link["to"], t / link["from"])
                        else:
                            os.link(t / link["to"], t / link["from"])
                    except (OSError, NotImplementedError):
                        skip = True
                if skip:
                    print(f"skipped {cid}: the system would not make the link", file=sys.stderr)
                    continue
                out = str(t / case["out"])
                existed = os.path.lexists(out)
                code, _, err = self.run_script(LAUNCHER, ["--find", "--log", out])
                self.assertNotIn("Traceback", err)
                if case["expect"] == "write":
                    self.assertIn(code, ADOPTION["exit_codes"]["ok"] + ADOPTION["exit_codes"]["finding"], err)
                    self.assertTrue(os.path.isfile(out), "the log was not written")
                else:
                    self.assertIn(code, ADOPTION["exit_codes"]["refuse"], err)
                    self.assertIn("--log", err)
                    if not existed:
                        self.assertFalse(os.path.lexists(out), "a refused log was created")
                    for f in case.get("files", []):
                        self.assertEqual((t / f).read_text(encoding="utf-8"), "input")


# ------------------------------------------------------------------------------------------------ set 2


def mutations(sample, depth=2):
    """(mutation id, key path, changed copy): the recipe of damaged-inputs/manifest.json for keys at depth 1 and 2."""
    def walk(node, path, d):
        if not isinstance(node, dict) or d > depth:
            return
        for k in list(node):
            yield path + [k]
            yield from walk(node[k], path + [k], d + 1)

    def change(doc, keys, how):
        doc = copy.deepcopy(doc)
        parent = doc
        for k in keys[:-1]:
            parent = parent[k]
        k = keys[-1]
        if how == "m-drop-key":
            del parent[k]
        elif how == "m-null-value":
            parent[k] = None
        elif how == "m-empty-object":
            parent[k] = {}
        else:
            parent[k] = "false" if isinstance(parent[k], bool) else "12"
        return doc

    for keys in walk(sample, [], 1):
        for how in ("m-null-value", "m-empty-object", "m-wrong-type-string", "m-drop-key"):
            yield how, keys, change(sample, keys, how)


def well_formed(doc, file_tools=("Edit", "Write", "MultiEdit", "NotebookEdit"), tools=("Bash", "PowerShell")):
    """True when a hook call still has every part a guard needs (so a guard may check it and let it pass)."""
    tool, ti = doc.get("tool_name"), doc.get("tool_input")
    if not isinstance(tool, str) or tool not in tuple(tools) + tuple(file_tools) or not isinstance(ti, dict):
        return False
    if tool in file_tools:
        text = ti.get("file_path") if ti.get("file_path") is not None else ti.get("notebook_path")
    else:
        text = ti.get("command")
    return isinstance(text, str) and (doc.get("cwd") is None or isinstance(doc.get("cwd"), str))


class DamagedInputs(Base):
    files = [f for f in sorted(os.listdir(SHARED / "damaged-inputs")) if f != "manifest.json"]

    def test_every_damaged_file_as_hook_input_is_refused(self):
        for name in self.files:
            data = (SHARED / "damaged-inputs" / name).read_bytes()
            for script in (GUARD, CODE_GUARD):
                with self.subTest(case=name, guard=script.name):
                    code, out, err = self.run_script(script, stdin=data)
                    self.assertEqual(code, 2, f"a damaged hook input must block; stdout {out!r} stderr {err[:300]!r}")
                    self.assertNotIn("Traceback", err)
                    self.assertEqual(out.strip(), "")

    def test_empty_stdin_is_refused(self):
        for script in (GUARD, CODE_GUARD):
            with self.subTest(guard=script.name):
                self.assertEqual(self.run_script(script, stdin=b"")[0], 2)

    def test_mutated_calls_never_traceback_and_damaged_ones_are_refused(self):
        samples = [
            (GUARD, {"tool_name": "Bash", "tool_input": {"command": f'rm "{STEAM_DATA}\\MyMod.esm"'}, "cwd": PROJECT}),
            (GUARD, {"tool_name": "Write", "tool_input": {"file_path": STEAM_DATA + r"\MyMod.esm"}, "cwd": PROJECT}),
            (CODE_GUARD, {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "cwd": PROJECT}),
        ]
        for script, sample in samples:
            self.assertEqual(self.guard(script, sample)[0], 2 if script == GUARD else 0)
            for how, keys, doc in mutations(sample):
                with self.subTest(case=f"{script.name} {how} {'.'.join(keys)}"):
                    code, _, err = self.guard(script, doc)
                    self.assertNotIn("Traceback", err)
                    self.assertIn(code, (0, 2))
                    if not well_formed(doc, tools=("Bash", "PowerShell") if script == CODE_GUARD else
                                       ("Bash", "PowerShell", "Edit", "Write", "MultiEdit", "NotebookEdit"),
                                       file_tools=() if script == CODE_GUARD else
                                       ("Edit", "Write", "MultiEdit", "NotebookEdit")):
                        self.assertEqual(code, 2, f"a damaged call was let through: {json.dumps(doc)}")

    def test_damaged_settings_file_never_opens_the_guard(self):
        danger = call(f'rm "{STEAM_DATA}\\MyMod.esm"')
        for name in self.files:
            path = self.base / ("settings-" + name)
            path.write_bytes((SHARED / "damaged-inputs" / name).read_bytes())
            env = self.env(SFMOD_USER_CONFIG=str(path))
            with self.subTest(case=name):
                code, _, err = self.guard(GUARD, danger, env)
                self.assertEqual(code, 2, err)
                self.assertNotIn("Traceback", err)
                code, _, err = self.guard(CODE_GUARD, call("git status"), env)
                self.assertIn(code, (0, 2))
                self.assertNotIn("Traceback", err)
                code, _, err = self.run_script(LAUNCHER, ["--find"], env=env)
                self.assertIn(code, (0, 1, 2), err)
                self.assertNotIn("Traceback", err)

    def test_damaged_files_as_stub_input_never_traceback(self):
        for name in self.files:
            with self.subTest(case=name):
                code, _, err = self.run_script(LAUNCHER, stdin=(SHARED / "damaged-inputs" / name).read_bytes())
                self.assertEqual(code, 0, err)
                self.assertNotIn("Traceback", err)


# ------------------------------------------------------------------------------------------------ set 4


class TerminalText(Base):
    cases = load("terminal-text.json")["cases"]

    def test_one_line_matches_the_example_for_every_short_case(self):
        for case in self.cases:
            if "example_safe" in case and "text" in case:
                with self.subTest(case=case["id"]):
                    self.assertEqual(cfg.one_line(case["text"]), case["example_safe"])

    def check_rules(self, case, text, shown):
        """`shown` is the one printed line holding the text. Checks the rules of terminal-text.json."""
        rules = case["rules"]
        if "no_raw" in rules:
            self.assertFalse([c for c in shown if needs_escape(c) and c != "\t"], "a raw control or format character")
        if "one_line" in rules:
            self.assertFalse([c for c in shown if c in LINE_BREAKS])
        if "visible_kept" in rules:
            self.assertIn(cfg.one_line(text), shown)
        if "unchanged" in rules:
            self.assertIn(text, shown)
        if "unchanged_or_marked_cut" in rules:
            self.assertTrue(text in shown or "..." in shown)

    def test_data_guard_message(self):
        for case in self.cases:
            text = case.get("text") or case["repeat"]["text"] * case["repeat"]["count"]
            with self.subTest(case=case["id"]):
                code, _, err = self.guard(GUARD, call(f'rm "{STEAM_DATA}\\{text}"'), None)
                self.assertEqual(code, 2, err[:300])
                lines = err.split("\n")
                self.assertEqual(len(lines), 3, "the refusal must be two lines: the message and the advice")
                self.assertTrue(lines[0].startswith("starfield-agent guard: "))
                self.check_rules(case, text, lines[0])
                self.assertLess(len(err), 5000)

    def test_launcher_message(self):
        for case in self.cases:
            text = case.get("text") or case["repeat"]["text"] * case["repeat"]["count"]
            with self.subTest(case=case["id"]):
                settings = self.base / "user.json"
                settings.write_text(json.dumps({"papyrus_ref": "C:/NoSuch/" + text + "x"}), encoding="utf-8")
                code, out, err = self.run_script(LAUNCHER, ["--find"], env=self.env(SFMOD_USER_CONFIG=str(settings)))
                self.assertEqual(code, 1, err[:300])
                lines = [ln for ln in err.split("\n") if ln]
                self.assertTrue(all(ln.startswith("papyrus-ref launcher: ") for ln in lines), lines[:3])
                self.assertLess(len(err), 5000)
                shown = " ".join(lines)
                if "visible_kept" in case["rules"] or "unchanged" in case["rules"]:
                    self.assertIn(cfg.one_line("C:/NoSuch/" + text + "x"), shown)
                self.assertFalse([c for c in shown if needs_escape(c) and c != "\t"])


# ------------------------------------------------------------------------------------------------ set 5


class ProgramLookup(Base):
    def test_launcher_search(self):
        cwd_before, path_before = os.getcwd(), os.environ.get("PATH")
        try:
            for case in load("paths-and-programs.json")["lookup"]:
                cid = case["id"]
                if cid in ADOPTION["not_applicable"] or cid in ADOPTION["known_limits"]:
                    continue
                if case.get("only_if") == "windows" and os.name != "nt":
                    continue
                with self.subTest(case=cid):
                    t = self.base / ("p-" + cid)
                    cwd = t / "cwd"
                    cwd.mkdir(parents=True)
                    prog = "tool.exe" if os.name == "nt" else "tool"

                    def make(folder, files):
                        folder.mkdir(parents=True, exist_ok=True)
                        for f in files:
                            p = folder / f.replace("$PROG", prog)
                            p.write_text("x", encoding="utf-8")
                            p.chmod(0o755)

                    make(cwd, case.get("cwd_files", []))
                    entries = []
                    for e in case["path"]:
                        if "entry" in e:
                            entries.append(e["entry"])
                        elif "relative" in e:
                            make(cwd / e["relative"], e.get("files", []))
                            entries.append(e["relative"])
                        else:
                            make(t / e["dir"], e.get("files", []))
                            entries.append(f'"{t / e["dir"]}"' if e.get("quoted") else str(t / e["dir"]))
                    os.environ["PATH"] = os.pathsep.join(entries)
                    os.chdir(cwd)
                    query = case["query"].replace("$PROG", "tool" if os.name == "nt" and case["query"] == "$PROG" else prog)
                    found = cfg.safe_which([query], str(cwd))
                    want = case["expect"]["found"]
                    if want is None:
                        self.assertIsNone(found)
                    else:
                        self.assertIsNotNone(found)
                        self.assertEqual(os.path.normcase(os.path.dirname(found)), os.path.normcase(str(t / want)))
        finally:
            os.chdir(cwd_before)
            if path_before is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = path_before


if __name__ == "__main__":
    unittest.main()
