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
