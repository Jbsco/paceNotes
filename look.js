// Sets the page's colours from three choices kept in the browser: scheme, colours and colour vision.
(() => {
  const PALETTES = /* palettes */ {
    "schemes": {
      "light": {"page": "#ecebe6", "plate": "#f6f5f1", "ink": "#161514", "strip": "#121110"},
      "dark": {"page": "#1c1b19", "plate": "#262522", "ink": "#efeee8", "strip": "#121110"}
    },
    "looks": {
      "amber": {
        "name": "Amber", "glow": "#ff8a2a", "stripes": ["#f2b700", "#e8590c", "#c8281e"],
        "light": {"series": "#d2600f", "lamp": "#e8590c", "lamp_ink": "#161514",
                  "heat": ["#dd9050", "#cf6c22", "#ab4d0c", "#733107"], "good": "#197a35", "bad": "#b42318"},
        "dark": {"series": "#e87619", "lamp": "#ff7a1a", "lamp_ink": "#1c1b19",
                 "heat": ["#7e4217", "#b25a12", "#e87619", "#ffb376"], "good": "#3fb950", "bad": "#f97066"}
      },
      "green": {
        "name": "Green", "glow": "#1bcb95", "stripes": ["#12b5a6", "#8a63e0", "#e23d96"],
        "light": {"series": "#069e72", "lamp": "#14a679", "lamp_ink": "#161514",
                  "heat": ["#49bc91", "#16a377", "#06805c", "#08553c"], "good": "#376e00", "bad": "#b32517"},
        "dark": {"series": "#06b583", "lamp": "#03c38e", "lamp_ink": "#1c1b19",
                 "heat": ["#006447", "#078b64", "#06b583", "#74deb3"], "good": "#73d41d", "bad": "#f2716a"}
      },
      "blue": {
        "name": "Blue", "glow": "#67b3fe", "stripes": ["#3565c9", "#58b0e8", "#d2281e"],
        "light": {"series": "#1d89e4", "lamp": "#0390f6", "lamp_ink": "#161514",
                  "heat": ["#65a9ee", "#368fe1", "#166fba", "#0b497d"], "good": "#1e7729", "bad": "#b32517"},
        "dark": {"series": "#359efd", "lamp": "#55abfe", "lamp_ink": "#1c1b19",
                 "heat": ["#225789", "#2879c2", "#359efd", "#9bcbfd"], "good": "#45ba50", "bad": "#f2716a"}
      },
      "tricolore": {
        "name": "Tricolore", "glow": "#ff6a5c", "stripes": ["#009246", "#f4f3ee", "#d2281e"],
        "light": {"series": "#161514", "lamp": "#c8281e", "lamp_ink": "#ffffff",
                  "heat": ["#f57a6f", "#e3544b", "#bb3631", "#811d1a"], "good": "#1e7729", "bad": "#b32517"},
        "dark": {"series": "#efeee8", "lamp": "#d23a2c", "lamp_ink": "#ffffff",
                 "heat": ["#8e302a", "#c5433b", "#fd5b52", "#fdafa6"], "good": "#45ba50", "bad": "#f2716a"}
      }
    },
    "visions": {
      "standard": {"name": "Standard"},
      "redgreen": {"name": "Red-green", "light": {"good": "#1f55d8", "bad": "#a34a00"},
                   "dark": {"good": "#6c98ff", "bad": "#f9ad26"}},
      "blueyellow": {"name": "Blue-yellow", "light": {"good": "#00705a", "bad": "#c92516"},
                     "dark": {"good": "#3fd6c6", "bad": "#f3562e"}}
    }
  } /* end palettes */;
  const KEYS = { scheme: ["system", "light", "dark"], look: Object.keys(PALETTES.looks), vision: Object.keys(PALETTES.visions) };
  const system = matchMedia("(prefers-color-scheme: dark)");
  const chosen = {};
  const read = (key) => {
    let value = chosen[key];
    if (value === undefined) {
      try { value = localStorage.getItem("pn-" + key); } catch (error) { value = null; }
    }
    return KEYS[key].includes(value) ? value : KEYS[key][0];
  };
  function apply() {
    const root = document.documentElement, scheme = read("scheme");
    const look = PALETTES.looks[read("look")], vision = PALETTES.visions[read("vision")];
    if (scheme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", scheme);
    const now = scheme === "system" ? (system.matches ? "dark" : "light") : scheme;
    const tone = look[now], seen = vision[now] || tone, strip = vision.dark || look.dark;
    const colours = {
      "--series-1": vision[now] ? PALETTES.schemes[now].ink : tone.series, "--lamp": tone.lamp, "--lamp-ink": tone.lamp_ink,
      "--glow": look.glow, "--good": seen.good, "--bad": seen.bad, "--live-good": strip.good, "--live-bad": strip.bad,
    };
    tone.heat.forEach((colour, i) => { colours["--heat-" + (i + 1)] = colour; });
    look.dark.heat.forEach((colour, i) => { colours["--live-heat-" + (i + 1)] = colour; });
    look.stripes.forEach((colour, i) => { colours["--stripe-" + (i + 1)] = colour; });
    for (const [name, colour] of Object.entries(colours)) root.style.setProperty(name, colour);
  }
  system.addEventListener("change", apply);
  window.Look = {
    palettes: PALETTES, keys: KEYS, read, apply,
    set(key, value) {
      chosen[key] = value;
      apply();
      try { localStorage.setItem("pn-" + key, value); } catch (error) { return; }
    },
  };
  apply();
})();
