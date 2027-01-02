import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import decode  # noqa: E402
import names_dr2  # noqa: E402


def dr2_packet(**values):
    f = [0.0] * 66
    for index, value in values.items():
        f[int(index[1:])] = value
    return struct.pack("<66f", *f)


def page(letter, body):
    return b"PNSM" + letter + b"\x01" + struct.pack("<HI", len(body), 7) + body


class Dr2Names(unittest.TestCase):
    def test_stage_by_length_and_start(self):
        self.assertEqual(names_dr2.stage(11507.44, -4415.1), ("Hawkes Bay, New Zealand", "Te Awanga Forward"))
        self.assertEqual(names_dr2.stage(11435.51, 160.0), ("Powys, United Kingdom", "Bronfelen"))
        self.assertEqual(names_dr2.stage(11435.51, -550.0), ("Powys, United Kingdom", "River Severn Valley"))
        self.assertIsNone(names_dr2.stage(11435.51), "two stages have this length")
        self.assertIsNone(names_dr2.stage(123.0, 0.0))

    def test_car_by_engine_and_gears(self):
        self.assertEqual(names_dr2.cars(7000, 800, 4), ["Mini Cooper S"])
        self.assertEqual(names_dr2.cars(8500, 1600, 5), ["Lancia Delta S4 RX", "Lancia Delta S4", "Peugeot 208 R2"])
        self.assertEqual(names_dr2.cars(7000, 800, 5), [])

    def test_cars_of_one_engine_by_place_and_driven_wheels(self):
        engine, rally = (8500, 1600, 5), "Hawkes Bay, New Zealand"
        self.assertEqual(names_dr2.cars(*engine, "Rallycross, Norway"), ["Lancia Delta S4 RX"])
        self.assertEqual(names_dr2.cars(*engine, rally), ["Lancia Delta S4", "Peugeot 208 R2"])
        self.assertEqual(names_dr2.cars(*engine, rally, "awd"), ["Lancia Delta S4"])
        self.assertEqual(names_dr2.cars(*engine, rally, "fwd"), ["Peugeot 208 R2"])
        self.assertEqual(names_dr2.cars(*engine, "USA", "awd"), ["Lancia Delta S4 RX", "Lancia Delta S4"], "cars of every class drive there")
        self.assertEqual(names_dr2.cars(7500, 1700, 5, rally, "awd"), ["Mitsubishi Lancer Evo X", "Peugeot 208 T16"])
        self.assertEqual(names_dr2.cars(7000, 800, 4, "Rallycross, Norway", "rwd"), ["Mini Cooper S"], "a car alone keeps its name")
        self.assertLessEqual(set(names_dr2.DRIVES), {row[3] for row in names_dr2.CARS})

    def test_tables_are_whole(self):
        self.assertGreater(len(names_dr2.STAGES), 150)
        self.assertGreater(len(names_dr2.CARS), 70)
        for length, start, where, name in names_dr2.STAGES:
            self.assertTrue(length > 500 and where and name and isinstance(start, float), name)


class Dr2(unittest.TestCase):
    def test_fields(self):
        r = decode.dr2(dr2_packet(f1=83.5, f2=1500.0, f7=25.0, f29=0.8, f31=0.1, f33=3.0, f37=650.0, f61=6000.0))
        self.assertAlmostEqual(r["speed_kmh"], 90.0, places=3)
        self.assertEqual((r["gear"], round(r["rpm"]), r["stage_time"]), ("3", 6207, 83.5))
        self.assertAlmostEqual(r["progress"], 0.25)
        self.assertEqual(decode.dr2(dr2_packet(f33=-1.0))["gear"], "R")

    def test_wheel_speeds(self):
        self.assertEqual(decode.dr2(dr2_packet(f25=10.0, f26=20.0, f27=25.0, f28=30.0))["wheels"], (36.0, 72.0, 90.0, 108.0))
        self.assertIsNone(decode.dr2(dr2_packet(f7=25.0))["wheels"])

    def test_suspension(self):
        self.assertEqual(decode.dr2(dr2_packet(f17=-20.0, f18=-5.0, f19=-12.0, f20=-30.0))["suspension"], (-20.0, -5.0, -12.0, -30.0))
        self.assertIsNone(decode.dr2(dr2_packet(f7=25.0))["suspension"])

    def test_finish_and_car_figures(self):
        on_stage = decode.dr2(dr2_packet(f1=83.5, f2=1500.0, f59=0.0, f60=1.0, f61=6000.0, f63=733.0, f64=83.8, f65=4.0))
        self.assertEqual((on_stage["finished_s"], on_stage["gears"]), (None, 4))
        self.assertEqual((round(on_stage["max_rpm"]), round(on_stage["idle_rpm"])), (7000, 800))
        self.assertEqual(decode.dr2(dr2_packet(f48=3.0))["sector"], 3, "sectors passed on the stage")
        self.assertIsNone(decode.dr2(dr2_packet(f48=-1.0))["sector"])
        done = decode.dr2(dr2_packet(f2=6000.1, f59=1.0, f60=1.0, f61=6000.0, f62=640.0378))
        self.assertAlmostEqual(done["finished_s"], 640.0378, places=3)
        between = decode.dr2(dr2_packet())
        self.assertEqual((between["finished_s"], between["length"], between["stage_time"]), (None, None, 0.0))

    def test_refuses(self):
        self.assertIsNone(decode.dr2(b"\0" * 100), "a packet without extradata 3 is too short")
        self.assertIsNone(decode.dr2(dr2_packet(f29=7.0)), "throttle above one means a wrong position")


class Acr(unittest.TestCase):
    def test_fields(self):
        physics = struct.pack("<ifffiiff", 10, 0.5, 0.0, 30.0, 4, 5200, -0.2, 101.5) + b"\0" * 64
        graphics = bytearray(400)
        struct.pack_into("<ii", graphics, 0, 3, 2)
        struct.pack_into("<i", graphics, 140, 61234)
        struct.pack_into("<f", graphics, 156, 2100.0)
        r = decode.acr(page(b"p", physics), page(b"g", bytes(graphics)))
        self.assertEqual((r["gear"], r["rpm"], r["status"], r["stage_time"]), ("3", 5200, "live", 61.234))
        self.assertAlmostEqual(r["speed_kmh"], 101.5, places=3)

    def test_slip_and_tilt(self):
        body = bytearray(260)
        struct.pack_into("<ifffiiff", body, 0, 10, 0.5, 0.0, 30.0, 4, 5200, -0.2, 72.0)
        struct.pack_into("<fff", body, 32, -10.0, 0.0, 17.32)
        struct.pack_into("<fff", body, 208, 0.5236, 0.2, -1.9)
        r = decode.acr(page(b"p", bytes(body)), None)
        self.assertAlmostEqual(r["slip"], 0.0, delta=0.1, msg="heading 30 degrees, travelling 30 degrees")
        self.assertAlmostEqual(r["tilt"], 108.5, delta=0.1, msg="rolled past the car's side")
        struct.pack_into("<fff", body, 208, 0.5236 + 3.1416, 0.0, 0.0)
        self.assertAlmostEqual(decode.acr(page(b"p", bytes(body)), None)["slip"], 180.0, delta=0.1)
        struct.pack_into("<fff", body, 32, 0.5, 0.0, 0.5)
        self.assertIsNone(decode.acr(page(b"p", bytes(body)), None)["slip"], "no slip below 2 m/s")
        self.assertIsNone(decode.acr(page(b"p", bytes(body[:200])), None)["tilt"], "a short page has no tilt")

    def test_blank_page_of_paused_game(self):
        r = decode.acr(page(b"p", struct.pack("<i", 77) + bytes(256)), None)
        self.assertTrue(r["blank"], "zeros after the packet count")
        self.assertEqual((r["tilt"], r["heading"]), (None, None), "and no attitude to read from them")
        body = bytearray(260)
        struct.pack_into("<ifffii", body, 0, 78, 0.0, 0.0, 30.0, 1, 900)
        self.assertFalse(decode.acr(page(b"p", bytes(body)), None)["blank"])

    def test_jolt(self):
        body = bytearray(96)
        struct.pack_into("<fff", body, 44, 3.0, -4.0, 12.0)
        self.assertAlmostEqual(decode.acr_jolt(page(b"p", bytes(body))), 13.0, places=4)
        self.assertIsNone(decode.acr_jolt(page(b"p", bytes(body[:50]))), "a page that ends before it")
        struct.pack_into("<f", body, 44, float("nan"))
        self.assertIsNone(decode.acr_jolt(page(b"p", bytes(body))))

    def test_aids(self):
        body = bytearray(300)
        struct.pack_into("<ifffiiff", body, 0, 10, 0.5, 0.0, 30.0, 4, 5200, 0.0, 90.0)
        struct.pack_into("<i", body, 264, 1)
        self.assertEqual(decode.acr_aids(page(b"p", bytes(body))), {"auto"})
        struct.pack_into("<f", body, 204, 1.0)
        struct.pack_into("<f", body, 252, 1.0)
        struct.pack_into("<i", body, 264, 0)
        self.assertEqual(decode.acr_aids(page(b"p", bytes(body))), {"tcs", "abs", "manual"})
        self.assertEqual(decode.acr_aids(page(b"p", bytes(300))), set(), "a blank page of a paused game says nothing")
        self.assertEqual(decode.acr_aids(page(b"p", bytes(body[:260]))), set(), "a page that ends before them")

    def test_air_temperature(self):
        body = bytearray(300)
        struct.pack_into("<ifffiiff", body, 0, 10, 0.5, 0.0, 30.0, 4, 5200, 0.0, 90.0)
        struct.pack_into("<f", body, 288, 268.37)
        self.assertAlmostEqual(decode.acr(page(b"p", bytes(body)), None)["air_c"], -4.78, places=2)
        self.assertIsNone(decode.acr(page(b"p", bytes(body[:290])), None)["air_c"], "a page that ends before it")
        struct.pack_into("<f", body, 288, 0.0)
        self.assertIsNone(decode.acr(page(b"p", bytes(body)), None)["air_c"], "a value that is no temperature")
        self.assertIsNone(decode.acr(page(b"p", bytes(300)), None)["air_c"], "a blank page of a paused game")

    def test_clock_text(self):
        physics = struct.pack("<ifffiiff", 10, 0.5, 0.0, 30.0, 4, 5200, -0.2, 101.5) + b"\0" * 64
        graphics = bytearray(400)
        graphics[12:12 + 18] = "02:14.017".encode("utf-16-le")
        struct.pack_into("<f", graphics, 156, 2100.0)
        r = decode.acr(page(b"p", physics), page(b"g", bytes(graphics)))
        self.assertAlmostEqual(r["stage_time"], 134.017, places=3)
        self.assertIsNone(r["status"], "a status field left at zero is not read as off")

    def test_refuses(self):
        physics = struct.pack("<ifffiiff", 10, 3.0, 0.0, 30.0, 4, 5200, 0.0, 50.0) + b"\0" * 64
        self.assertIsNone(decode.acr(page(b"p", physics), None))
        self.assertIsNone(decode.acr(None, None))


class Dr2Attitude(unittest.TestCase):
    def test_slip_and_tilt(self):
        flat = dict(f7=20.0, f8=0.0, f10=20.0, f11=-1.0, f16=1.0)
        r = decode.dr2(dr2_packet(**flat))
        self.assertEqual((round(r["slip"], 3), round(r["tilt"], 3)), (0.0, 0.0))
        r = decode.dr2(dr2_packet(**dict(flat, f8=20.0, f10=0.0)))
        self.assertAlmostEqual(r["slip"], 90.0, places=3)
        on_side = dict(flat, f11=0.0, f12=1.0)
        self.assertAlmostEqual(decode.dr2(dr2_packet(**on_side))["tilt"], 90.0, places=3)
        upside_down = dict(flat, f11=1.0)
        self.assertAlmostEqual(decode.dr2(dr2_packet(**upside_down))["tilt"], 180.0, places=3)
        self.assertIsNone(decode.dr2(dr2_packet(f7=20.0))["tilt"], "no direction vectors, as in a menu")


class Live(unittest.TestCase):
    def test_live_values(self):
        import socket
        import time
        import telemetry
        config = {"games": [{"id": "dr2", "name": "D", "telemetry": {"kind": "udp", "port": 0}},
                            {"id": "acr", "name": "A", "telemetry": {"kind": "udp", "port": 0}}], "telemetry": {}}
        t = telemetry.Telemetry(config, None, ".")
        for listener in t.listeners.values():
            listener.start()
        for listener in t.listeners.values():
            self.addCleanup(listener.sock.close)
            self.addCleanup(setattr, listener, "fault", "stopped")
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sender.sendto(dr2_packet(f7=10.0, f33=2.0), ("127.0.0.1", t.listeners["dr2"].port))
        sender.close()
        deadline = time.time() + 3
        while not t.listeners["dr2"].packets and time.time() < deadline:
            time.sleep(0.02)
        found = t.live()
        self.assertEqual(list(found), ["dr2"], "a game that sent nothing is left out")
        self.assertEqual(found["dr2"]["reading"]["gear"], "2")


def static_page(car, place):
    body = bytearray(400)
    body[68:68 + 2 * len(car)] = car.encode("utf-16-le")
    body[134:134 + 2 * len(place)] = place.encode("utf-16-le")
    return page(b"s", bytes(body))


class AcrNames(unittest.TestCase):
    def test_car_and_place_from_static_page(self):
        self.assertEqual(decode.acr_names(static_page("Mini Cooper S 1275", "Wales Banc Gwyn")),
                         ("Mini Cooper S 1275", "Wales Banc Gwyn"))
        self.assertEqual(decode.acr_names(static_page("Alpine A110", "")), ("Alpine A110", None))
        self.assertIsNone(decode.acr_names(static_page("", "")), "a menu names nothing")
        self.assertIsNone(decode.acr_names(page(b"s", b"\0" * 100)), "a short page names nothing")
        self.assertIsNone(decode.acr_names(None))


if __name__ == "__main__":
    unittest.main()
