from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from fge.adapters.work_record_input import WorkRecordFileAdapter
from fge.core import build_update, INTENT_FORCE_ARTICLE

HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]
SCRIPT = ROOT / "scripts" / "day_session.py"


class HikariPreviewTest(unittest.TestCase):
    def preview(self, command, *extra, ok=True):
        # No Git binary or ledger. Even error messages must exclude submitted values.
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, "-IB", str(SCRIPT), command, "--preview",
                 "--repo", "hidden-repo", "--records-dir", "hidden-folder",
                 "--project", "HIKARI", "--summary", "hidden-draft",
                 "--timezone", "hidden-zone", *extra],
                cwd=tmp, env=dict(os.environ, PATH=""), text=True, capture_output=True,
            )
            self.assertEqual(list(Path(tmp).iterdir()), [])
        self.assertNotIn("hidden", result.stdout + result.stderr)
        self.assertNotIn("HIKARI", result.stdout + result.stderr)
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
        if not ok:
            self.assertEqual(result.stdout, "")
            self.assertIn("FGE_DAY_SESSION_ERROR", result.stderr)
            return
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_preview_reports_only_draft_categories(self):
        for command, record_type, intent in [
            ("checkpoint", "CHECKPOINT", "AUTO"),
            ("article", "ARTICLE_CHECKPOINT", "FORCE_ARTICLE"),
            ("end-day", "END_DAY", "AUTO"),
        ]:
            with self.subTest(command=command):
                result = self.preview(command, "--media-ref", "hidden-media",
                                      "--evidence-ref", "hidden-ref", "--source-type", "FIELD_CAPTURE")
                self.assertEqual(result, {
                    "status": "PREVIEW_ONLY", "record_type": record_type,
                    "source_type": "FIELD_CAPTURE", "explicit_intent": intent,
                    "media_state": "REFERENCED", "ledger_checked": False,
                    "saved": False, "sealed": False,
                })

    def test_preview_rejects_bad_inputs_and_never_grants_a_commit(self):
        for options in [
            ("--commit",), ("--source-type", "hidden-invalid"), ("--hidden-extra",),
            ("--project", " "), ("--summary", ""), ("--source-adapter", " "),
            ("--session", " "), ("--media-ref", " "), ("--evidence-ref", ""),
            ("--media-state", "NONE", "--media-ref", "hidden-media"),
            ("--media-state", "PERSISTED"), ("--media-state", "INCOMPLETE"),
        ]:
            with self.subTest(options=options):
                self.preview("end-day", *options, ok=False)
        restored = self.preview("end-day", "--media-state", "PERSISTED",
                                "--media-ref", "hidden-media", "--intent", "RECORD_ONLY")
        self.assertEqual(restored["explicit_intent"], "RECORD_ONLY")
        self.assertFalse(restored["sealed"])


class DaySessionCLITest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.git("init")
        self.git("config", "user.name", "FGE Test")
        self.git("config", "user.email", "fge-test@example.invalid")
        (self.repo / "README.md").write_text("fixture\n", encoding="utf-8")
        self.git("add", "README.md")
        self.git("commit", "-m", "fixture")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args, check=True):
        return subprocess.run(
            ["git", "-C", str(self.repo), *args],
            check=check,
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def run_cli(self, command, *extra, check=True):
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                command,
                "--repo",
                str(self.repo),
                "--project",
                "FOUNDRY GROWTH ENGINE",
                "--summary",
                f"{command} fixture",
                "--session",
                "day_test",
                "--source-adapter",
                "test-agent",
                *extra,
            ],
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if check and proc.returncode != 0:
            self.fail(f"CLI failed: {proc.stderr}\n{proc.stdout}")
        return proc

    def receipt(self, proc):
        return json.loads(proc.stdout)

    def test_preview_leaves_a_sealed_session_and_staging_untouched(self):
        sealed = self.receipt(self.run_cli("end-day", "--commit"))
        path = self.repo / sealed["record_path"]
        record = path.read_bytes()
        (self.repo / "README.md").write_text("staged\n", encoding="utf-8")
        self.git("add", "README.md")
        staged = self.git("diff", "--cached").stdout
        result = self.receipt(self.run_cli("checkpoint", "--preview"))
        self.assertFalse(result["ledger_checked"])
        self.assertEqual(path.read_bytes(), record)
        self.assertEqual(list((self.repo / ".fge").rglob("*.json")), [path])
        self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), sealed["commit_sha"])
        self.assertEqual(self.git("diff", "--cached").stdout, staged)
        self.assertEqual(self.run_cli("checkpoint", "--commit", check=False).returncode, 2)

    def test_three_command_lifecycle_commits_and_seals(self):
        cp = self.receipt(self.run_cli("checkpoint", "--commit"))
        self.assertEqual(cp["status"], "COMMITTED")
        self.assertEqual(cp["session_sequence"], 1)
        self.assertEqual(cp["session_state"], "OPEN")
        self.assertTrue(cp["commit_sha"])

        article = self.receipt(
            self.run_cli(
                "article",
                "--article-instruction",
                "この記事は実運用のDAY SESSIONを主題にする",
                "--commit",
            )
        )
        self.assertEqual(article["session_sequence"], 2)
        self.assertEqual(article["session_state"], "OPEN")

        evidence = WorkRecordFileAdapter(self.repo).collect()
        article_ev = next(x for x in evidence if x.source_id == article["record_id"])
        self.assertEqual(article_ev.explicit_intent, INTENT_FORCE_ARTICLE)
        self.assertTrue(build_update(article_ev, {}).article_candidate)

        end = self.receipt(self.run_cli("end-day", "--commit"))
        self.assertEqual(end["session_sequence"], 3)
        self.assertEqual(end["session_state"], "SEALED")
        self.assertTrue(end["commit_sha"])

        reopened = self.run_cli("checkpoint", "--commit", check=False)
        self.assertEqual(reopened.returncode, 2)
        self.assertIn("already SEALED", reopened.stderr)

    def test_exact_file_commit_does_not_take_unrelated_staged_change(self):
        unrelated = self.repo / "unrelated.txt"
        unrelated.write_text("keep staged\n", encoding="utf-8")
        self.git("add", "unrelated.txt")

        receipt = self.receipt(self.run_cli("checkpoint", "--commit"))
        names = [
            x.strip()
            for x in self.git("show", "--pretty=format:", "--name-only", receipt["commit_sha"]).stdout.splitlines()
            if x.strip()
        ]
        self.assertEqual(names, [receipt["record_path"]])
        still_staged = self.git("diff", "--cached", "--name-only").stdout.splitlines()
        self.assertIn("unrelated.txt", still_staged)

    def test_failed_commit_rolls_back_record_and_never_returns_receipt(self):
        hook = self.repo / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        before = self.git("rev-parse", "HEAD").stdout.strip()

        proc = self.run_cli("checkpoint", "--commit", check=False)
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn('"status": "COMMITTED"', proc.stdout)
        self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), before)
        self.assertEqual(list((self.repo / ".fge").rglob("*.json")), [])

    def test_local_only_is_explicitly_not_a_committed_save(self):
        receipt = self.receipt(self.run_cli("checkpoint"))
        self.assertEqual(receipt["status"], "LOCAL_ONLY")
        self.assertIsNone(receipt["commit_sha"])
        self.assertTrue((self.repo / receipt["record_path"]).exists())

    def test_end_day_rejects_incomplete_media(self):
        proc = self.run_cli(
            "end-day",
            "--media-ref",
            "chat-only://photo-1",
            "--media-state",
            "INCOMPLETE",
            check=False,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("cannot seal", proc.stderr)
        self.assertEqual(list((self.repo / ".fge").rglob("*.json")), [])

    def test_record_only_checkpoint_stays_source_only(self):
        receipt = self.receipt(self.run_cli("checkpoint", "--intent", "RECORD_ONLY"))
        evidence = WorkRecordFileAdapter(self.repo).collect()
        ev = next(x for x in evidence if x.source_id == receipt["record_id"])
        self.assertEqual(ev.explicit_intent, "RECORD_ONLY")
        self.assertFalse(build_update(ev, {}).article_candidate)


if __name__ == "__main__":
    unittest.main()
