"""Every palette of look.js: text contrast, ramp order, and separation under the colour vision each mode is for."""
import json
import math
import os
import re
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEEN = {
    "protan": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "deutan": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
    "tritan": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602), (0.004733, 0.691367, 0.303900)),
}
MODES = {"standard": (None,), "redgreen": ("protan", "deutan"), "blueyellow": ("tritan",)}


def linear(colour):
    """Linear red, green and blue of a colour such as #1f55d8."""
    parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts]


def contrast(one, other):
    """Contrast ratio of two colours, from 1 to 21."""
    light = sorted((0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in (linear(one), linear(other))), reverse=True)
    return (light[0] + 0.05) / (light[1] + 0.05)


def oklab(rgb):
    r, g, b = rgb
    l, m, s = (math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b),
               math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b),
               math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b))
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def apart(one, other, kind=None):
    """How far apart two colours look, as 100 times their distance in Oklab, for a kind of colour vision."""
    seen = []
    for colour in (one, other):
        rgb = linear(colour)
        if kind:
            rgb = [max(0.0, min(1.0, sum(row[i] * rgb[i] for i in range(3)))) for row in SEEN[kind]]
        seen.append(oklab(rgb))
    return 100 * math.dist(*seen)


class Palettes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(HERE, "look.js"), encoding="utf-8") as fh:
            cls.table = json.loads(re.search(r"/\* palettes \*/(.*?)/\* end palettes \*/", fh.read(), re.S).group(1))
        with open(os.path.join(HERE, "app.css"), encoding="utf-8") as fh:
            cls.css = fh.read()

    def test_known_values_of_the_measures(self):
        self.assertAlmostEqual(contrast("#ffffff", "#000000"), 21.0, places=3)
        self.assertAlmostEqual(contrast("#161514", "#e8590c"), 5.09, places=2)
        for kind, want in (("protan", 15.160), ("deutan", 3.778), ("tritan", 30.102), (None, 27.875)):
            self.assertAlmostEqual(apart("#1a7f37", "#b42318", kind), want, places=2)

    def test_surfaces_match_the_stylesheet(self):
        light, dark = self.css.split("@media (prefers-color-scheme:dark)")[0], self.css.split(':root[data-theme="dark"]')[1]
        for scheme, block in (("light", light), ("dark", dark)):
            got = self.table["schemes"][scheme]
            for key, name in (("page", "--surface-1"), ("plate", "--surface-2"), ("ink", "--text-primary")):
                self.assertEqual(re.search(name + r":(#[0-9a-f]{6})", block).group(1), got[key], (scheme, key))

    def test_every_palette(self):
        table = self.table
        for look_name, look in table["looks"].items():
            self.assertGreaterEqual(contrast(look["glow"], table["schemes"]["dark"]["strip"]), 4.5, look_name)
            self.assertEqual(len(look["stripes"]), 3)
            for scheme, ground in table["schemes"].items():
                tone, where = look[scheme], "%s %s" % (look_name, scheme)
                self.assertGreaterEqual(contrast(tone["lamp_ink"], tone["lamp"]), 4.5, where)
                self.assertGreaterEqual(contrast(tone["series"], ground["plate"]), 3.0, where)
                light = [oklab(linear(colour))[0] for colour in tone["heat"]]
                self.assertEqual(light, sorted(light, reverse=scheme == "light"), where + ": ramp runs one way")
                self.assertTrue(all(abs(a - b) >= 0.06 for a, b in zip(light, light[1:])), where + ": ramp steps")
                for vision_name, kinds in MODES.items():
                    seen = table["visions"][vision_name].get(scheme) or tone
                    line = ground["ink"] if vision_name != "standard" else tone["series"]
                    where = "%s %s %s" % (look_name, scheme, vision_name)
                    for colour in (seen["good"], seen["bad"]):
                        self.assertGreaterEqual(min(contrast(colour, ground["page"]), contrast(colour, ground["plate"])), 4.5, where)
                    pairs = [(seen["good"], seen["bad"])]
                    if vision_name != "standard":
                        pairs += [(seen["good"], line), (seen["bad"], line)]
                    for one, other in pairs:
                        self.assertGreaterEqual(min(apart(one, other, kind) for kind in kinds), 15, where)


if __name__ == "__main__":
    unittest.main()
