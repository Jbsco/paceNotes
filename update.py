"""Looks for a newer version of this install and applies one: a checkout from its origin, a package by its restart."""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

FULL_COMMIT = re.compile(r"[0-9a-f]{40}")
PACKAGE_NAME = re.compile(r"[a-z0-9][a-z0-9@._+-]{0,63}")
AUR_INFO = "https://aur.archlinux.org/rpc/v5/info?arg[]=%s"
RESTART_S = 2.0


class Refused(Exception):
    def __init__(self, error, fix, status=409):
        super().__init__(error)
        self.error, self.fix, self.status = error, fix, status


def git(here, *args, remote=False):
    """Runs git in a checkout. A call that reaches a remote never prompts and gives up on a host that does not answer."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if remote:
        env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o ConnectTimeout=15")
    return subprocess.run(["git", "-C", here] + list(args), capture_output=True, text=True, timeout=120, env=env)


def last_line(text, otherwise):
    return ((text or "").strip().splitlines() or [otherwise])[-1][:300]


def source(here):
    """How this install got here: checkout, or aur with its package name from a SOURCE file, or nothing known."""
    if os.path.exists(os.path.join(here, ".git")):
        return "checkout", ""
    try:
        with open(os.path.join(here, "SOURCE"), encoding="utf-8") as fh:
            words = fh.read(200).split()
    except OSError:
        return "", ""
    if len(words) == 2 and words[0] == "aur" and PACKAGE_NAME.fullmatch(words[1]):
        return "aur", words[1]
    return "", ""


def installed_version(here):
    try:
        with open(os.path.join(here, "VERSION"), encoding="utf-8") as fh:
            return fh.read(40).strip()
    except OSError:
        return ""


def numbers(version):
    """Version text such as v0.1.10 or 0.1.10-1 as a tuple of its three numbers, or None."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(-\d+)?", version or "")
    return tuple(int(part) for part in found.groups()[:3]) if found else None


def fetch_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "pace-notes"})
    with urllib.request.urlopen(request, timeout=20) as answer:
        return json.loads(answer.read(200000).decode("utf-8"))


def restart_in_place():
    """Runs this service again in place after a short wait: same process id, same arguments."""
    def run():
        time.sleep(RESTART_S)
        sys.stdout.flush()
        sys.stderr.flush()
        os.execv(sys.executable, getattr(sys, "orig_argv", None) or [sys.executable] + sys.argv)
    threading.Thread(target=run, daemon=True).start()


class Updater:
    """Knows whether a newer version waits, and applies it where this install allows."""

    def __init__(self, here, version, busy=lambda: False, changed=lambda: None, fetch=fetch_json, restart=restart_in_place):
        self.here, self.version, self.busy, self.changed, self.fetch, self.restart = here, version, busy, changed, fetch, restart
        self.kind, self.name = source(here)
        self.found = {"to": "", "commit": "", "behind": 0, "blocked": "", "error": "", "command": "", "checked": None}
        self.lock, self.applying, self.restarting = threading.Lock(), threading.Lock(), False

    def check(self):
        """Asks the origin or the AUR once and records what it found."""
        found = {"to": "", "commit": "", "behind": 0, "blocked": "", "error": "", "command": "", "checked": time.time()}
        try:
            if self.kind == "checkout":
                self.check_checkout(found)
            elif self.kind == "aur":
                self.check_aur(found)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            found["error"] = "%s: %s" % (type(error).__name__, error)
        with self.lock:
            moved = any(self.found[key] != found[key] for key in ("to", "commit", "blocked", "command"))
            self.found = found
        if moved:
            self.changed()
        return found

    def check_checkout(self, found):
        fetched = git(self.here, "fetch", "--quiet", "origin", "main", remote=True)
        if fetched.returncode:
            found["error"] = last_line(fetched.stderr, "git fetch failed")
            return
        head = git(self.here, "rev-parse", "HEAD").stdout.strip()
        main = git(self.here, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main").stdout.strip()
        behind = int(git(self.here, "rev-list", "--count", "%s..%s" % (head, main)).stdout.strip() or 0) if main else 0
        if not behind:
            return
        found.update(commit=main, behind=behind, command="git pull --ff-only",
                     to=git(self.here, "log", "-1", "--format=%h of %cd", "--date=format:%d %b", main).stdout.strip())
        branch = git(self.here, "symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip()
        if branch != "main":
            found["blocked"] = "this checkout is on %s, not main" % (branch or "a detached commit")
        elif git(self.here, "merge-base", "--is-ancestor", head, main).returncode:
            found["blocked"] = "this checkout has commits that are not on origin/main"
        elif git(self.here, "status", "--porcelain", "--untracked-files=no").stdout.strip():
            found["blocked"] = "this checkout has changes that are not committed"

    def check_aur(self, found):
        answer = self.fetch(AUR_INFO % self.name)
        results = answer.get("results") if isinstance(answer, dict) else None
        offered = str(results[0].get("Version", "")) if isinstance(results, list) and results and isinstance(results[0], dict) else ""
        new, old = numbers(offered), numbers(self.version)
        if new and old and new > old:
            helper = next((name for name in ("paru", "yay") if shutil.which(name)), "")
            found.update(to="v%d.%d.%d" % new, command="%s -S %s" % (helper, self.name) if helper else
                         "git clone https://aur.archlinux.org/%s.git && cd %s && makepkg -si" % (self.name, self.name))

    def view(self):
        """What the page shows: an offer, or nothing while a game runs or nothing is newer."""
        with self.lock:
            found = dict(self.found)
        offer = bool(found["to"]) and not self.busy() and not self.restarting
        return {"kind": self.kind, "to": found["to"] if offer else "", "commit": found["commit"] if offer else "",
                "behind": found["behind"] if offer else 0, "blocked": found["blocked"] if offer else "",
                "command": found["command"] if offer else "", "restarting": self.restarting, "error": found["error"],
                "checked": found["checked"]}

    def apply(self, body):
        """Moves a checkout to the origin/main commit the page offered, checks that it compiles, and restarts."""
        commit = str(body.get("commit", "")) if isinstance(body, dict) else ""
        if not FULL_COMMIT.fullmatch(commit):
            raise Refused("an update names the full commit the page offered", "reload the page and click Update again", 400)
        if self.kind != "checkout":
            raise Refused("this install is not a checkout", "update its package, and the panel restarts by itself")
        if self.busy():
            raise Refused("a game is running", "update after the game closes")
        if not self.applying.acquire(blocking=False):
            raise Refused("an update is already running", "wait for the panel to restart")
        try:
            found = self.check()
            if found["error"]:
                raise Refused("origin did not answer: " + found["error"], "try again when the network is back", 502)
            if found["commit"] != commit:
                raise Refused("origin/main moved since the page offered that update", "reload the page")
            if found["blocked"]:
                raise Refused("cannot update: " + found["blocked"], "run %s in the checkout by hand" % found["command"])
            old = git(self.here, "rev-parse", "HEAD").stdout.strip()
            moved = git(self.here, "merge", "--ff-only", "--quiet", commit)
            if moved.returncode:
                raise Refused("git merge --ff-only failed: " + last_line(moved.stderr, ""), "update the checkout by hand", 500)
            sources = sorted(name for name in os.listdir(self.here) if name.endswith(".py")) + ["pace-notes"]
            try:
                compiled = subprocess.run([sys.executable, "-c", "import sys\nfor f in sys.argv[1:]:\n    compile(open(f).read(), f, 'exec')"]
                                          + sources, cwd=self.here, capture_output=True, text=True, timeout=60)
                why = last_line(compiled.stderr, "") if compiled.returncode else ""
            except (OSError, subprocess.SubprocessError) as error:
                why = "%s: %s" % (type(error).__name__, error)
            if why:
                git(self.here, "reset", "--keep", "--quiet", old)
                raise Refused("the new code does not compile, so the checkout is back where it was: " + why,
                              "nothing restarted; report it", 500)
            if shutil.which("zig") and git(self.here, "diff", "--quiet", old, commit, "--", "bridge").returncode:
                try:
                    built = subprocess.run(["bash", os.path.join(self.here, "bridge", "build.sh")], capture_output=True, text=True, timeout=300)
                    if built.returncode:
                        print("update: bridge did not build: " + last_line(built.stderr, ""), file=sys.stderr)
                except (OSError, subprocess.SubprocessError) as error:
                    print("update: bridge did not build: %s" % error, file=sys.stderr)
            offered = found["to"]
            with self.lock:
                self.found = dict(self.found, to="", commit="", behind=0, blocked="", command="")
            self.restarting = True
        finally:
            self.applying.release()
        self.changed()
        self.restart()
        return {"to": offered, "restart_in": RESTART_S}

    def settle(self):
        """Restarts a packaged install whose files were replaced, once no game runs."""
        if self.kind == "checkout" or self.restarting or not self.version:
            return False
        now = installed_version(self.here)
        if not now or now == self.version or self.busy():
            return False
        self.restarting = True
        self.changed()
        self.restart()
        return True

    def run(self, hours, pause=time.sleep):
        """Checks every so many hours, 0 for never, and settles every half minute."""
        pause(20)
        last = None
        while True:
            try:
                every = hours() * 3600
                if every > 0 and (last is None or time.time() - last >= every):
                    last = time.time()
                    self.check()
                self.settle()
            except Exception as error:
                with self.lock:
                    self.found = dict(self.found, error="%s: %s" % (type(error).__name__, error))
                print("update: %s: %s" % (type(error).__name__, error), file=sys.stderr)
            pause(30)
