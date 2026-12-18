import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import update  # noqa: E402

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main"]


def git(folder, *args):
    return subprocess.run(GIT + ["-C", folder] + list(args), check=True, capture_output=True, text=True).stdout.strip()


def write(folder, name, text):
    with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
        fh.write(text)


class Sources(unittest.TestCase):
    def test_install_source_and_version_numbers(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(update.source(folder), ("", ""))
            write(folder, "SOURCE", "aur pace-notes-bin\n")
            self.assertEqual(update.source(folder), ("aur", "pace-notes-bin"))
            write(folder, "SOURCE", "aur bad name; rm\n")
            self.assertEqual(update.source(folder), ("", ""))
            os.mkdir(os.path.join(folder, ".git"))
            self.assertEqual(update.source(folder), ("checkout", ""))
        self.assertEqual(update.numbers("v0.1.10"), (0, 1, 10))
        self.assertEqual(update.numbers("0.2.0-3"), (0, 2, 0))
        self.assertIsNone(update.numbers("3f2a91c"))
        self.assertGreater(update.numbers("0.1.10-1"), update.numbers("v0.1.9"))


class Packages(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        write(self.folder.name, "SOURCE", "aur pace-notes-bin\n")
        write(self.folder.name, "VERSION", "v0.1.4\n")
        self.answer, self.busy, self.restarts, self.asked = {"results": [{"Version": "0.1.5-1"}]}, False, [], []

        def fetch(url):
            self.asked.append(url)
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

        self.updater = update.Updater(self.folder.name, "v0.1.4", busy=lambda: self.busy, fetch=fetch,
                                      restart=lambda: self.restarts.append(1))

    def test_newer_package_is_offered_with_its_command(self):
        self.updater.check()
        view = self.updater.view()
        self.assertEqual((view["kind"], view["to"]), ("aur", "v0.1.5"))
        self.assertIn("pace-notes-bin", view["command"])
        self.assertEqual(self.asked, ["https://aur.archlinux.org/rpc/v5/info?arg[]=pace-notes-bin"])
        self.busy = True
        self.assertEqual(self.updater.view()["to"], "")

    def test_same_older_or_odd_answers_offer_nothing(self):
        for answer in ({"results": [{"Version": "0.1.4-2"}]}, {"results": [{"Version": "0.1.3-1"}]}, {"results": []},
                       {"results": [{"Version": "soon"}]}, ["odd"], OSError("no network"), ValueError("not json")):
            self.answer = answer
            self.updater.check()
            self.assertEqual(self.updater.view()["to"], "", answer)
        self.assertIn("ValueError", self.updater.view()["error"])

    def test_package_update_is_not_applied_from_the_page(self):
        with self.assertRaises(update.Refused):
            self.updater.apply({"commit": "0" * 40})

    def test_replaced_files_restart_the_service_once_no_game_runs(self):
        self.assertFalse(self.updater.settle())
        write(self.folder.name, "VERSION", "v0.1.5\n")
        self.busy = True
        self.assertFalse(self.updater.settle())
        self.busy = False
        self.assertTrue(self.updater.settle())
        self.assertFalse(self.updater.settle())
        self.assertEqual(self.restarts, [1])
        self.assertTrue(self.updater.view()["restarting"])


@unittest.skipUnless(shutil.which("git"), "needs git")
class Checkouts(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.origin, self.here = os.path.join(self.folder.name, "origin"), os.path.join(self.folder.name, "here")
        os.mkdir(self.origin)
        git(self.origin, "init", "-q")
        write(self.origin, "pace_notes.py", "VALUE = 1\n")
        write(self.origin, "pace-notes", "VALUE = 1\n")
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-q", "-m", "first")
        subprocess.run(GIT + ["clone", "-q", self.origin, self.here], check=True, capture_output=True)
        self.busy, self.restarts, self.changes = False, [], []
        self.updater = update.Updater(self.here, "", busy=lambda: self.busy, changed=lambda: self.changes.append(1),
                                      restart=lambda: self.restarts.append(1))

    def publish(self, text="VALUE = 2\n"):
        write(self.origin, "pace_notes.py", text)
        git(self.origin, "commit", "-q", "-am", "next")
        return git(self.origin, "rev-parse", "HEAD")

    def test_nothing_newer_offers_nothing(self):
        self.assertEqual(self.updater.check()["behind"], 0)
        self.assertEqual(self.updater.view()["to"], "")
        self.assertEqual(self.changes, [])

    def test_newer_commit_is_offered_and_applied(self):
        commit = self.publish()
        view = (self.updater.check(), self.updater.view())[1]
        self.assertEqual((view["kind"], view["commit"], view["behind"], view["blocked"]), ("checkout", commit, 1, ""))
        self.assertEqual(self.changes, [1])
        done = self.updater.apply({"commit": commit})
        self.assertEqual(git(self.here, "rev-parse", "HEAD"), commit)
        self.assertEqual((self.restarts, done["to"]), ([1], view["to"]))
        self.assertEqual(self.updater.view()["to"], "")
        self.assertTrue(self.updater.view()["restarting"])

    def refused(self, commit, part):
        with self.assertRaises(update.Refused) as caught:
            self.updater.apply({"commit": commit})
        self.assertIn(part, caught.exception.error)
        self.assertEqual(self.restarts, [])

    def test_update_is_refused_for_a_wrong_commit_or_a_running_game(self):
        first = git(self.here, "rev-parse", "HEAD")
        commit = self.publish()
        self.updater.check()
        self.refused("main", "full commit")
        self.refused(first, "moved")
        self.busy = True
        self.refused(commit, "game")
        self.assertEqual(git(self.here, "rev-parse", "HEAD"), first)

    def test_checkout_that_cannot_move_forward_is_blocked(self):
        commit = self.publish()
        write(self.here, "pace-notes", "VALUE = 3\n")
        self.assertIn("not committed", self.updater.check()["blocked"])
        self.refused(commit, "not committed")
        git(self.here, "commit", "-q", "-am", "local")
        self.assertIn("not on origin/main", self.updater.check()["blocked"])
        git(self.here, "checkout", "-q", "-b", "side")
        self.assertIn("on side", self.updater.check()["blocked"])

    def test_code_that_does_not_compile_is_taken_back(self):
        first = git(self.here, "rev-parse", "HEAD")
        commit = self.publish("def broken(:\n")
        self.updater.check()
        self.refused(commit, "does not compile")
        self.assertEqual(git(self.here, "rev-parse", "HEAD"), first)

    def test_compile_check_that_runs_out_of_time_takes_the_move_back(self):
        first = git(self.here, "rev-parse", "HEAD")
        commit = self.publish()
        self.updater.check()
        real = subprocess.run

        def slow(args, **options):
            if args and args[0] == sys.executable:
                raise subprocess.TimeoutExpired(args, 60)
            return real(args, **options)

        with mock.patch.object(update.subprocess, "run", slow):
            self.refused(commit, "TimeoutExpired")
        self.assertEqual(git(self.here, "rev-parse", "HEAD"), first)

    def test_checks_go_on_after_an_unexpected_error(self):
        calls, pauses = [], []

        def check():
            calls.append(1)
            raise RuntimeError("cut short")

        def pause(seconds):
            pauses.append(seconds)
            if len(pauses) > 3:
                raise StopIteration

        self.updater.check = check
        with self.assertRaises(StopIteration):
            self.updater.run(lambda: 1e-12, pause)
        self.assertGreaterEqual(len(calls), 2)
        self.assertIn("RuntimeError: cut short", self.updater.view()["error"])

    def test_origin_that_does_not_answer_is_an_error(self):
        git(self.here, "remote", "set-url", "origin", os.path.join(self.folder.name, "gone"))
        found = self.updater.check()
        self.assertTrue(found["error"])
        self.assertEqual(self.updater.view()["to"], "")


if __name__ == "__main__":
    unittest.main()
