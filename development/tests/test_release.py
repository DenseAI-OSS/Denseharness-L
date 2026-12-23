"""Offline invariants for the reviewer launcher. No simulator or provider access."""

import contextlib
import io
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from argparse import Namespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import study
import training
import candidate
import launch
from study import digest, dump, newfile


class StudyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.run_dir = Path(directory.name)
        self.study = self.run_dir / "simulator/study"
        self.engine = self.run_dir / "engine"
        self.plan = {"tasks": ["BinFill"]}
        self.db = self.study / "attempts.sqlite3"
        self.receipts = self.run_dir / "receipts"
        self.receipts.mkdir()
        (self.engine / "feedback").mkdir(parents=True)
        newfile(self.study / "study.json", b"{}")
        newfile(self.run_dir / "grant.json", dump(dict(study_sha256=digest(b"{}"))))
        self.execute("CREATE TABLE attempts(task TEXT, ended INTEGER)")

    def execute(self, sql, rows=None):
        with contextlib.closing(sqlite3.connect(self.db)) as db, db:
            if rows is not None:
                db.executemany(sql, rows)
            else:
                db.execute(sql)

    def account(self):
        return training.reconcile(self.run_dir, self.plan)

    def test_initial_revision(self):
        self.assertEqual(len(study.starter()), 51)
        self.assertEqual(len(study.TASKS), 16)

    def test_requires_opt_in(self):
        for action in ("train", "probe", "offline"):
            args = launch.parser().parse_args([action, "--root", str(self.run_dir)])
            with self.assertRaisesRegex(ValueError, "requires --run"):
                launch.main(args)

    def test_locks(self):
        (self.receipts / "BinFill.lock").touch()
        self.assertEqual(sum(self.account()["counts"].values()), 0)
        (self.receipts / "other.lock").touch()
        with self.assertRaisesRegex(ValueError, "unrecognized receipt"):
            self.account()

    def test_eleventh_start(self):
        self.execute("INSERT INTO attempts VALUES ('BinFill',?)", [(1,)] * 11)
        with self.assertRaisesRegex(ValueError, "budget"):
            self.account()

    def test_outside_subset(self):
        service = training.Service.__new__(training.Service)
        service.plan = self.plan
        service.run = self.run_dir
        service.failed = False
        with self.assertRaisesRegex(ValueError, "subset"):
            service.command(dict(op="reset", task="MoveCube"))
        self.execute("INSERT INTO attempts VALUES ('MoveCube',1)")
        with self.assertRaisesRegex(ValueError, "task violation"):
            self.account()

    def test_unclosed_or_missing_receipt(self):
        self.execute("INSERT INTO attempts VALUES ('BinFill',NULL)")
        with self.assertRaisesRegex(ValueError, "unresolved attempt"):
            self.account()
        self.execute("UPDATE attempts SET ended=1")
        with self.assertRaisesRegex(ValueError, "unreconciled starts"):
            self.account()

    def test_full_budget_and_feedback(self):
        revision = digest(b"{}")
        newfile(self.engine / "evidence/revisions" / (revision + ".json"), b"{}")
        for ordinal in range(1, 11):
            ticket = f"{ordinal:032x}"
            root = self.receipts / ticket
            row = dict(task="BinFill", revision=revision, seed=1)
            newfile(root / "before.json", dump(dict(row, ordinal=ordinal)))
            newfile(root / "accounted.json", dump(dict(count=ordinal)))
            newfile(root / "closed.json", dump(dict(started=True)))
            feedback = self.engine / "feedback" / ticket / "summary.json"
            newfile(feedback, dump(dict(row, split="train", id=ticket)))
        self.execute("INSERT INTO attempts VALUES ('BinFill',1)", [()] * 10)
        self.assertEqual(self.account()["counts"]["BinFill"], 10)
        feedback.unlink()
        feedback.write_bytes(dump(dict(row, split="test", id=ticket)))
        with self.assertRaisesRegex(ValueError, "feedback mismatch"):
            self.account()

    def test_seal_and_test_plans(self):
        dest = self.run_dir / "sealed"
        for path in (
            "configuration.json",
            "engine/evidence/sessions.jsonl",
            "sealed/ledger.json",
            "sealed/policy/episode.py",
        ):
            newfile(self.run_dir / path, b"{}")
        policy = dump(study.tree(dest / "policy"))
        newfile(dest / "policy.json", policy)
        for tasks in (["BinFill"], sorted(study.TASKS)):
            freeze = dump(
                dict(
                    tasks=tasks,
                    configuration=digest(b"{}"),
                    sessions=digest(b"{}"),
                    revision=digest(policy),
                    ledger=digest(b"{}"),
                )
            )
            (dest / "freeze.json").write_bytes(freeze)
            (self.run_dir / "FROZEN").write_text(digest(freeze))
            with contextlib.redirect_stdout(io.StringIO()) as output:
                candidate.test(self.run_dir, Namespace(run=False))
            self.assertIn(f" {50 * len(tasks)} cases", output.getvalue())
        service = training.Service.__new__(training.Service)
        service.run = self.run_dir
        service.failed = False
        with self.assertRaisesRegex(ValueError, "training closed"):
            service.command(dict(op="reset", task="BinFill"))
        (dest / "policy/episode.py").unlink()
        (dest / "policy/episode.py").write_text("changed")
        with self.assertRaisesRegex(ValueError, "changed candidate"):
            candidate.verify(self.run_dir)


if __name__ == "__main__":
    unittest.main()
