import gzip
import io
import json
import os
import socket
import sys
import tarfile
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import imports  # noqa: E402
import pace_notes  # noqa: E402
import test_damage  # noqa: E402


class Times(unittest.TestCase):
    def test_stage_time_forms(self):
        for text, ms in (("8:32.088", 512088), ("8:32:088", 512088), ("1:02:03.5", 3723500), ("512.3", 512300),
                         ("1:02:03:004", 3723004), ("0:59", 59000), (512088, 512088)):
            self.assertEqual(pace_notes.parse_time_ms(text), ms, text)

    def test_stage_time_refused(self):
        for text in ("", "abc", "8:61.0", "1:2:3:4:5", "8:32.0:088", "0", None, True, "-5"):
            with self.assertRaises(pace_notes.Problem, msg=repr(text)):
                pace_notes.parse_time_ms(text)

    def test_format(self):
        self.assertEqual(pace_notes.format_ms(512088), "8:32.088")
        self.assertEqual(pace_notes.format_ms(3723004), "1:02:03.004")
        self.assertEqual(pace_notes.format_ms(None), "-")

    def test_at(self):
        self.assertEqual(pace_notes.parse_at("1797400000"), 1797400000.0)
        self.assertEqual(pace_notes.parse_at(None, now=5.0), 5.0)
        self.assertEqual(pace_notes.parse_at("2026-12-16T21:00+00:00"), 1797454800.0)
        with self.assertRaises(pace_notes.Problem):
            pace_notes.parse_at("yesterday")


class Config(unittest.TestCase):
    def test_example_loads(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        config = pace_notes.load_config(os.path.join(root, "config.example.json"))
        self.assertEqual([game["id"] for game in config["games"]], ["acr", "dr2"])

    def test_bad_values_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "config.json")
            for doc in ({"port": 80}, {"games": []}, {"games": [{"id": "Bad Id", "name": "x"}]},
                        {"games": [{"id": "a", "name": "x"}, {"id": "a", "name": "y"}]}):
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(doc, fh)
                with self.assertRaises(ValueError, msg=doc):
                    pace_notes.load_config(path)


def panel():
    config = pace_notes.load_config(os.devnull + ".none")
    return pace_notes.Panel(config, pace_notes.Store(":memory:"))


class Lan(unittest.TestCase):
    def serve(self, **lan):
        config = pace_notes.load_config(os.devnull + ".none")
        config["port"] = 0
        config["lan"] = dict(config["lan"], address="127.0.0.2", **lan)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        server = pace_notes.serve(config, os.path.join(folder.name, "t.db"), None, watch=False)
        for one in (server, server.lan_server):
            threading.Thread(target=one.serve_forever, daemon=True).start()
            self.addCleanup(one.server_close)
            self.addCleanup(one.shutdown)
        self.addCleanup(server.panel.store.db.close)
        server.panel.config["port"] = server.server_address[1]
        return server

    def ask(self, address, port, path, body=None, headers=None):
        request = urllib.request.Request("http://%s:%d%s" % (address, port, path))
        if body is not None:
            request.data = json.dumps(body).encode()
            request.add_header("X-Pace-Notes", "1")
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.headers, error.read()

    def test_other_devices_look_and_change_nothing(self):
        server = self.serve()
        port = server.lan_server.server_address[1]
        status, _, body = self.ask("127.0.0.2", port, "/api/state")
        state = json.loads(body)
        self.assertEqual((status, state["read_only"], state["update"]), (200, True, None))
        self.assertEqual(state["lan"], {"address": "http://127.0.0.2:%d/" % port, "writes": False, "fault": None})
        page = {"Origin": "http://127.0.0.2:%d" % port}
        status, _, body = self.ask("127.0.0.2", port, "/api/notes", {"kind": "note", "text": "from a phone"}, page)
        self.assertEqual((status, json.loads(body)["error"]), (403, "this device may look at the panel and change nothing"))
        own = server.server_address[1]
        self.assertEqual(self.ask("127.0.0.1", own, "/api/notes", {"kind": "note", "text": "at the desk"})[0], 201)
        self.assertNotIn("read_only", json.loads(self.ask("127.0.0.1", own, "/api/state")[2]))
        folder = os.path.join(os.path.dirname(server.panel.paths["database"]), "captures")
        os.makedirs(folder)
        open(os.path.join(folder, "acr-20261204-200000.pncap.gz"), "wb").close()
        self.assertEqual(self.ask("127.0.0.2", port, "/api/storage/captures/acr-20261204-200000.pncap.gz")[0], 403, "no downloads")
        self.assertEqual(self.ask("127.0.0.1", own, "/api/storage/captures/acr-20261204-200000.pncap.gz")[0], 200)
        self.assertEqual(self.ask("127.0.0.2", port, "/api/state", headers={"Host": "127.0.0.1:%d" % own})[0], 403)
        self.assertEqual(self.ask("127.0.0.1", own, "/api/state", headers={"Host": "127.0.0.2:%d" % port})[0], 403)

    def test_writes_allowed_by_config_but_never_updates(self):
        server = self.serve(writes=True, names=["Rig-PC.local"])
        port = server.lan_server.server_address[1]
        page = {"Origin": "http://rig-pc.local:%d" % port, "Host": "rig-pc.local:%d" % port}
        self.assertEqual(self.ask("127.0.0.2", port, "/api/notes", {"kind": "note", "text": "from the rig"}, page)[0], 201)
        status, _, body = self.ask("127.0.0.2", port, "/api/update", {"commit": "0" * 40}, page)
        self.assertEqual((status, json.loads(body)["error"]), (403, "updates are applied on the panel's own machine"))
        self.assertFalse(json.loads(self.ask("127.0.0.2", port, "/api/state", headers={"Host": "rig-pc.local:%d" % port})[2])["read_only"])

    def test_address_in_use_leaves_the_panel_on_its_own_machine(self):
        first = self.serve()
        config = pace_notes.load_config(os.devnull + ".none")
        config["port"] = 0
        config["lan"] = dict(config["lan"], address="127.0.0.2", port=first.lan_server.server_address[1])
        with tempfile.TemporaryDirectory() as folder:
            second = pace_notes.serve(config, os.path.join(folder, "t.db"), None, watch=False)
            try:
                self.assertIsNone(second.lan_server)
                self.assertEqual(second.panel.lan["address"], "127.0.0.2")
                self.assertTrue(second.panel.lan["fault"])
            finally:
                second.server_close()
                second.panel.store.db.close()

    def test_lan_config_is_checked(self):
        def load(lan):
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, "config.json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump({"lan": lan}, fh)
                return pace_notes.load_config(path)["lan"]
        self.assertEqual(load({"address": "192.0.2.10"})["address"], "192.0.2.10")
        self.assertEqual(load({"address": "2001:db8::1", "names": ["Rig.lan"]})["names"], ["rig.lan"])
        self.assertEqual(load({})["address"], "")
        for bad in ({"address": "0.0.0.0"}, {"address": "::"}, {"address": "my-pc"}, {"address": "224.0.0.1"},
                    {"address": "192.0.2.10", "port": 80}, {"address": "192.0.2.10", "writes": "yes"},
                    {"address": "192.0.2.10", "names": ["a b"]}, "on"):
            with self.assertRaises(ValueError, msg=bad):
                load(bad)


class LiveStream(unittest.TestCase):
    def setUp(self):
        import telemetry
        config = pace_notes.load_config(os.devnull + ".none")
        config.update(port=0, games=[{"id": "dr2", "name": "D", "telemetry": {"kind": "udp", "port": 0}}])
        self.folder = tempfile.TemporaryDirectory()
        self.server = pace_notes.serve(config, os.path.join(self.folder.name, "t.db"), None, watch=False)
        self.port = self.server.server_address[1]
        self.server.panel.config["port"] = self.port
        self.telemetry = telemetry.Telemetry(config, None, ".")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(self.server.panel.store.db.close)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        for listener in self.telemetry.listeners.values():
            self.addCleanup(listener.sock.close)

    def ask(self, path):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(sock.close)
        sock.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % (path, self.port)).encode())
        return sock

    def read(self, sock, until):
        data = b""
        while until not in data:
            got = sock.recv(65536)
            if not got:
                break
            data += got
        return data

    def test_stream_sends_readings_as_events(self):
        import time
        self.server.panel.telemetry = self.telemetry
        values = {"speed_kmh": 88.26, "rpm": 5210.4, "throttle": 0.5, "brake": 0.0, "gear": "3", "stage_time": 61.2,
                  "progress": 0.25, "status": None, "max_rpm": 6500.0}
        self.telemetry.feed.put("dr2", time.time(), values)
        sock = self.ask("/api/live/stream?hz=250")
        head, _, body = self.read(sock, b"]\n\n").partition(b"\r\n\r\n")
        self.assertIn(b"200 OK", head.split(b"\r\n")[0])
        self.assertIn(b"Content-Type: text/event-stream", head)
        self.assertIn(b"Connection: close", head)
        self.assertNotIn(b"Content-Length", head)
        self.assertTrue(body.startswith(b'event:meta\ndata:{"game":"dr2"'), body)
        self.assertIn(b',88.3,5210,0.5,0.0,"3",61.2,0.25]\n\n', body)
        time.sleep(0.03)
        self.telemetry.feed.put("dr2", time.time(), dict(values, gear="4"))
        self.assertIn(b'"4",61.2,0.25]', self.read(sock, b"]\n\n"))

    def test_stream_refused(self):
        self.assertIn(b"404", self.read(self.ask("/api/live/stream"), b"\r\n\r\n").split(b"\r\n")[0], "no telemetry")
        self.server.panel.telemetry = self.telemetry
        for path, status in (("/api/live/stream?game=none", b"404"), ("/api/live/stream?game=dr2&hz=0", b"400"),
                             ("/api/live/stream?game=dr2&hz=fast", b"400"), ("/api/live/stream?game=dr2&hz=251", b"400")):
            self.assertIn(status, self.read(self.ask(path), b"\r\n\r\n").split(b"\r\n")[0], path)
        self.assertTrue(all(self.server.streams.acquire(blocking=False) for _ in range(pace_notes.STREAMS)))
        self.assertIn(b"503", self.read(self.ask("/api/live/stream?game=dr2"), b"\r\n\r\n").split(b"\r\n")[0])

    def test_quiet_game_ends_its_stream(self):
        self.server.panel.telemetry = self.telemetry
        self.assertTrue(self.read(self.ask("/api/live/stream?game=dr2"), b"never").endswith(b"event:end\ndata:{}\n\n"))


class SavedTiming(unittest.TestCase):
    def test_saved_values_load_beside_a_key_no_longer_known(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "timing.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"reload_s": 9, "live_ms": 100}, fh)
            store = pace_notes.Store(os.path.join(folder, "t.db"))
            self.addCleanup(store.db.close)
            panel = pace_notes.Panel(pace_notes.load_config(os.devnull + ".none"), store, path)
            self.assertEqual((panel.timing["reload_s"], panel.timing["live_hz"]), (9, 125))
            with open(path, "w", encoding="utf-8") as fh:
                json.dump([1, 2], fh)
            self.assertEqual(pace_notes.Panel(panel.config, store, path).timing["reload_s"], 5, "a file that is no object")


class PageFiles(unittest.TestCase):
    def test_page_is_served_as_it_was_at_start(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, _ in pace_notes.STATIC.values():
                with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
                    fh.write("first " + name)
            found = pace_notes.page_files(folder)
            with open(os.path.join(folder, "app.js"), "w", encoding="utf-8") as fh:
                fh.write("second")
            self.assertEqual(found["/app.js"], b"first app.js")
            self.assertEqual(set(found), set(pace_notes.STATIC))


class Versions(unittest.TestCase):
    def test_release_names_its_version_and_a_checkout_has_none(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(pace_notes.release_version(folder), "")
            with open(os.path.join(folder, "VERSION"), "w", encoding="utf-8") as fh:
                fh.write("v0.1.4\n")
            self.assertEqual(pace_notes.release_version(folder), "v0.1.4")
        shown = panel()
        self.addCleanup(shown.store.db.close)
        self.assertEqual(shown.state()["version"], pace_notes.release_version())


class Rows(unittest.TestCase):
    def setUp(self):
        self.panel = panel()
        self.addCleanup(self.panel.store.db.close)
        self.car = self.panel.add_car({"game": "acr", "name": "Subaru Impreza S3", "drive": "awd"}, "test")
        self.panel.add_car({"game": "acr", "name": "Fiat 131 Abarth", "drive": "rwd"}, "test")
        self.panel.add_car({"game": "acr", "name": "Fiat 124 Abarth", "drive": "rwd"}, "test")
        self.stage = self.panel.add_stage({"game": "acr", "name": "Hafren North", "location": "Wales"}, "test")

    def problem(self, call, *args):
        with self.assertRaises(pace_notes.Problem) as caught:
            call(*args)
        return caught.exception

    def test_resolve(self):
        self.assertEqual(self.panel.resolve("cars", "acr", "impreza")["id"], self.car["id"])
        self.assertEqual(self.panel.resolve("cars", "acr", str(self.car["id"]))["id"], self.car["id"])
        self.assertEqual(self.panel.resolve("cars", "acr", "fiat 131 abarth")["name"], "Fiat 131 Abarth")
        self.assertEqual(self.panel.resolve("cars", "acr", "131")["name"], "Fiat 131 Abarth")
        self.assertEqual(self.panel.resolve("cars", "acr", "124")["name"], "Fiat 124 Abarth")
        self.assertEqual(self.problem(self.panel.resolve, "cars", "acr", "13").status, 404, "an old id is no part of a number")
        self.assertEqual(self.problem(self.panel.resolve, "cars", "acr", "fiat").status, 404)
        self.assertEqual(self.problem(self.panel.resolve, "cars", "acr", "lancia").status, 404)
        self.assertEqual(self.problem(self.panel.resolve, "cars", "dr2", "impreza").status, 404)

    def test_run_and_twin(self):
        body = {"game": "acr", "car": "impreza", "stage": "hafren", "time": "8:32.088", "ref": "7:52.308",
                "position": 13, "abs": "on", "at": "2026-12-16T21:00"}
        run = self.panel.add_run(dict(body), "test")
        self.assertEqual((run["time_ms"], run["ref_ms"], run["finished"], run["offs"]), (512088, 472308, 1, None))
        self.assertEqual(self.problem(self.panel.add_run, dict(body), "test").status, 409)
        again = self.panel.add_run(dict(body, again=True), "test")
        self.assertNotEqual(again["id"], run["id"])
        dnf = self.panel.add_run(dict(body, time="DNF"), "test")
        self.assertEqual((dnf["finished"], dnf["time_ms"]), (0, None))

    def test_stage_by_car(self):
        times = (("impreza", "8:32.088", "21:00"), ("impreza", "8:20.500", "21:20"), ("impreza", "dnf", "21:40"),
                 ("131", "8:47.000", "22:00"), ("124", "dnf", "22:20"))
        for car, time_text, at in times:
            self.panel.add_run({"game": "acr", "car": car, "stage": "hafren", "time": time_text, "at": "2026-12-16T" + at}, "test")
        doc = self.panel.cars_on(self.stage["id"])
        self.assertEqual([row["name"] for row in doc["cars"]], ["Subaru Impreza S3", "Fiat 131 Abarth", "Fiat 124 Abarth"],
                         "fastest car first, a car with no finish last")
        first, second, third = doc["cars"]
        self.assertEqual((first["runs"], first["finished"], first["best_ms"], first["latest_ms"], first["gap_ms"]),
                         (3, 2, 500500, 500500, 0))
        self.assertEqual((second["gap_ms"], second["traced"], second["lost_s"]), (26500, 0, None))
        self.assertEqual((third["best_ms"], third["gap_ms"], third["finished"]), (None, None, 0))
        self.assertEqual(self.problem(self.panel.cars_on, 999).status, 404)

    def test_sector_times(self):
        for car, time_text, cut in (("impreza", "6:40.000", [100000, 250000]), ("impreza", "6:45.000", [98000, 260000]),
                                    ("131", "7:00.000", [110000, 270000]), ("131", "7:10.000", [50000]), ("124", "7:20.000", None)):
            run = self.panel.add_run({"game": "acr", "car": car, "stage": "hafren", "time": time_text, "again": True}, "test")
            if cut:
                self.panel.store.write("UPDATE runs SET splits = ? WHERE id = ?", (json.dumps(cut), run["id"]))
        doc = self.panel.splits(self.stage["id"])
        self.assertEqual((doc["points"], len(doc["runs"])), (2, 3), "runs with the stage's usual number of splits")
        self.assertEqual(doc["runs"][0]["sectors"], [100000, 150000, 150000])
        self.assertEqual((doc["best"], doc["ideal_ms"], doc["best_ms"], doc["gain_ms"]), ([98000, 150000, 145000], 393000, 400000, 7000))
        self.assertEqual([(row["name"], row["ideal_ms"]) for row in doc["cars"]], [("Subaru Impreza S3", 393000), ("Fiat 131 Abarth", 420000)])
        mine = self.panel.splits(self.stage["id"], "impreza")
        self.assertEqual((mine["car"], len(mine["runs"]), len(mine["cars"])), (self.car["id"], 2, 1))
        self.assertEqual(self.panel.splits(self.stage["id"], "124")["runs"], [], "a car with no splits")

    def test_runs_name_their_plan_step(self):
        warm = self.panel.add_plan({"title": "Warm up", "game": "acr", "status": "active"}, "test")
        fiat = self.panel.add_plan({"title": "131 exits", "game": "acr", "car": "131", "status": "active"}, "test")
        later = self.panel.add_plan({"title": "Later", "game": "acr"}, "test")
        run = lambda car, **more: self.panel.add_run(dict({"game": "acr", "car": car, "stage": "hafren", "time": "8:00.000",
                                                           "again": True}, **more), "test")
        habit = self.panel.add_plan({"title": "Regular seat time", "status": "active", "which": {"fill": "seat"}}, "test")
        self.panel.set_plan(habit["id"], {"pos": 1})
        first = run("impreza")
        self.assertEqual(first["step"], warm["id"], "the first active step of runs that fits, past a seat time step")
        self.panel.set_plan(warm["id"], {"status": "done"})
        self.assertEqual(run("131")["step"], fiat["id"])
        self.assertIsNone(run("impreza")["step"], "no active step fits another car")
        named = run("impreza", step=later["id"])
        self.assertEqual((named["step"], run("131", step="none")["step"]), (later["id"], None))
        self.assertEqual(self.panel.set_step(first["id"], {"step": fiat["id"]})["step"], fiat["id"])
        self.assertIsNone(self.panel.set_step(first["id"], {"step": "none"})["step"])
        self.assertEqual(self.problem(self.panel.set_step, first["id"], {}).status, 400)
        self.assertEqual(self.problem(self.panel.set_step, first["id"], {"step": 999}).status, 404)
        self.panel.delete({"table": "plan", "id": later["id"]})
        self.assertIsNone(self.panel.row("runs", named["id"])["step"], "a deleted step leaves its runs")

    def test_run_refused(self):
        base = {"game": "acr", "car": "impreza", "stage": "hafren", "time": "8:32.088"}
        for change in ({"game": "nope"}, {"car": "lancia"}, {"time": "fast"}, {"offs": -1}, {"offs": "two"},
                       {"gears": "manual"}, {"rally": 99}, {"position": 0}):
            self.problem(self.panel.add_run, dict(base, **change), "test")
        self.assertEqual(self.panel.store.one("SELECT count(*) AS n FROM runs")["n"], 0)

    def test_rally_total(self):
        rally = self.panel.add_rally({"game": "acr", "name": "Wales weekend"}, "test")
        other = self.panel.add_stage({"game": "acr", "name": "Hafren South"}, "test")
        base = {"game": "acr", "car": "impreza", "rally": rally["id"]}
        self.panel.add_run(dict(base, stage=other["id"], time="5:00.000", leg=2, penalty="0:10"), "test")
        self.panel.add_run(dict(base, stage="north", time="4:00.000", leg=1), "test")
        self.panel.add_run(dict(base, stage="north", time="dnf", leg=3), "test")
        doc = self.panel.rally(rally["id"])
        self.assertEqual([run["leg"] for run in doc["runs"]], [1, 2, 3])
        self.assertEqual((doc["total_ms"], doc["stages_finished"], doc["stages_not_finished"]), (550000, 2, 1))
        self.assertEqual(self.problem(self.panel.delete, {"table": "rallies", "id": rally["id"]}).status, 409)

    def test_rally_place_by_hand(self):
        rally = self.panel.add_rally({"game": "acr", "name": "Wales weekend"}, "test")["id"]
        self.panel.add_run({"game": "acr", "car": "impreza", "stage": "hafren", "time": "4:00.000", "rally": rally, "leg": 1}, "test")
        got = self.panel.set_rally_place(rally, {"position": 1, "field": 31, "note": "Reported at 17:50."})
        self.assertEqual((got["position"], got["field"], got["legs"], got["note"]), (1, 31, 1, "Reported at 17:50."))
        self.assertEqual(self.panel.set_rally_place(rally, {"position": 2})["note"], "Reported at 17:50.", "a note stays unless a new one comes")
        self.assertIn("missing", self.problem(self.panel.set_rally_place, rally, {}).error)
        self.assertIn("smaller", self.problem(self.panel.set_rally_place, rally, {"position": 5, "field": 3}).error)
        self.assertEqual(self.problem(self.panel.set_rally_place, 999, {"position": 1}).status, 404)

    def test_two_runs_left_early(self):
        base = {"game": "acr", "car": "impreza", "stage": "hafren", "time": "dnf"}
        first, second = self.panel.add_run(dict(base), "test"), self.panel.add_run(dict(base), "test")
        self.assertNotEqual(first["id"], second["id"])

    def test_leg_keeps_penalty_and_out_mark(self):
        rally = self.panel.add_rally({"game": "acr", "name": "Wales weekend"}, "test")["id"]
        run = self.panel.add_run({"game": "acr", "car": "impreza", "stage": "hafren", "time": "4:00.000", "rally": rally,
                                  "leg": 1, "penalty": "0:10"}, "test")["id"]
        self.assertEqual(self.panel.set_run_rally(run, {"rally": rally, "leg": 2})["penalty_ms"], 10000)
        self.panel.set_run_rally(run, {"rally": "none"})
        marks = lambda: [row["ext"] for row in self.panel.store.rows("SELECT ext FROM dropped")]
        self.assertEqual(marks(), ["leg:%d" % run])
        self.assertEqual(self.problem(self.panel.set_run_rally, run, {"rally": 999}).status, 404)
        self.assertEqual(marks(), ["leg:%d" % run], "a refused request leaves the run out")
        back = self.panel.set_run_rally(run, {"rally": rally})
        self.assertEqual((back["leg"], back["penalty_ms"], marks()), (1, 10000, []))
        self.assertIsNone(self.panel.set_run_rally(run, {"rally": rally, "penalty": ""})["penalty_ms"])

    def test_logged_run_joins_rally(self):
        rally = self.panel.add_rally({"game": "acr", "name": "Wales weekend"}, "test")
        base = {"game": "acr", "car": "impreza", "stage": "hafren"}
        first = self.panel.add_run(dict(base, time="4:00.000"), "test")["id"]
        second = self.panel.add_run(dict(base, time="4:10.000"), "test")["id"]
        self.assertEqual(self.panel.set_run_rally(first, {"rally": rally["id"]})["leg"], 1)
        got = self.panel.set_run_rally(second, {"rally": rally["id"], "penalty": "0:10"})
        self.assertEqual((got["rally"], got["leg"], got["penalty_ms"]), (rally["id"], 2, 10000))
        self.assertEqual(self.panel.rally(rally["id"])["total_ms"], 500000)
        self.assertEqual(self.panel.set_run_rally(second, {"rally": rally["id"], "leg": 5})["leg"], 5)
        out = self.panel.set_run_rally(first, {"rally": "none"})
        self.assertEqual((out["rally"], out["leg"], out["penalty_ms"]), (None, None, None))
        other = self.panel.add_rally({"game": "dr2", "name": "Other"}, "test")
        self.assertIn("belongs to game", self.problem(self.panel.set_run_rally, first, {"rally": other["id"]}).error)
        self.assertEqual(self.problem(self.panel.set_run_rally, 999, {"rally": rally["id"]}).status, 404)

    def test_seat_rows(self):
        dated = self.panel.add_seat({"game": "acr", "minutes": 30, "at": "2026-12-16T20:00"}, "test")
        self.assertEqual(dated["seconds"], 1800)
        total = self.panel.add_seat({"game": "dr2", "minutes": 2598, "undated": True, "source": "steam"}, "test")
        self.assertEqual((total["start"], total["source"]), (None, "steam"))
        self.problem(self.panel.add_seat, {"game": "acr", "minutes": 2000}, "test")
        self.problem(self.panel.add_seat, {"game": "acr", "minutes": 0}, "test")
        self.problem(self.panel.add_seat, {"game": "acr", "minutes": 30, "at": "2099-01-01T00:00"}, "test")

    def test_change_verdict(self):
        change = self.panel.add_change({"kind": "rig", "area": "Wheel rotation", "was": "1440", "now": "900"}, "test")
        self.assertEqual(self.panel.set_verdict(change["id"], {"verdict": "better"})["verdict"], "better")
        self.assertIsNone(self.panel.set_verdict(change["id"], {"verdict": "none"})["verdict"])
        self.problem(self.panel.set_verdict, change["id"], {"verdict": "great"})
        self.problem(self.panel.add_change, {"kind": "setup", "area": "Brake bias", "now": "60", "car": "impreza"}, "t")

    def test_plan_order(self):
        ids = [self.panel.add_plan({"title": title}, "test")["id"] for title in ("one", "two", "three")]
        self.panel.set_plan(ids[2], {"pos": 1})
        self.assertEqual([row["id"] for row in self.panel.listing("plan", {})], [ids[2], ids[0], ids[1]])
        self.assertEqual(self.panel.set_plan(ids[0], {"status": "active"})["status"], "active")

    def test_library_items_are_sound(self):
        lib = self.panel.library
        self.assertGreater(len(lib["items"]), 60)
        self.assertEqual({one["kind"] for one in lib["items"]}, set(lib["kinds"]))
        self.assertTrue(all(str(one["level"]) in lib["levels"] and len(one["path"]) == 2 for one in lib["items"]))
        self.assertEqual({one["path"][0] for one in lib["items"]} >= {"Driving", "Setup", "Routines"}, True)

    def test_plan_step_from_library(self):
        lib = self.panel.library
        flick = next(one for one in lib["items"] if one["id"] == "scandinavian-flick")
        step = self.panel.add_plan({"lesson": "scandinavian-flick", "game": "acr", "car": "131"}, "test")
        self.assertEqual((step["title"], step["drill"], step["criterion"], step["lesson"]),
                         (flick["title"], flick["text"], flick["criterion"], "scandinavian-flick"))
        own = self.panel.add_plan({"lesson": "brake-bias", "title": "Bias on the 131"}, "test")
        self.assertEqual((own["title"], own["lesson"]), ("Bias on the 131", "brake-bias"), "a title given wins")
        self.assertEqual(self.problem(self.panel.add_plan, {"lesson": "no-such-item"}, "test").status, 404)

    def test_regimens(self):
        shipped = self.panel.library["regimens"]
        self.assertGreaterEqual(len(shipped), 10)
        self.assertEqual({one["level"] for one in shipped}, {1, 2, 3, 4, 5})
        first = shipped[0]
        added = self.panel.apply_regimen({"regimen": first["id"], "game": "acr", "car": "131"}, "test")
        self.assertEqual([row["lesson"] for row in added], first["steps"])
        self.assertTrue(all(row["car"] == added[0]["car"] and row["game"] == "acr" for row in added))
        doc = self.panel.export_regimen(first["id"])
        self.assertEqual((doc["paceNotes"], doc["version"], doc["title"], len(doc["steps"])), ("regimen", 1, first["title"], len(first["steps"])))
        mine = self.panel.add_regimen({"title": "My week", "text": "Mine.", "plan": True}, "test")
        self.assertEqual(len(json.loads(mine["steps"])), len(first["steps"]))
        again = self.panel.import_regimen({"document": json.dumps(self.panel.export_regimen(mine["id"]))}, "test")
        self.assertEqual((again["title"], json.loads(again["steps"])), ("My week", json.loads(mine["steps"])))
        typed = self.panel.import_regimen({"document": {"paceNotes": "regimen", "version": 1, "title": "Typed",
                                                        "steps": [{"title": "Brake late", "lesson": "not-in-the-library"}]}}, "test")
        self.assertEqual(json.loads(typed["steps"]), [{"lesson": None, "title": "Brake late", "drill": None, "criterion": None, "which": None}])
        self.assertEqual(len(self.panel.apply_regimen({"regimen": typed["id"]}, "test")), 1)
        self.assertEqual([row["title"] for row in self.panel.listing("regimens", {})], ["Typed", "My week", "My week"])
        for body in ({"document": "not json"}, {"document": {"paceNotes": "plan", "version": 1}},
                     {"document": {"paceNotes": "regimen", "version": 1, "title": "Empty", "steps": []}},
                     {"document": {"paceNotes": "regimen", "version": 1, "title": "No title", "steps": [{"drill": "x"}]}}):
            self.problem(self.panel.import_regimen, body, "test")
        self.assertEqual(self.problem(self.panel.apply_regimen, {"regimen": "no-such"}, "test").status, 404)
        self.panel.delete({"table": "regimens", "id": typed["id"]})
        self.assertEqual(len(self.panel.listing("regimens", {})), 2)

    def test_which_runs_fill_a_step(self):
        hafren = self.panel.resolve("stages", "acr", "hafren")
        step = self.panel.add_plan({"title": "Clean on Hafren", "game": "acr", "car": "131",
                                    "which": {"stage": "hafren", "runs": "clean", "under": "8:30", "since": "added"}}, "test")
        self.assertEqual(json.loads(step["which"]), {"stage": hafren["id"], "runs": "clean", "under_ms": 510000, "since": "added"})
        self.assertIsNone(self.panel.add_plan({"title": "Plain", "which": {"runs": "all", "since": "any"}}, "test")["which"])
        changed = self.panel.set_plan(step["id"], {"which": {"runs": "finished"}})
        self.assertEqual((json.loads(changed["which"]), changed["car"]), ({"runs": "finished"}, step["car"]))
        moved = self.panel.set_plan(step["id"], {"game": "", "car": ""})
        self.assertEqual((moved["game"], moved["car"], moved["which"]), (None, None, None), "another game drops its runs setting")
        for body in ({"which": {"runs": "some"}}, {"which": {"under": "soon"}}, {"which": {"since": "monday"}}, {"which": [1]},
                     {"game": "", "which": {"stage": "hafren"}}):
            self.problem(self.panel.set_plan, step["id"], body)
        flick = self.panel.add_plan({"lesson": "first-stage-seventy"}, "test")
        self.assertEqual(json.loads(flick["which"]), {"runs": "clean", "since": "added"}, "a library step counts from when it was added")
        mine = self.panel.add_regimen({"title": "Mine", "steps": [{"title": "A", "which": {"stage": 1, "runs": "clean"}}]}, "test")
        self.assertEqual(json.loads(mine["steps"])[0]["which"], {"runs": "clean"}, "a stage of this panel stays out of a regimen")

    def test_step_calendar_sources(self):
        seat = self.panel.add_plan({"lesson": "seat-time-week"}, "test")
        self.assertEqual(json.loads(seat["which"]), {"fill": "seat", "since": "added"}, "seat time from the library item")
        rig = self.panel.add_plan({"title": "Force feedback", "which": {"fill": "changes", "kind": "rig"}}, "test")
        self.assertEqual(json.loads(rig["which"]), {"fill": "changes", "kind": "rig"})
        self.assertIsNone(self.panel.add_plan({"title": "Plain", "which": {"fill": "runs"}}, "test")["which"], "runs is the default")
        self.assertEqual(json.loads(self.panel.set_plan(rig["id"], {"which": {"fill": "notes"}})["which"]), {"fill": "notes"})
        for body in ({"which": {"fill": "laps"}}, {"which": {"fill": "changes", "kind": "paint"}}):
            self.problem(self.panel.set_plan, rig["id"], body)

    def test_library_of_your_own(self):
        mine = self.panel.add_lesson({"kind": "drill", "top": "My drills", "sub": "Hafren", "title": "Hafren North exits",
                                      "text": "Full throttle out of the two hairpins.", "which": {"stage": 3, "runs": "clean"}}, "test")
        self.assertEqual((mine["id"][:4], mine["path"], mine["level"], mine["own"], mine["which"]),
                         ("own-", ["My drills", "Hafren"], 1, True, {"runs": "clean"}))
        edited = self.panel.set_lesson(mine["id"], {"level": 3, "criterion": "Three clean exits."})
        self.assertEqual((edited["level"], edited["criterion"], edited["title"]), (3, "Three clean exits.", "Hafren North exits"))
        step = self.panel.add_plan({"lesson": mine["id"], "game": "acr"}, "test")
        self.assertEqual((step["title"], step["lesson"], json.loads(step["which"])), ("Hafren North exits", mine["id"], {"runs": "clean", "since": "added"}))
        moved = self.panel.place({"item": "brake-bias", "top": "My drills", "sub": "Setup"})
        self.assertEqual((moved["path"], moved.get("moved")), (["My drills", "Setup"], True))
        hidden = self.panel.place({"item": "brake-bias", "hidden": True})
        self.assertEqual((hidden["path"], hidden.get("hidden")), (["My drills", "Setup"], True), "hiding keeps its place")
        back = self.panel.place({"item": "brake-bias", "top": "", "sub": "", "hidden": False})
        self.assertEqual((back["path"], back.get("moved"), back.get("hidden")), (["Setup", "Brakes"], None, None))
        for body in ({"item": "no-such", "hidden": True}, {"item": "brake-bias", "top": "Mine"}, {"item": "brake-bias", "hidden": "yes"}):
            self.problem(self.panel.place, body)
        self.assertEqual(self.problem(self.panel.set_lesson, "brake-bias", {"title": "x"}).status, 409)
        for body in ({"kind": "drill", "top": "A", "sub": "B", "title": "T"}, {"kind": "poem", "top": "A", "sub": "B", "title": "T", "text": "x"},
                     {"kind": "drill", "top": "A", "sub": "B", "title": "T", "text": "x", "level": 9}):
            self.problem(self.panel.add_lesson, body, "test")
        self.panel.delete({"table": "lessons", "id": int(mine["id"][4:])})
        self.assertFalse(any(item["id"] == mine["id"] for item in self.panel.library_view()["items"]))
        first = self.panel.library_view()["items"][0]
        self.assertEqual(dict(first, done=None), dict(self.panel.library["items"][0], done=None), "included items stay as shipped")

    def test_done_marks(self):
        done = lambda item: next(one for one in self.panel.library_view()["items"] if one["id"] == item)
        step = self.panel.add_plan({"lesson": "scandinavian-flick", "game": "acr"}, "test")
        self.assertIsNone(done("scandinavian-flick")["done"])
        self.panel.set_plan(step["id"], {"status": "done"})
        self.assertEqual(done("scandinavian-flick")["done_step"], step["id"], "a step done marks its item done")
        self.panel.set_plan(step["id"], {"status": "active"})
        self.assertIsNone(done("scandinavian-flick")["done"], "and takes its mark back when it is not done")
        by_hand = self.panel.mark_done({"item": "brake-bias", "done": True})
        self.assertTrue(by_hand["done"] and "done_step" not in by_hand)
        other = self.panel.add_plan({"lesson": "brake-bias", "status": "done"}, "test")
        self.panel.set_plan(other["id"], {"status": "todo"})
        self.assertTrue(done("brake-bias")["done"], "a mark set by hand stays")
        self.assertIsNone(self.panel.mark_done({"item": "brake-bias", "done": False})["done"])
        for body in ({"item": "no-such", "done": True}, {"item": "brake-bias", "done": "yes"}, {"item": "brake-bias"}):
            self.problem(self.panel.mark_done, body)
        mine = self.panel.add_lesson({"kind": "drill", "top": "Mine", "sub": "Mine", "title": "T", "text": "x"}, "test")
        for item in ("brake-bias", "scandinavian-flick", mine["id"]):
            self.panel.mark_done({"item": item, "done": True})
        self.panel.delete({"table": "lessons", "id": int(mine["id"][4:])})
        self.assertEqual(self.problem(self.panel.reset_done, {}).status, 400)
        self.assertEqual(self.panel.reset_done({"confirm": "reset"}), {"cleared": 2}, "a deleted item takes its mark with it")
        self.assertFalse(any(one["done"] for one in self.panel.library_view()["items"]))

    def test_empty_plan_saves_no_regimen(self):
        self.problem(self.panel.add_regimen, {"title": "Nothing", "plan": True}, "test")

    def test_library_is_checked(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "library.json")
            item = {"id": "a", "kind": "drill", "path": ["Driving", "Braking"], "level": 1, "title": "A", "text": "Brake."}
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"levels": {"1": "First"}, "kinds": {"drill": "Drill"}, "items": [item, dict(item, title="B")]}, fh)
            with self.assertRaises(ValueError):
                pace_notes.load_library(path)
            self.assertEqual(pace_notes.load_library(os.path.join(folder, "none.json"))["items"], [])
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"levels": {"1": "First"}, "kinds": {"drill": "Drill"}, "items": [item],
                           "regimens": [{"id": "r", "level": 1, "title": "R", "text": "", "steps": ["a", "b"]}]}, fh)
            with self.assertRaises(ValueError):
                pace_notes.load_library(path)

    def test_delete_guard(self):
        self.panel.add_run({"game": "acr", "car": "impreza", "stage": "hafren", "time": "8:00"}, "test")
        self.assertEqual(self.problem(self.panel.delete, {"table": "cars", "id": self.car["id"]}).status, 409)
        self.assertEqual(self.problem(self.panel.delete, {"table": "nope", "id": 1}).status, 404)
        fiat = self.panel.resolve("cars", "acr", "131")
        step = self.panel.add_plan({"title": "Gears", "game": "acr", "car": "131"}, "test")
        self.assertEqual(self.problem(self.panel.delete, {"table": "cars", "id": fiat["id"]}).status, 409)
        self.panel.delete({"table": "plan", "id": step["id"]})
        self.assertEqual(self.panel.delete({"table": "cars", "id": fiat["id"]})["name"], "Fiat 131 Abarth")

    def test_timing(self):
        self.assertEqual(self.panel.set_timing({"watch_s": 30})[1]["value"], 30)
        self.problem(self.panel.set_timing, {"watch_s": 0})
        self.problem(self.panel.set_timing, {"other": 5})


class Watch(unittest.TestCase):
    def test_sitting(self):
        store = pace_notes.Store(":memory:")
        self.addCleanup(store.db.close)
        games = [{"id": "acr", "name": "A", "processes": ["acr.exe"]},
                 {"id": "long", "name": "L", "processes": ["a-very-long-program-name.exe"]}]
        up = set()
        watcher = pace_notes.Watcher(store, games, {"watch_s": 15, "gap_s": 120}, reader=lambda: set(up))
        watcher.tick(1000.0)
        self.assertEqual(store.rows("SELECT * FROM seat"), [])
        up.add("acr.exe")
        for now in (1015.0, 1030.0, 1045.0):
            watcher.tick(now)
        row = store.one("SELECT * FROM seat")
        self.assertEqual((row["start"], row["seconds"], row["is_open"]), (1015.0, 30.0, 1))
        up.clear()
        watcher.tick(1060.0)
        up.add("acr.exe")
        watcher.tick(1105.0)
        row = store.one("SELECT * FROM seat")
        self.assertEqual((row["seconds"], row["is_open"]), (30.0, 1), "a short gap joins and adds no time")
        up.clear()
        watcher.tick(1300.0)
        self.assertEqual(store.one("SELECT * FROM seat")["is_open"], 0)
        up.add("acr.exe")
        watcher.tick(1315.0)
        self.assertEqual(store.one("SELECT count(*) AS n FROM seat")["n"], 2)
        up.add("a-very-long-pro")
        watcher.tick(1330.0)
        self.assertEqual(store.one("SELECT count(*) AS n FROM seat WHERE game = 'long'")["n"], 1)


class Storage(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        config = pace_notes.load_config(os.devnull + ".none")
        self.panel = pace_notes.Panel(config, pace_notes.Store(os.path.join(self.folder.name, "pace-notes.db")),
                                      os.path.join(self.folder.name, "timing.json"))
        self.addCleanup(self.panel.store.db.close)
        self.panel.paths["database"] = os.path.join(self.folder.name, "pace-notes.db")
        self.captures = os.path.join(self.folder.name, "captures")
        os.makedirs(self.captures)
        for n, name in enumerate(("acr-20261201-200000.pncap.gz", "dr2-20261202-200000.pncap.gz", "acr-20261203-200000.pncap.gz")):
            path = os.path.join(self.captures, name)
            with open(path, "wb") as fh:
                fh.truncate(6 * 1000 * 1000)
            os.utime(path, (1797000000 + n * 86400, 1797000000 + n * 86400))
        open(os.path.join(self.captures, "notes.txt"), "w").close()

    def test_sizes_and_limit(self):
        doc = self.panel.storage()
        self.assertEqual(doc["folder"], self.folder.name)
        self.assertEqual([row["name"][:3] for row in doc["captures"]["files"]], ["acr", "dr2", "acr"], "captures only, newest first")
        self.assertEqual((doc["captures"]["bytes"], doc["captures"]["keep_mb"]), (18000000, 2000))
        self.assertAlmostEqual(doc["captures"]["share"], 0.009)
        self.assertGreater(doc["database"]["bytes"], 0)
        self.assertIn("runs", doc["database"]["rows"])
        kept = self.panel.set_keep({"keep_mb": 10})
        self.assertEqual(([row["name"] for row in kept["captures"]["files"]], kept["captures"]["keep_mb"]),
                         (["acr-20261203-200000.pncap.gz"], 10), "the oldest files above the limit go")
        self.assertEqual(self.panel.keep_mb(), 10, "kept beside the database")
        for body in ({}, {"keep_mb": 5}, {"keep_mb": "lots"}):
            self.assertEqual(self.problem(self.panel.set_keep, body).status, 400)
        self.assertEqual(self.panel.capture_file("acr-20261203-200000.pncap.gz"), os.path.join(self.captures, "acr-20261203-200000.pncap.gz"))
        for name in ("../pace-notes.db", "notes.txt", "acr-20261201-200000.pncap.gz"):
            self.assertEqual(self.problem(self.panel.capture_file, name).status, 404)

    def test_capture_age_and_pins(self):
        kept = self.panel.set_pin({"name": "acr-20261201-200000.pncap.gz", "kept": True})
        self.assertEqual([row["kept"] for row in kept["captures"]["files"]], [False, False, True])
        dry = self.panel.set_ageing({"capture_days": 1, "dry": True})
        self.assertEqual((dry["now"]["captures"]["files"], dry["now"]["captures"]["bytes"]), (2, 12000000), "a kept capture stays")
        self.assertEqual(len(self.panel.storage()["captures"]["files"]), 3, "a dry run removes nothing")
        done = self.panel.set_ageing({"capture_days": 1})
        self.assertEqual([row["name"] for row in done["captures"]["files"]], ["acr-20261201-200000.pncap.gz"])
        self.assertEqual((done["ageing"]["capture_days"], done["ageing"]["pinned"]), (1, ["acr-20261201-200000.pncap.gz"]))
        self.assertEqual(self.panel.set_keep({"keep_mb": 100})["ageing"]["capture_days"], 1, "the size limit keeps the age limit")
        self.assertEqual(self.panel.set_pin({"name": "acr-20261201-200000.pncap.gz", "kept": False})["captures"]["files"], [],
                         "a capture let go past the age limit goes at once")
        self.assertEqual(self.problem(self.panel.set_pin, {"name": "acr-20261203-200000.pncap.gz", "kept": True}).status, 404)

    def test_backup_and_restore(self):
        panel = self.panel
        panel.add_car({"game": "acr", "name": "Mini Cooper S 1275"}, "t")
        panel.add_stage({"game": "acr", "name": "Hafren North"}, "t")
        run = panel.add_run({"game": "acr", "car": "mini", "stage": "hafren", "time": "8:00.000"}, "t")
        panel.set_timing({"update_h": 12})
        panel.set_keep({"keep_mb": 500})
        made = panel.backup_file(os.path.join(self.folder.name, "out"), "b.tar.gz", captures=True)
        with tarfile.open(made) as tar:
            names = tar.getnames()
        self.assertEqual(names[:4], ["manifest.json", "pace-notes.db", "timing.json", "storage.json"])
        self.assertEqual(len([name for name in names if name.startswith("captures/")]), 3)
        panel.delete({"table": "runs", "id": run["id"]})
        panel.set_timing({"update_h": 24})
        os.remove(os.path.join(self.captures, "dr2-20261202-200000.pncap.gz"))
        done = panel.restore(made)
        self.assertEqual((done["rows"]["runs"], done["captures"], panel.timing["update_h"]), (1, 1, 12), "rows, captures and Settings come back")
        self.assertEqual(panel.row("runs", run["id"])["time_ms"], 480000)
        kept = panel.storage()["backups"]["files"]
        self.assertEqual([row["name"] for row in kept], [done["kept_before"]], "the data before is kept first")
        self.assertEqual(panel.kept_file(done["kept_before"]), os.path.join(self.folder.name, "backups", done["kept_before"]))
        self.assertEqual(self.problem(panel.kept_file, "../pace-notes.db").status, 404)

    def test_files_deleted_by_name(self):
        kept = self.panel.backup_file(os.path.join(self.folder.name, "backups"), "pace-notes-before-restore-20261218-100000.tar.gz")
        done = self.panel.remove_files({"names": ["acr-20261201-200000.pncap.gz", "dr2-20261202-200000.pncap.gz", os.path.basename(kept)]})
        self.assertEqual(done["removed"]["files"], 3)
        self.assertEqual(([row["name"] for row in done["captures"]["files"]], done["backups"]["files"]), (["acr-20261203-200000.pncap.gz"], []))
        for body in ({}, {"names": []}, {"names": "acr-20261203-200000.pncap.gz"}, {"names": ["../pace-notes.db"]},
                     {"names": ["acr-20261201-200000.pncap.gz"]}):
            self.assertIn(self.problem(self.panel.remove_files, body).status, (400, 404))
        self.assertTrue(os.path.exists(os.path.join(self.captures, "acr-20261203-200000.pncap.gz")), "a refused list deletes nothing")
        open_one = os.path.join(self.captures, "acr-20261203-200000.pncap.gz")
        self.panel.telemetry = types.SimpleNamespace(folder=self.captures, listeners={
            "acr": types.SimpleNamespace(capture=types.SimpleNamespace(path=open_one, file=object()))})
        self.addCleanup(setattr, self.panel, "telemetry", None)
        self.assertEqual(self.problem(self.panel.remove_files, {"names": [os.path.basename(open_one)]}).status, 409)

    def test_restore_refuses_what_is_no_backup(self):
        bad = os.path.join(self.folder.name, "bad")
        with open(bad, "wb") as fh:
            fh.write(b"plain text")
        self.assertEqual(self.problem(self.panel.restore, bad).status, 400)
        for members in ({"manifest.json": b'{"paceNotes": "backup", "version": 1}', "../evil": b"x"},
                        {"manifest.json": b'{"paceNotes": "plan", "version": 1}', "pace-notes.db": b""},
                        {"manifest.json": b'{"paceNotes": "backup", "version": 1}', "pace-notes.db": b"not sqlite at all"}):
            with tarfile.open(bad, "w:gz") as tar:
                for name, data in members.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            self.assertEqual(self.problem(self.panel.restore, bad).status, 400, list(members))
        self.assertFalse(os.path.isdir(os.path.join(self.folder.name, "backups")), "nothing kept for a refused file")

    def problem(self, call, *args):
        with self.assertRaises(pace_notes.Problem) as caught:
            call(*args)
        return caught.exception


class Sources(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = home = folder.name
        config = pace_notes.load_config(os.devnull + ".none")
        config.update(steam_logs=os.path.join(home, "none", "*.txt"), steam_localconfig=os.path.join(home, "none", "x.vdf"))
        for game in config["games"]:
            if game.get("save"):
                game["save"]["path"] = os.path.join(home, "none", "save.sav")
        self.panel = pace_notes.Panel(config, pace_notes.Store(":memory:"), os.path.join(home, "state", "timing.json"))
        self.addCleanup(self.panel.store.db.close)
        self.panel.home = home
        native = os.path.join(home, ".local", "share", "Steam", "steamapps")
        os.makedirs(native)
        with open(os.path.join(native, "libraryfolders.vdf"), "w") as fh:
            fh.write('"libraryfolders"\n{\n "0" { "path" "%s" }\n "1" { "path" "%s" }\n}\n'
                     % (os.path.join(home, ".local", "share", "Steam"), os.path.join(home, "drive", "SteamLibrary")))
        self.save = os.path.join(home, "drive", "SteamLibrary", imports.ACR_SAVE % "3917090")
        os.makedirs(os.path.dirname(self.save))
        with open(self.save, "wb") as fh:
            fh.write(b"GVAS" + test_damage.sound())
        logs = os.path.join(home, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam", "logs")
        os.makedirs(logs)
        with open(os.path.join(logs, "gameprocess_log.txt"), "w") as fh:
            fh.write("[2026-12-10 20:00:00] AppID 3917090 adding PID 100 as tracked process\n"
                     "[2026-12-10 21:30:00] AppID 3917090 no longer tracking PID 100\n")

    def test_found_in_another_library_and_in_flatpak_steam(self):
        doc = self.panel.sources()
        save, logs, played = doc["sources"]
        self.assertEqual((save["key"], save["from"], save["path"], save["ok"]), ("acr.save", "found", self.save, True))
        self.assertRegex(save["detail"], r"^\d+ stage records, latest ")
        self.assertEqual((logs["from"], logs["ok"], logs["detail"]), ("found", True, "1 log files, 1 sittings of these games, latest 10 Dec 2026"))
        self.assertEqual((played["ok"], played["detail"]), (False, "not found"))
        self.assertIn(os.path.join(self.home, "drive", "SteamLibrary"), doc["steam"]["libraries"])
        self.assertEqual(self.panel.source_path("acr.save"), self.save, "the importer reads that save")

    def test_path_set_on_page(self):
        wrong = os.path.join(self.home, "notes.sav")
        with open(wrong, "wb") as fh:
            fh.write(b"not a save")
        check = self.panel.set_source({"key": "acr.save", "path": wrong, "dry": True})
        self.assertEqual((check["ok"], check["detail"], check["from"]), (False, "not a save this panel reads", "page"))
        self.assertEqual(self.panel.sources()["sources"][0]["from"], "found", "a check changes nothing")
        kept = self.panel.set_source({"key": "acr.save", "path": wrong})["sources"][0]
        self.assertEqual((kept["from"], kept["path"], kept["ok"], kept["set"]), ("page", wrong, False, True), "a wrong path set here shows as wrong")
        back = self.panel.set_source({"key": "acr.save", "path": "auto"})["sources"][0]
        self.assertEqual((back["from"], back["ok"], back["set"]), ("found", True, False))
        self.panel.config["steam_logs"] = ""
        self.assertEqual(self.panel.sources()["sources"][1]["detail"], "off in the config", "an empty config path is no search")
        for body in ({"key": "dr2.save", "path": wrong}, {"key": "acr.save", "path": 5}):
            with self.assertRaises(pace_notes.Problem):
                self.panel.set_source(body)


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config = pace_notes.load_config(os.devnull + ".none")
        config["port"] = 0
        cls.folder = tempfile.TemporaryDirectory()
        cls.server = pace_notes.serve(config, os.path.join(cls.folder.name, "t.db"), None, watch=False)
        cls.port = cls.server.server_address[1]
        cls.server.panel.config["port"] = cls.port
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server.panel.store.db.close()
        cls.folder.cleanup()

    def ask(self, path, body=None, headers=None):
        request = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path))
        if body is not None:
            request.data = json.dumps(body).encode()
            request.add_header("X-Pace-Notes", "1")
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read() or b"null") if "json" in response.headers[
                    "Content-Type"] else response.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def test_round_trip(self):
        self.assertEqual(self.ask("/api/cars", {"game": "acr", "name": "Mini Cooper S"})[0], 201)
        self.assertEqual(self.ask("/api/stages", {"game": "acr", "name": "Munster"})[0], 201)
        status, run = self.ask("/api/runs", {"game": "acr", "car": "mini", "stage": "munster", "time": "6:01.5",
                                             "who": "script:test"})
        self.assertEqual((status, run["who"], run["time_ms"]), (201, "script:test", 361500))
        status, state = self.ask("/api/state")
        self.assertEqual((status, len(state["runs"])), (200, 1))
        self.assertTrue(self.ask("/api/state?rev=%d" % state["rev"])[1]["same"])
        self.assertEqual(self.ask("/api/status")[1]["runs"], 1)
        status, counted = self.ask("/api/runs/%d/counts" % run["id"], {"offs": 1, "rolls": "1", "note": "A tree near the end."})
        self.assertEqual((status, counted["offs"], counted["spins"], counted["rolls"], counted["note"]),
                         (200, 1, None, 1, "A tree near the end."))
        status, setup = self.ask("/api/setups", {"game": "acr", "car": "mini", "name": "Base", "values": {"Brake bias": "62 %"}, "at": run["at"] - 60})
        self.assertEqual((status, setup["values"], setup["in_use"], setup["runs"]), (201, [["Brake bias", "62 %"]], True, 1))
        self.assertEqual(self.ask("/api/setups/%d" % setup["id"], {"note": "First one."})[1]["note"], "First one.")
        self.assertEqual(self.ask("/api/setups/compare?game=acr&car=mini"), (200, []))
        self.assertEqual(self.ask("/api/setups/compare?car=mini")[0], 400)
        rally = self.ask("/api/rallies", {"game": "acr", "name": "Typed rally"})[1]
        self.assertEqual((rally["running"], self.ask("/api/rallies/%d/standings" % rally["id"])[0]), ([], 404))
        self.assertIsNone(self.ask("/api/runs/%d/setup" % run["id"], {"setup": "none"})[1]["setup"])
        self.assertEqual(self.ask("/api/runs/%d/setup" % run["id"], {"setup": "auto"})[1]["setup"], setup["id"])
        self.assertIsNone(self.ask("/api/setups/use", {"game": "acr", "car": "mini", "setup": "none"})[1]["setup"])
        self.assertEqual(self.ask("/api/setups/use", {"game": "acr", "car": "mini", "setup": "Wet"})[0], 404)
        status, counted = self.ask("/api/runs/%d/counts" % run["id"], {"spins": 0, "note": "No spin."})
        self.assertEqual((counted["offs"], counted["spins"], counted["note"]), (1, 0, "A tree near the end. No spin."))
        status, counted = self.ask("/api/runs/%d/counts" % run["id"], {"hits": 2})
        self.assertEqual((status, counted["hits"], counted["offs"]), (200, 2, 1), "a hit count beside the others")
        for body in ({}, {"note": "only words"}, {"offs": -1}, {"rolls": 1.5}):
            self.assertEqual(self.ask("/api/runs/%d/counts" % run["id"], body)[0], 400, body)
        self.assertEqual(self.ask("/api/runs/999/counts", {"offs": 1})[0], 404)
        self.assertEqual(self.ask("/api/delete", {"table": "runs", "id": run["id"]})[0], 200)

    def test_update_is_applied_from_the_page_only(self):
        class Fake:
            def __init__(self):
                self.asked = []

            def view(self):
                return {"kind": "checkout", "to": ""}

            def apply(self, body):
                self.asked.append(body.get("commit"))
                if body.get("commit") == "no":
                    raise pace_notes.update.Refused("a game is running", "update after the game closes")
                return {"to": "abc of 17 Dec", "restart_in": 2.0}

        page = {"Origin": "http://127.0.0.1:%d" % self.port}
        self.assertEqual(self.ask("/api/update", {"commit": "yes"}, page)[0], 403)
        fake = self.server.panel.updater = Fake()
        self.addCleanup(setattr, self.server.panel, "updater", None)
        self.assertEqual(self.ask("/api/update", {"commit": "yes"})[0], 403)
        self.assertEqual(self.ask("/api/update", {"commit": "yes"}, page), (202, {"to": "abc of 17 Dec", "restart_in": 2.0}))
        status, doc = self.ask("/api/update", {"commit": "no"}, page)
        self.assertEqual((status, doc["error"]), (409, "a game is running"))
        self.assertEqual(fake.asked, ["yes", "no"])
        state = self.ask("/api/state")[1]
        self.assertEqual(state["update"], {"kind": "checkout", "to": ""})
        self.assertEqual(self.ask("/api/state?rev=%d" % state["rev"])[1]["started"], state["started"])

    def test_large_answers_are_compressed_for_clients_that_take_it(self):
        request = urllib.request.Request("http://127.0.0.1:%d/app.js" % self.port, headers={"Accept-Encoding": "gzip"})
        with urllib.request.urlopen(request, timeout=5) as response:
            self.assertEqual(response.headers["Content-Encoding"], "gzip")
            self.assertEqual(gzip.decompress(response.read()), self.server.page_files["/app.js"])
        with urllib.request.urlopen("http://127.0.0.1:%d/app.js" % self.port, timeout=5) as response:
            self.assertEqual((response.headers["Content-Encoding"], response.read()), (None, self.server.page_files["/app.js"]))

    def test_refusals(self):
        status, doc = self.ask("/api/runs", {"game": "acr", "car": "none", "stage": "none", "time": "1:00"})
        self.assertEqual(status, 404)
        self.assertTrue(doc["error"] and doc["fix"])
        self.assertEqual(self.ask("/api/cars", {"game": "acr", "name": "x"}, {"X-Pace-Notes": "0"})[0], 403)
        self.assertEqual(self.ask("/api/cars", {"game": "acr", "name": "x"}, {"Origin": "http://other.example"})[0], 403)
        self.assertEqual(self.ask("/api/state", headers={"Host": "other.example"})[0], 403)
        self.assertEqual(self.ask("/api/nothing")[0], 404)

    def test_refused_body_is_not_a_next_request(self):
        inner = json.dumps({"game": "acr", "name": "Smuggled"}).encode()
        hidden = (b"POST /api/cars HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-Pace-Notes: 1\r\n"
                  b"Content-Type: application/json\r\nContent-Length: %d\r\n\r\n" % (self.port, len(inner))) + inner
        outer = (b"POST /api/cars HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nOrigin: http://other.example\r\n"
                 b"Content-Type: text/plain\r\nContent-Length: %d\r\n\r\n" % (self.port, len(hidden))) + hidden
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(outer)
            got = b""
            while True:
                part = sock.recv(65536)
                if not part:
                    break
                got += part
        self.assertEqual((got.count(b"HTTP/1.1 "), got.split(b" ", 2)[1]), (1, b"403"), "one answer, then the connection ends")
        names = [car["name"] for car in self.ask("/api/cars")[1]]
        self.assertNotIn("Smuggled", names)

    def test_storage_downloads_and_limit(self):
        folder = os.path.join(self.folder.name, "captures")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "acr-20261204-200000.pncap.gz"), "wb") as fh:
            fh.write(b"PNCAP test")
        status, doc = self.ask("/api/storage")
        self.assertEqual((status, doc["captures"]["files"][0]["name"]), (200, "acr-20261204-200000.pncap.gz"))
        request = urllib.request.Request("http://127.0.0.1:%d/api/storage/captures/acr-20261204-200000.pncap.gz" % self.port)
        with urllib.request.urlopen(request, timeout=5) as response:
            self.assertEqual((response.read(), response.headers["Content-Disposition"]),
                             (b"PNCAP test", 'attachment; filename="acr-20261204-200000.pncap.gz"'))
        self.assertEqual(self.ask("/api/storage/captures/t.db")[0], 404)
        status, doc = self.ask("/api/storage/limit", {"keep_mb": 100})
        self.assertEqual((status, doc["captures"]["keep_mb"]), (200, 100))
        with urllib.request.urlopen("http://127.0.0.1:%d/api/storage/backup" % self.port, timeout=5) as response:
            archive = response.read()
            self.assertTrue(response.headers["Content-Disposition"].startswith('attachment; filename="paceNotes-backup-'))
        restore = urllib.request.Request("http://127.0.0.1:%d/api/storage/restore" % self.port, data=archive,
                                         headers={"X-Pace-Notes": "1", "Content-Type": "application/gzip"})
        with urllib.request.urlopen(restore, timeout=10) as response:
            self.assertEqual(json.loads(response.read())["captures"], 0)

    def test_page_files(self):
        for path in ("/", "/app.js", "/app.css", "/look.js", "/api", "/timing"):
            self.assertEqual(self.ask(path)[0], 200, path)

    def test_response_headers(self):
        for path, page in (("/", True), ("/app.js", False), ("/api/state", False)):
            with urllib.request.urlopen("http://127.0.0.1:%d%s" % (self.port, path), timeout=5) as response:
                got = response.headers
            self.assertEqual((got["X-Frame-Options"], got["X-Content-Type-Options"], got["Referrer-Policy"],
                              got["Cross-Origin-Resource-Policy"]), ("DENY", "nosniff", "no-referrer", "same-origin"), path)
            policy = got["Content-Security-Policy"]
            self.assertEqual(policy is not None, page, path)
            if page:
                self.assertIn("frame-ancestors 'none'", policy)
                self.assertIn("script-src 'self'", policy)


if __name__ == "__main__":
    unittest.main()
