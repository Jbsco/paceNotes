import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import pace_notes  # noqa: E402


def text(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def listed(name):
    return re.search(r"^%s=\(([^)]*)\)$" % name, text("packaging", "files.sh"), re.M).group(1).split()


class Lists(unittest.TestCase):
    def test_release_has_every_program_and_page_file(self):
        self.assertEqual(sorted(listed("programs")), sorted(name for name in os.listdir(ROOT) if name.endswith(".py")))
        self.assertEqual(sorted(listed("page")), sorted(name for name, _ in pace_notes.STATIC.values()))
        for path in listed("programs") + listed("page") + listed("beside") + listed("documents"):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, path)), path)

    def test_unit_and_package_agree_on_paths(self):
        build, unit = text("packaging", "aur", "PKGBUILD"), text("packaging", "pace-notes.service")
        self.assertIn("ExecStart=/usr/bin/python3 /usr/lib/pace-notes/pace_notes.py\n", unit)
        self.assertIn('"${pkgdir}/usr/lib/pace-notes"', build)
        self.assertIn("/usr/lib/pace-notes/pace-notes", build)
        name = re.search(r"^pkgname=(\S+)$", build, re.M).group(1)
        self.assertIn("install=%s.install" % name, build)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "packaging", "aur", name + ".install")))
        self.assertIn("pace-notes-v${pkgver}.tar.gz", build)
        self.assertIn("""printf 'aur %s\\n' "${pkgname}" > "${pkgdir}/usr/lib/pace-notes/SOURCE\"""", build)


@unittest.skipUnless(shutil.which("git"), "needs git")
class Versions(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        os.makedirs(os.path.join(self.folder.name, "packaging"))
        shutil.copy(os.path.join(ROOT, "packaging", "next-version.sh"), os.path.join(self.folder.name, "packaging"))
        self.git("init", "-q")
        self.git("-c", "user.name=t", "-c", "user.email=t", "-c", "commit.gpgsign=false", "commit", "-q",
                 "--allow-empty", "-m", "root")

    def git(self, *args):
        subprocess.run(["git", "-C", self.folder.name] + list(args), check=True, capture_output=True)

    def next(self, *line):
        done = subprocess.run(["bash", os.path.join(self.folder.name, "packaging", "next-version.sh")] + list(line),
                              capture_output=True, text=True)
        return done.stdout.strip() if done.returncode == 0 else done.returncode

    def test_versions_follow_the_highest_tag_or_a_named_line(self):
        self.assertEqual(self.next(), "v0.1.0")
        self.assertEqual(self.next("1.0"), "v1.0.0")
        for tag in ("v0.1.0", "v0.1.9", "v0.1.10", "nightly", "v0.3"):
            self.git("tag", tag)
        self.assertEqual(self.next(), "v0.1.11")
        self.assertEqual(self.next("0.1"), "v0.1.11")
        self.assertEqual(self.next("0.2"), "v0.2.0")
        self.git("tag", "v0.2.0")
        self.assertEqual(self.next(), "v0.2.1")
        self.assertEqual(self.next("0.1"), "v0.1.11")
        self.assertEqual(self.next("10.1"), "v10.1.0")
        self.assertEqual(self.next("two"), 2)
        self.assertEqual(self.next("0.2.1"), 2)


@unittest.skipUnless(shutil.which("zig") and shutil.which("git") and os.path.exists(os.path.join(ROOT, ".git")),
                     "needs zig and a git checkout")
class Tarball(unittest.TestCase):
    def test_release_script_builds_what_the_package_installs(self):
        with tempfile.TemporaryDirectory() as out:
            done = subprocess.run(["bash", os.path.join(ROOT, "packaging", "release.sh"), out],
                                  capture_output=True, text=True, timeout=180)
            self.assertEqual(done.returncode, 0, done.stderr)
            tarball = done.stdout.strip().splitlines()[-1]
            top = os.path.basename(tarball)[:-len(".tar.gz")]
            with tarfile.open(tarball) as tar:
                names = {member.name for member in tar.getmembers() if member.isfile()}
                version = tar.extractfile(top + "/lib/pace-notes/VERSION").read().decode().strip()
                program = tar.extractfile(top + "/lib/pace-notes/bridge/build/pace-notes-bridge.exe").read(2)
            lib = [os.path.basename(path) for path in listed("programs") + listed("page") + listed("beside")]
            want = {"lib/pace-notes/" + name for name in lib + ["pace-notes", "VERSION", "bridge/build/pace-notes-bridge.exe"]}
            want |= {"share/systemd/pace-notes.service", "share/licenses/LICENSE"}
            want |= {"share/doc/" + os.path.basename(path) for path in listed("documents")}
            self.assertEqual(names, {top + "/" + name for name in want})
            self.assertEqual(top, "pace-notes-" + version)
            self.assertEqual(program, b"MZ")
            with open(tarball, "rb") as fh:
                digest = hashlib.sha256(fh.read()).hexdigest()
            with open(tarball + ".sha256", encoding="utf-8") as fh:
                self.assertEqual(fh.read().split(), [digest, os.path.basename(tarball)])


if __name__ == "__main__":
    unittest.main()
