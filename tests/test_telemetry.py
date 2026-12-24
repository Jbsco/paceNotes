import contextlib
import io
import json
import os
import socket
import struct
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pace_notes  # noqa: E402
import recorder  # noqa: E402
import telemetry  # noqa: E402


class Captures(unittest.TestCase):
    def test_round_trip_with_pruning(self):
        with tempfile.TemporaryDirectory() as folder:
            capture = telemetry.Capture(folder, "acr", keep_mb=0.0001, idle_s=5.0)
            capture.write(1000.0, b"first")
            capture.write(1000.5, os.urandom(4000))
            capture.rest(1002.0)
            self.assertIsNotNone(capture.file, "a file stays open while traffic is recent")
            path = capture.path
            capture.rest(1006.0)
            self.assertIsNone(capture.file)
            self.assertEqual(os.listdir(folder), [], "files above the size kept are removed, oldest first")
            capture = telemetry.Capture(folder, "acr", keep_mb=10, idle_s=5.0)
            capture.write(2000.0, b"first")
            capture.write(2000.5, b"second")
            capture.rest(2010.0)
            self.assertNotEqual(capture.path, path)
            self.assertEqual(list(telemetry.read_capture(capture.path)), [(2000.0, b"first"), (2000.5, b"second")])
            with open(os.path.join(folder, "other.gz"), "wb") as fh:
                fh.write(b"not a capture")
            with self.assertRaises((ValueError, OSError)):
                list(telemetry.read_capture(os.path.join(folder, "other.gz")))


    def test_trim_keeps_named_files(self):
        with tempfile.TemporaryDirectory() as folder:
            names = ["acr-2026120%d-200000.pncap.gz" % n for n in (1, 2, 3)]
            for n, name in enumerate(names):
                with open(os.path.join(folder, name), "wb") as fh:
                    fh.truncate(6 * 1000 * 1000)
                os.utime(os.path.join(folder, name), (1797000000 + n, 1797000000 + n))
            telemetry.trim(folder, 10, [os.path.join(folder, names[0])])
            self.assertEqual(os.listdir(folder), [names[0]], "the others go oldest first, and a file still being written stays")


    def test_trim_by_age_spares_pinned_files(self):
        with tempfile.TemporaryDirectory() as folder:
            names = ["acr-2026110%d-200000.pncap.gz" % n for n in (1, 2, 3)]
            for n, name in enumerate(names):
                open(os.path.join(folder, name), "wb").close()
                os.utime(os.path.join(folder, name), (1797000000 + n * 40 * 86400,) * 2)
            telemetry.trim(folder, 2000, days=30, pinned={names[0]}, now=1797000000 + 81 * 86400)
            self.assertEqual(sorted(os.listdir(folder)), [names[0], names[2]], "past 30 days goes, unless pinned")


class Listeners(unittest.TestCase):
    def test_counts_and_keeps(self):
        with tempfile.TemporaryDirectory() as folder:
            listener = telemetry.Listener("dr2", 0, telemetry.Capture(folder, "dr2"))
            self.assertIsNone(listener.fault)
            listener.start()
            sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            for n in range(5):
                sender.sendto(bytes([n]) * 8, ("127.0.0.1", listener.port))
            sender.close()
            deadline = time.time() + 3
            while listener.packets < 5 and time.time() < deadline:
                time.sleep(0.02)
            stats = listener.stats(time.time())
            self.assertEqual((stats["packets"], stats["bytes"]), (5, 40))
            self.assertTrue(stats["capture"].startswith("dr2-"))
            listener.capture.rest(time.time() + 60)
            listener.fault = "stopped by the test"
            listener.sock.close()
            kept = [data for _, data in telemetry.read_capture(listener.capture.path)]
            self.assertEqual(kept, [bytes([n]) * 8 for n in range(5)])

    def test_fault_in_capture_keeps_listening(self):
        class Full:
            path = None

            def write(self, now, data):
                raise OSError(28, "No space left on device")

            def rest(self, now):
                raise OSError(28, "No space left on device")

        heard = []
        listener = telemetry.Listener("acr", 0, Full(), heard=lambda game, now, data: heard.append(data))
        listener.start()
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        with contextlib.redirect_stderr(io.StringIO()) as said:
            for n in range(3):
                sender.sendto(bytes([n]) * 8, ("127.0.0.1", listener.port))
            deadline = time.time() + 3
            while len(heard) < 3 and time.time() < deadline:
                time.sleep(0.02)
            alive = listener.is_alive()
            listener.fault = "stopped by the test"
            listener.join(3)
        sender.close()
        self.assertEqual((len(heard), alive, listener.stats(time.time())["faults"] >= 3), (3, True, True))
        self.assertIn("No space left", said.getvalue())
        listener.sock.close()

    def test_fault_in_hearer_keeps_listening(self):
        def hearer(game, now, data):
            raise ValueError("no use for %r" % data[:1])

        listener = telemetry.Listener("acr", 0, heard=hearer)
        listener.start()
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        with contextlib.redirect_stderr(io.StringIO()) as said:
            for n in range(3):
                sender.sendto(bytes([n]) * 8, ("127.0.0.1", listener.port))
            deadline = time.time() + 3
            while listener.faults < 3 and time.time() < deadline:
                time.sleep(0.02)
            time.sleep(0.05)
        sender.close()
        self.assertEqual((listener.packets, listener.faults, listener.is_alive()), (3, 3, True))
        self.assertIn("ValueError", said.getvalue())
        listener.fault = "stopped by the test"
        listener.join(3)
        listener.sock.close()

    def test_port_in_use(self):
        first = telemetry.Listener("a", 0)
        second = telemetry.Listener("b", first.port)
        self.assertIn("port", second.fault)
        first.sock.close()
        second.sock.close()


class Child:
    def __init__(self, code=None):
        self.code, self.ended = code, False

    def poll(self):
        return self.code

    def terminate(self):
        self.ended, self.code = True, -15


class Bridges(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.exe = os.path.join(self.folder.name, "bridge.exe")
        open(self.exe, "wb").close()
        self.pid, self.spawned = None, []

        def spawn(command, **options):
            options["stdout"].close()
            self.spawned.append(command)
            return Child()

        ways = lambda pid, exe, args: [("one", ["one", exe] + args, {}), ("two", ["two", exe] + args, {})]
        self.bridge = telemetry.Bridge("acr", ["acr.exe"], self.exe, 20778, self.folder.name,
                                       find=lambda names: self.pid, commands=ways, spawn=spawn)

    def test_way_that_worked_starts_again(self):
        self.pid = 4242
        self.bridge.tick(100.0, None)
        self.bridge.tick(111.0, None)
        self.assertEqual(self.spawned[-1][0], "two")
        self.bridge.tick(113.0, 112.5)
        self.assertEqual(self.bridge.status, "running two")
        for at in (1013.0, 1915.0):
            self.bridge.child.code = 0
            self.bridge.tick(at, at - 900)
            self.assertEqual(self.spawned[-1][0], "two", "a bridge that left after a quiet time starts the same way")
            self.bridge.tick(at + 2, at + 1.5)
            self.assertEqual(self.bridge.status, "running two")

    def test_waits_then_tries_each_way(self):
        self.bridge.tick(100.0, None)
        self.assertEqual((self.spawned, self.bridge.status), ([], "waiting for the game"))
        self.pid = 4242
        self.bridge.tick(102.0, None)
        self.assertEqual(self.spawned[-1][0], "one")
        self.bridge.tick(106.0, None)
        self.assertEqual(len(self.spawned), 1, "a start gets its waiting time")
        first = self.bridge.child
        self.bridge.tick(113.0, None)
        self.assertTrue(first.ended)
        self.assertEqual(self.spawned[-1][0], "two")
        self.bridge.tick(115.0, 114.5)
        self.assertEqual(self.bridge.status, "running two")
        second = self.bridge.child
        self.pid = None
        self.bridge.tick(120.0, 119.0)
        self.assertTrue(second.ended)
        self.assertEqual(self.bridge.status, "waiting for the game")
        self.pid = 4343
        self.bridge.tick(130.0, None)
        self.assertEqual(self.spawned[-1][0], "two", "the way that worked is tried first next time")

    def test_gives_up_then_rests(self):
        self.pid = 1
        for now in (0.0, 11.0, 22.0):
            self.bridge.tick(now, None)
        self.assertIn("could not reach", self.bridge.status)
        self.bridge.tick(30.0, None)
        self.assertEqual(len(self.spawned), 2, "no new start while it rests")
        self.bridge.tick(90.0, None)
        self.assertEqual(len(self.spawned), 3)

    def test_program_not_built(self):
        os.remove(self.exe)
        self.pid = 1
        self.bridge.tick(0.0, None)
        self.assertEqual((self.bridge.status, self.spawned), ("bridge program is not built", []))

    def test_commands_reuse_the_game(self):
        links = {"/proc/7/exe": "/lib/proton/files/bin/wine64-preloader", "/proc/7/ns/mnt": "mnt:[1]",
                 "/proc/self/ns/mnt": "mnt:[2]"}
        env = {"WINEPREFIX": "/prefix", "STEAM_COMPAT_DATA_PATH": "/data", "WINESERVERSOCKET": "37",
               "WINEPRELOADRESERVE": "140000000-14c21d000", "WINELOADERNOEXEC": "1"}
        ways = telemetry.bridge_commands(7, "/b/bridge.exe", ["127.0.0.1", "20778"], environ=lambda pid: env,
                                         readlink=links.__getitem__,
                                         exists=lambda path: path in ("/lib/proton/files/bin/wine64", "/lib/proton/proton"))
        self.assertEqual([way[0] for way in ways], ["inside the game's container", "with the game's Wine"],
                         "every way starts the game's own Wine program, and none starts its launcher")
        self.assertEqual(ways[0][1][:7], ["nsenter", "-t", "7", "-U", "-m", "--preserve-credentials", "--"])
        self.assertEqual(ways[1][1], ["/lib/proton/files/bin/wine64", "/b/bridge.exe", "127.0.0.1", "20778"])
        self.assertEqual(ways[1][2], {"WINEPREFIX": "/prefix", "STEAM_COMPAT_DATA_PATH": "/data"},
                         "a child's own server connection and load settings are not passed on")


class UdpRuns(unittest.TestCase):
    def test_stage_of_a_game_that_sends_udp_becomes_a_run(self):
        config = pace_notes.load_config(os.devnull + ".none")
        tel = telemetry.Telemetry(config, None, os.devnull)
        self.addCleanup(lambda: [listener.sock.close() for listener in tel.listeners.values() if getattr(listener, "sock", None)])
        got = []
        tel.sink = lambda game, run: got.append((game, run))

        def packet(clock, metres, **more):
            f = [0.0] * 66
            f[1], f[2], f[7], f[29], f[33], f[37], f[60], f[61], f[63], f[64], f[65] = clock, metres, 20.0, 0.7, 3.0, 500.0, 1.0, 2000.0, 733.0, 83.8, 4.0
            for index, value in more.items():
                f[int(index[1:])] = value
            return struct.pack("<66f", *f)

        now = 5000.0
        tel.heard("dr2", now, packet(0.0, 0.0, f7=0.0))
        for step in range(1, 2001):
            tel.heard("dr2", now + step * 0.02, packet(step * 0.02, step * 0.4))
        self.assertEqual(got, [])
        tel.heard("dr2", now + 40.04, packet(0.0, 800.4, f59=1.0, f62=40.0312))
        tel.heard("dr2", now + 40.06, packet(0.0, 800.8, f59=1.0, f62=40.0312))
        self.assertEqual(len(got), 1)
        game, run = got[0]
        self.assertEqual((game, run["finished"], run["time_ms"], run["penalty_ms"]), ("dr2", True, 40031, 0))
        self.assertEqual(run["signature"]["gears"], 4)
        self.assertGreater(len(run["trace"]), 150)


class Quiet(unittest.TestCase):
    def test_open_run_ends_when_its_game_stops_sending(self):
        config = pace_notes.load_config(os.devnull + ".none")
        tel = telemetry.Telemetry(config, None, os.devnull)
        self.addCleanup(lambda: [listener.sock.close() for listener in tel.listeners.values()])
        got = []
        tel.sink = lambda game, run: got.append((game, run))
        follower, listener = tel.followers["dr2"], tel.listeners["dr2"]
        follower.feed(1000.0, {"stage_time": 0.0, "distance": 0.0, "length": 3000.0, "finished_s": None, "speed_kmh": 0.0, "rpm": 900,
                               "throttle": 0.0, "brake": 0.0, "steer": 0.0, "gear": "1", "position": (0.0, 0.0, 0.0),
                               "max_rpm": 7000.0, "idle_rpm": 800.0, "gears": 4, "laps": 1})
        listener.last = 1000.0
        running = lambda names: 4242
        closed = lambda names: None
        self.assertIsNone(tel.quiet("dr2", 1010.0, closed), "a short silence keeps the run")
        self.assertIsNone(tel.quiet("dr2", 1100.0, running), "a running game keeps its run for 10 min")
        self.assertIsNone(tel.quiet("dr2", 1102.0, closed), "the game is looked for at most once in 5 s")
        self.assertEqual(tel.quiet("dr2", 1106.0, closed)["finished"], False)
        self.assertEqual(len(got), 1)
        self.assertIsNone(follower.run)
        self.assertIsNone(tel.quiet("dr2", 1200.0, closed))


class SharedCopies(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.home, self.system = os.path.join(self.folder.name, "home"), os.path.join(self.folder.name, "usr")
        self.state = os.path.join(self.home, "state")
        os.makedirs(self.state)
        os.makedirs(self.system)

    def program(self, folder, content=b"MZ one"):
        path = os.path.join(folder, "bridge.exe")
        with open(path, "wb") as fh:
            fh.write(content)
        return path

    def test_program_in_home_is_used_where_it_is(self):
        exe = self.program(self.home)
        self.assertEqual(telemetry.shared_copy(exe, self.state, self.home), exe)
        self.assertFalse(os.path.exists(os.path.join(self.state, "bridge")))

    def test_program_outside_home_is_copied_into_state(self):
        exe = self.program(self.system)
        copy = telemetry.shared_copy(exe, self.state, self.home)
        self.assertEqual(copy, os.path.join(self.state, "bridge", "bridge.exe"))
        with open(copy, "rb") as fh:
            self.assertEqual(fh.read(), b"MZ one")

    def test_copy_follows_a_new_program(self):
        exe = self.program(self.system)
        copy = telemetry.shared_copy(exe, self.state, self.home)
        self.program(self.system, b"MZ two, longer")
        self.assertEqual(telemetry.shared_copy(exe, self.state, self.home), copy)
        with open(copy, "rb") as fh:
            self.assertEqual(fh.read(), b"MZ two, longer")

    @unittest.skipIf(os.geteuid() == 0, "root writes to any folder")
    def test_unchanged_program_is_not_copied_again(self):
        exe = self.program(self.system)
        copy = telemetry.shared_copy(exe, self.state, self.home)
        os.chmod(os.path.dirname(copy), 0o500)
        self.addCleanup(os.chmod, os.path.dirname(copy), 0o700)
        self.assertEqual(telemetry.shared_copy(exe, self.state, self.home), copy)

    def test_missing_program_keeps_its_path(self):
        missing = os.path.join(self.system, "none.exe")
        self.assertEqual(telemetry.shared_copy(missing, self.state, self.home), missing)
        self.assertEqual(telemetry.shared_copy(self.program(self.system), None, self.home), os.path.join(self.system, "bridge.exe"))

    @unittest.skipIf(os.geteuid() == 0, "root writes to any folder")
    def test_refused_copy_keeps_the_path(self):
        exe = self.program(self.system)
        os.chmod(self.state, 0o500)
        self.addCleanup(os.chmod, self.state, 0o700)
        self.assertEqual(telemetry.shared_copy(exe, self.state, self.home), exe)


class Replays(unittest.TestCase):
    def test_capture_read_back_leaves_the_live_sink_alone(self):
        with tempfile.TemporaryDirectory() as state:
            config = {"games": [{"id": "acr", "name": "A", "processes": [], "telemetry": {"kind": "ac-shm", "port": 0}}],
                      "telemetry": {"capture": False}}
            tel = telemetry.Telemetry(config, state, state)
            self.addCleanup(lambda: [listener.sock.close() for listener in tel.listeners.values()])
            live = []
            tel.sink = lambda game, run: live.append(run)
            capture = telemetry.Capture(os.path.join(state, "captures"), "acr")
            now, clock, packet = 1000.0, 0.0, 0
            for step in range(1300):
                now, packet = now + 0.05, packet + 1
                clock += 0.05 if step < 800 else 0.0
                physics = struct.pack("<ifffiiff", packet, 0.5, 0.0, 30.0, 4, 5200, 0.0, 90.0) + b"\0" * 64
                graphics = bytearray(400)
                struct.pack_into("<i", graphics, 0, packet)
                text = "%02d:%06.3f" % divmod(clock, 60) if clock else ""
                graphics[12:12 + 2 * len(text)] = text.encode("utf-16-le")
                struct.pack_into("<fff", graphics, 256, step * 1.25, 0.0, 0.0)
                static = bytearray(400)
                if step >= 100:
                    static[68:68 + 2 * len("Alpine A110")] = "Alpine A110".encode("utf-16-le")
                    static[134:134 + 2 * len("Wales Ospreys")] = "Wales Ospreys".encode("utf-16-le")
                pages = ((b"p", physics), (b"g", bytes(graphics))) + (((b"s", bytes(static)),) if step % 50 == 0 else ())
                for letter, body in pages:
                    capture.write(now, b"PNSM" + letter + b"\x01" + struct.pack("<HI", len(body), packet) + body)
            capture.rest(now + 60)
            name = os.listdir(os.path.join(state, "captures"))[0]
            ended = tel.replay("acr", name)
            self.assertEqual([(run["finished"], run["time_ms"], run["names"]) for run in ended],
                             [(True, 40000, ("Alpine A110", "Wales Ospreys"))])
            self.assertEqual(live, [], "a run read back never reaches the live sink by itself")
            self.assertIsNone(tel.replay("acr", "no-such-file.pncap.gz"))

    def test_aids_between_two_readings_ride_with_the_later_one(self):
        with tempfile.TemporaryDirectory() as state:
            config = {"games": [{"id": "acr", "name": "A", "processes": [], "telemetry": {"kind": "ac-shm", "port": 0}}],
                      "telemetry": {"capture": False}}
            tel = telemetry.Telemetry(config, state, state)
            self.addCleanup(lambda: [listener.sock.close() for listener in tel.listeners.values()])
            seen = []

            class Keeps:
                def feed(self, now, reading):
                    seen.append(sorted(reading["aids"]))

            def page(letter, body):
                return b"PNSM" + letter + b"\x01" + struct.pack("<HI", len(body), 1) + body

            def physics(traction, brakes):
                body = bytearray(300)
                struct.pack_into("<ifffiiff", body, 0, 1, 0.5, 0.0, 30.0, 4, 5200, 0.0, 90.0)
                struct.pack_into("<f", body, 204, traction)
                struct.pack_into("<f", body, 252, brakes)
                struct.pack_into("<i", body, 264, 1)
                return bytes(body)

            followers, pages = {"acr": Keeps()}, {}
            for acts in (((0.0, 0.0), (1.0, 0.0), (0.0, 0.0)), ((0.0, 1.0),)):
                for traction, brakes in acts:
                    tel.heard("acr", 10.0, page(b"p", physics(traction, brakes)), followers, pages)
                tel.heard("acr", 10.0, page(b"g", bytes(400)), followers, pages)
            self.assertEqual(seen, [["auto", "tcs"], ["abs", "auto"]])

    def test_share_of_a_stage_whose_length_is_known(self):
        with tempfile.TemporaryDirectory() as state:
            config = {"games": [{"id": "acr", "name": "A", "processes": [], "telemetry": {"kind": "ac-shm", "port": 0}}],
                      "telemetry": {"capture": False}}
            tel = telemetry.Telemetry(config, state, state)
            self.addCleanup(lambda: [listener.sock.close() for listener in tel.listeners.values()])
            asked, now = [], [100.0]
            tel.stage_metres = lambda game, place: asked.append((game, place)) or {"Wales Banc Gwyn": 1000.0}.get(place)
            physics = bytearray(300)
            struct.pack_into("<ifffiiff", physics, 0, 1, 0.5, 0.0, 30.0, 4, 5200, 0.0, 90.0)

            def page(letter, body):
                return b"PNSM" + letter + b"\x01" + struct.pack("<HI", len(body), 1) + body

            def at(clock, distance, packet, step=0.05):
                graphics = bytearray(400)
                struct.pack_into("<ii", graphics, 0, packet, 2)
                struct.pack_into("<i", graphics, 140, int(clock * 1000))
                struct.pack_into("<f", graphics, 156, distance)
                now[0] += step
                tel.heard("acr", now[0], page(b"p", bytes(physics)))
                tel.heard("acr", now[0], page(b"g", bytes(graphics)))
                return tel.shares["acr"]

            static = bytearray(400)
            static[134:134 + 30] = "Wales Banc Gwyn".encode("utf-16-le")
            tel.heard("acr", now[0], page(b"s", bytes(static)))
            self.assertIsNone(at(0.0, 6356.0, 1), "no run yet")
            at(0.05, 6356.0, 2)
            self.assertAlmostEqual(at(0.1, 6356.0, 3), 0.0)
            self.assertAlmostEqual(at(10.0, 6606.0, 4), 0.25)
            self.assertEqual(asked, [("acr", "Wales Banc Gwyn")], "asked once in a run")
            self.assertEqual(at(40.0, 7360.0, 5), 1.0, "past the end stays whole")
            at(40.0, 7360.0, 6, 1.0)
            at(40.0, 7360.0, 7, 1.0)
            self.assertIsNone(tel.followers["acr"].run)
            self.assertEqual(at(40.0, 7360.0, 8), 1.0, "a finished clock that stays up keeps its share")
            at(0.0, 6356.0, 9)
            self.assertIsNone(at(0.0, 6356.0, 10), "the next stage starts with none")
            tel.stage_metres = lambda game, place: None
            at(0.05, 6356.0, 11)
            self.assertIsNone(at(5.0, 6500.0, 12), "a stage with no length has no share")
            tel.stage_metres = lambda game, place: 1000.0
            tel.followers["acr"] = recorder.Follower()
            at(30.0, 6500.0, 13)
            self.assertIsNone(at(30.05, 6501.0, 14), "a run joined on the way has no share")

    def test_largest_jolt_between_two_readings_rides_with_the_later_one(self):
        with tempfile.TemporaryDirectory() as state:
            config = {"games": [{"id": "acr", "name": "A", "processes": [], "telemetry": {"kind": "ac-shm", "port": 0}}],
                      "telemetry": {"capture": False}}
            tel = telemetry.Telemetry(config, state, state)
            self.addCleanup(lambda: [listener.sock.close() for listener in tel.listeners.values()])
            seen = []

            class Keeps:
                def feed(self, now, reading):
                    seen.append(round(reading["jolt"], 1))

            def page(letter, body):
                return b"PNSM" + letter + b"\x01" + struct.pack("<HI", len(body), 1) + body

            def physics(g):
                body = bytearray(96)
                struct.pack_into("<ifffiiff", body, 0, 1, 0.5, 0.0, 30.0, 4, 5200, 0.0, 90.0)
                struct.pack_into("<fff", body, 44, 0.0, g * 0.6, g * 0.8)
                return bytes(body)

            followers, pages = {"acr": Keeps()}, {}
            for jolts in ((1.0, 39.0, 2.0), (1.5,)):
                for g in jolts:
                    tel.heard("acr", 10.0, page(b"p", physics(g)), followers, pages)
                tel.heard("acr", 10.0, page(b"g", bytes(400)), followers, pages)
            self.assertEqual(seen, [39.0, 1.5])


def reading(**values):
    found = {"speed_kmh": 88.26, "rpm": 5210.4, "throttle": 0.5004, "brake": 0.0, "gear": "3", "stage_time": 61.2345,
             "progress": 0.25004, "status": None, "max_rpm": 6500.2}
    found.update(values)
    return found


def events(data):
    """Each event of some stream bytes as (name, document)."""
    found = []
    for block in data.decode().split("\n\n"):
        lines = block.split("\n") if block else []
        if lines:
            name = lines[0][6:] if lines[0].startswith("event:") else ""
            found.append((name, json.loads(lines[-1][5:])))
    return found


class Feed(unittest.TestCase):
    def test_whole_reading_is_one_event_after_what_it_is_about(self):
        feed = telemetry.Feed()
        feed.began = 1000.0
        feed.put("dr2", 1000.25, reading())
        stream = telemetry.Stream(125)
        self.assertEqual(events(stream.take(feed.games["dr2"], 1000.25)), [
            ("meta", {"game": "dr2", "status": None, "max_rpm": 6500, "decoded": True}),
            ("", [250.0, 88.3, 5210, 0.5, 0.0, "3", 61.234, 0.25])])
        self.assertEqual(stream.take(feed.games["dr2"], 1000.26), b"", "nothing new sends nothing")
        feed.put("dr2", 1000.26, reading(stage_time=None, progress=None))
        self.assertEqual(events(stream.take(feed.games["dr2"], 1000.26)), [("", [260.0, 88.3, 5210, 0.5, 0.0, "3", None, None])])

    def test_clock_waits_for_next_fast_reading(self):
        feed, stream = telemetry.Feed(), telemetry.Stream(125)
        feed.began = 0.0
        feed.put("acr", 1.000, reading(), slow=False)
        self.assertEqual([name for name, _ in events(stream.take(feed.games["acr"], 1.000))], ["meta", ""])
        feed.put("acr", 1.004, reading(status="live", max_rpm=None), fast=False)
        self.assertEqual(events(stream.take(feed.games["acr"], 1.004)),
                         [("meta", {"game": "acr", "status": "live", "max_rpm": None, "decoded": True})])
        feed.put("acr", 1.010, reading(), slow=False)
        self.assertEqual(events(stream.take(feed.games["acr"], 1.010)),
                         [("clock", [1004.0, 61.234, 0.25]), ("", [1010.0, 88.3, 5210, 0.5, 0.0, "3"])])
        feed.put("acr", 1.054, reading(stage_time=61.284, status="live", max_rpm=None), fast=False)
        self.assertEqual(stream.take(feed.games["acr"], 1.060), b"")
        self.assertEqual(events(stream.take(feed.games["acr"], 1.075)), [("clock", [1054.0, 61.284, 0.25])],
                         "a clock reading goes alone once no fast one came for 20 ms")

    def test_rate_is_kept_under_a_faster_game(self):
        for rate, expected in ((125, 100), (60, 60), (30, 30), (10, 10)):
            feed, stream, sent = telemetry.Feed(), telemetry.Stream(rate), 0
            feed.began = 0.0
            for i in range(100):
                feed.put("dr2", 5.0 + i / 100.0, reading())
                sent += len([1 for name, _ in events(stream.take(dict(feed.games["dr2"]), 5.0 + i / 100.0)) if not name])
            self.assertEqual(sent, expected, rate)

    def test_reading_held_back_goes_out_when_none_newer_comes(self):
        feed, stream = telemetry.Feed(), telemetry.Stream(50)
        feed.began = 0.0
        feed.put("dr2", 2.000, reading())
        self.assertTrue(stream.take(feed.games["dr2"], 2.000))
        feed.put("dr2", 2.005, reading(gear="4"))
        self.assertEqual(stream.take(feed.games["dr2"], 2.005), b"")
        self.assertEqual(stream.take(feed.games["dr2"], 2.2), b"")
        self.assertEqual(events(stream.take(feed.games["dr2"], 2.26))[0][1][5], "4")

    def test_course_rows_go_out_as_they_are_added(self):
        feed, first = telemetry.Feed(), telemetry.Stream(250)
        feed.began = 0.0
        sent = []
        for i in range(30):
            feed.put("dr2", 1.0 + i * 0.01, reading(position=(100.0 + i, 7.0, 50.0), speed_kmh=60.0 + i))
            sent += [doc for name, doc in events(first.take(dict(feed.games["dr2"]), 1.0 + i * 0.01)) if name == "course"]
        self.assertEqual([(doc["run"], doc["from"], len(doc["rows"])) for doc in sent], [(1, 0, 1), (1, 1, 1), (1, 2, 1), (1, 3, 1), (1, 4, 1), (1, 5, 1)])
        self.assertEqual(sent[1]["rows"], [[105.0, 50.0, 65.0]], "a row each 5 m of x, z and km/h")
        self.assertEqual(sent[-1]["metres"], 25)
        late = telemetry.Stream(250)
        doc = [doc for name, doc in events(late.take(dict(feed.games["dr2"]), 1.3)) if name == "course"][0]
        self.assertEqual((doc["from"], len(doc["rows"])), (0, 6), "a stream opened later gets the whole course first")

    def test_course_starts_again_after_jump_or_restart(self):
        feed, stream = telemetry.Feed(), telemetry.Stream(250)
        feed.began = 0.0
        for at, x, clock in ((1.00, 0.0, 30.0), (1.01, 6.0, 30.1), (1.02, 300.0, 30.2), (1.03, 306.0, 30.3), (1.04, 311.0, 2.0)):
            feed.put("dr2", at, reading(position=(x, 0.0, 0.0), stage_time=clock))
        doc = [doc for name, doc in events(stream.take(dict(feed.games["dr2"]), 1.05)) if name == "course"][0]
        self.assertEqual((doc["run"], doc["rows"]), (3, [[311.0, 0.0, 88.3]]), "a 50 m jump, then a clock that steps back")

    def test_course_at_its_most_rows_keeps_its_later_half(self):
        feed = telemetry.Feed()
        feed.began = 0.0
        for i in range(telemetry.COURSE_ROWS + 1):
            feed.put("dr2", 1.0 + i * 0.001, reading(position=(i * 5.0 % 40.0 + i * 5.0, 0.0, 0.0)))
        course = feed.games["dr2"]["course"]
        self.assertEqual((course["run"], len(course["rows"])), (2, telemetry.COURSE_ROWS // 2 + 1))
        self.assertEqual(course["rows"][0][0], round((telemetry.COURSE_ROWS // 2) * 5.0 % 40.0 + (telemetry.COURSE_ROWS // 2) * 5.0, 1))

    def test_place_rides_with_readings_about_twenty_times_a_second(self):
        feed, stream = telemetry.Feed(), telemetry.Stream(250)
        feed.began = 0.0
        placed = 0
        for i in range(100):
            feed.put("dr2", 2.0 + i * 0.01, reading(position=(1.0 + i * 0.3, 0.0, 2.0)))
            placed += len([doc for name, doc in events(stream.take(dict(feed.games["dr2"]), 2.0 + i * 0.01)) if not name and len(doc) == 10])
        self.assertEqual(placed, 20)
        feed.put("acr", 5.0, reading(position=(4.0, 1.0, 9.0), status="live"), fast=False)
        found = events(telemetry.Stream(250).take(dict(feed.games["acr"]), 5.03))
        self.assertIn(("clock", [5000.0, 61.234, 0.25, 4.0, 9.0]), found, "a clock reading always has its place")

    def test_undecoded_data_says_so(self):
        feed, stream = telemetry.Feed(), telemetry.Stream(125)
        feed.put("acr", feed.began + 1.0, None)
        self.assertEqual(events(stream.take(feed.games["acr"], feed.began + 1.0)),
                         [("meta", {"game": "acr", "status": None, "max_rpm": None, "decoded": False})])

    def test_follow_ends_once_a_game_is_quiet(self):
        feed, now = telemetry.Feed(), [50.0]
        feed.began = 0.0
        self.assertEqual(events(b"".join(feed.follow("dr2", 125, clock=lambda: now[0]))), [("end", {})], "a game never heard")
        feed.put("dr2", 50.0, reading())
        following = feed.follow("dr2", 125, clock=lambda: now[0])
        self.assertEqual([name for name, _ in events(next(following))], ["meta", ""])
        feed.put("dr2", 50.01, reading())
        self.assertEqual([name for name, _ in events(next(following))], [""])
        now[0] = 53.5
        self.assertEqual(events(b"".join(following)), [("end", {})])
        self.assertEqual(feed.newest(), "dr2")

    def test_replay_feeds_no_live_values(self):
        config = {"games": [{"id": "dr2", "name": "D", "telemetry": {"kind": "udp", "port": 0}}], "telemetry": {}}
        tel = telemetry.Telemetry(config, None, ".")
        for listener in tel.listeners.values():
            self.addCleanup(listener.sock.close)
        packet = struct.pack("<66f", *[0.0] * 66)
        tel.heard("dr2", 10.0, packet, followers={"dr2": recorder.LapFollower()}, pages={})
        self.assertEqual(tel.feed.games, {})
        tel.heard("dr2", 10.0, packet)
        self.assertEqual(list(tel.feed.games), ["dr2"])


class PartConfig(unittest.TestCase):
    def test_telemetry_keys_merge_over_defaults(self):
        import json
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "config.json")
            with open(path, "w") as fh:
                json.dump({"telemetry": {"keep_mb": 500}}, fh)
            got = pace_notes.load_config(path)["telemetry"]
        self.assertEqual((got["keep_mb"], got["capture"]), (500, True), "one key set leaves capture on")


class Config(unittest.TestCase):
    def test_telemetry_values(self):
        import json
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "config.json")
            for games in ([{"id": "a", "name": "A", "telemetry": {"kind": "smoke", "port": 20777}}],
                          [{"id": "a", "name": "A", "telemetry": {"kind": "udp", "port": 80}}],
                          [{"id": "a", "name": "A", "telemetry": {"kind": "udp", "port": 8772}}]):
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump({"games": games}, fh)
                with self.assertRaises(ValueError, msg=games):
                    pace_notes.load_config(path)


if __name__ == "__main__":
    unittest.main()
