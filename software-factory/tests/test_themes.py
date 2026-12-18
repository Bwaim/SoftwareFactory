import re
from conftest import SF

WEB = SF / "lib" / "factory" / "web"
CSS = (WEB / "themes.css").read_text() if (WEB / "themes.css").exists() else ""
NEXTORIAN_DARK = ':root, [data-palette="nextorian"]'
NEXTORIAN_LIGHT = ':root[data-theme="light"], [data-palette="nextorian"][data-theme="light"]'
TOKENS = """bg top fg muted muted-strong soft column panel panel-line line raised done accent accent-hover link link-hover
brand-pink yellow err err-line err-bg ok active-bg active-fg active-dot approval-bg approval-fg approval-dot attn-bg attn-fg
attn-dot attn-line wait-bg wait-fg wait-dot neutral-fg paused-dot tab-on shadow bot-band bot-eye bot-hat bot-body bot-badge accent-fg check-fg banner-fg
pill-active-bg pill-active-fg pill-approval-bg pill-approval-fg pill-attn-bg pill-attn-fg pill-wait-bg pill-wait-fg
switch-track-off switch-knob-off switch-knob-on term-bg term-line term-cursor term-selection""".split()


def blocks():
    out = {}
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)):
        decls = dict((k.strip(), v.strip()) for k, v in (d.split(":", 1) for d in body.split(";") if ":" in d))
        out[" ".join(sel.split())] = {k[2:] if k.startswith("--") else k: v for k, v in decls.items()}
    return out


def _channels(color):
    return [int(color[i:i + 2], 16) for i in (1, 3, 5)]


def contrast(a, b):
    def lum(color):
        r, g, bl = (c / 255 for c in _channels(color))
        r, g, bl = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, bl))
        return 0.2126 * r + 0.7152 * g + 0.0722 * bl
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def blend(rgba, bg):
    alpha = int(rgba[7:9], 16) / 255
    mixed = [round(f * alpha + b * (1 - alpha)) for f, b in zip(_channels(rgba), _channels(bg))]
    return "#" + "".join(f"{c:02X}" for c in mixed)


def test_nextorian_blocks_define_every_token():
    b = blocks()
    for sel in (NEXTORIAN_DARK, NEXTORIAN_LIGHT):
        assert set(TOKENS) <= set(b[sel]) and "color-scheme" in b[sel]
        assert "font" not in b[sel]


def test_nextorian_keeps_todays_values():
    dark, light = blocks()[NEXTORIAN_DARK], blocks()[NEXTORIAN_LIGHT]
    assert dark["bg"] == "#1A1110" and dark["accent"] == "#C4005E" and dark["pill-active-bg"] == "#16331D"
    assert light["bg"] == "#F9F5F2" and light["accent"] == "#C4005E" and light["yellow"] == "#FECD40"
    assert light["switch-track-off"] == "#8C817D" and dark["switch-track-off"] == "#4A3B39"
    assert dark["banner-fg"] == light["banner-fg"] == "#1A1110"
    assert dark["term-bg"] == light["term-bg"] == "#0E0908" and dark["term-cursor"] == "#FF5AA5"
    assert dark["check-fg"] == light["check-fg"] == "#FFFFFF"


PRE_PAINT = """<script>
function applyStoredTheme() {
  var d = document.documentElement, t = null, p = null;
  try { t = localStorage.getItem("factory.theme"); p = localStorage.getItem("factory.palette"); } catch (e) {}
  if (t === "light") d.dataset.theme = "light"; else delete d.dataset.theme;
  if (["greyscale", "monochrome", "retropunk", "wachovsky"].indexOf(p) >= 0) d.dataset.palette = p; else delete d.dataset.palette;
}
applyStoredTheme();
</script>
<link rel="stylesheet" href="/static/themes.css">"""


def test_dashboard_applies_the_stored_theme_before_the_stylesheet():
    page = (WEB / "dashboard.html").read_text()
    head = page[:page.index("</head>")]
    assert PRE_PAINT in head and head.index(PRE_PAINT) < head.index("<style>")


def test_dashboard_has_no_inline_tokens_or_hard_coded_theme_colors():
    page = (WEB / "dashboard.html").read_text()
    assert ":root {" not in page and ':root[data-theme="light"]' not in page and "--bg:" not in page
    for rule in ["color: #FFFFFF", "color: #1A1110", "background: #FFFFFF", "border: solid #FFFFFF", "#0E0908", "#2E2322;"]:
        assert rule not in page.split("<style>")[1].split("</style>")[0], rule
    for text in ["color: var(--accent-fg)", "color: var(--banner-fg)", "background: var(--switch-knob-off)",
                 "background: var(--switch-track-off)", "background: var(--switch-knob-on)", "border: solid var(--check-fg)",
                 "background: var(--term-bg)", "var(--pill-active-bg)", "var(--pill-wait-fg)", "theme: liveTheme()"]:
        assert text in page, text
    assert "const LIVE_THEME" not in page


def test_editor_applies_the_stored_theme_before_the_stylesheet():
    page = (WEB / "editor.html").read_text()
    head = page[:page.index("</head>")]
    assert PRE_PAINT in head and head.index(PRE_PAINT) < head.index("<style>")
    assert ":root {" not in page and "--bg:" not in page and "color: #FFFFFF" not in page
    assert "color: var(--accent-fg)" in page


def test_editor_follows_theme_changes_from_other_tabs():
    page = (WEB / "editor.html").read_text()
    assert 'window.addEventListener("storage", (e) => { if (e.key === THEME_KEY || e.key === "factory.palette") { applyStoredTheme(); themeLabel(); } });' in page


NEW = ["greyscale", "monochrome", "retropunk", "wachovsky"]


def theme_blocks():
    b = blocks()
    for name in NEW:
        yield name, "dark", b[f'[data-palette="{name}"]']
        yield name, "light", b[f'[data-palette="{name}"][data-theme="light"]']


def test_new_themes_define_every_token():
    for name, mode, t in theme_blocks():
        assert set(TOKENS) <= set(t), (name, mode, set(TOKENS) - set(t))
        assert t["color-scheme"] == mode


def test_new_themes_use_the_approved_values():
    b = blocks()
    g, gl = b['[data-palette="greyscale"]'], b['[data-palette="greyscale"][data-theme="light"]']
    assert (g["bg"], g["accent"], gl["bg"], gl["accent"]) == ("#16181B", "#8A939D", "#F3F4F6", "#4A525B")
    m, ml = b['[data-palette="monochrome"]'], b['[data-palette="monochrome"][data-theme="light"]']
    assert (m["bg"], m["accent"], m["accent-fg"], ml["accent"], ml["accent-fg"]) == ("#000000", "#FFFFFF", "#000000", "#000000", "#FFFFFF")
    assert (m["switch-track-off"], ml["switch-track-off"]) == ("#595959", "#8C8C8C")
    r, rl = b['[data-palette="retropunk"]'], b['[data-palette="retropunk"][data-theme="light"]']
    # Copper refined: copper on graphite and off-white, teal links.
    assert (r["bg"], r["panel"], r["accent"], r["link"], rl["bg"], rl["accent"], rl["link"]) == ("#171514", "#272422", "#D9824A", "#5FC2C0", "#F6F2ED", "#A8501E", "#11706E")
    w, wl = b['[data-palette="wachovsky"]'], b['[data-palette="wachovsky"][data-theme="light"]']
    assert (w["accent"], w["accent-fg"], wl["accent"]) == ("#2FB58A", "#06100D", "#177A5C")


def all_blocks():
    b = blocks()
    yield "nextorian", "dark", b[NEXTORIAN_DARK]
    yield "nextorian", "light", b[NEXTORIAN_LIGHT]
    yield from theme_blocks()


def test_greyscale_and_monochrome_keep_a_neutral_waiting_pill():
    for name, mode, t in theme_blocks():
        if name in ("greyscale", "monochrome"):
            assert t["pill-wait-fg"] == t["fg"], (name, mode)


STATUS = {
    "dark": {
        "attn-dot": "#FF7A6B",
        "attn-bg": "#3D1614",
        "attn-fg": "#FF8F87",
        "approval-dot": "#F5BE2E",
        "approval-bg": "#3A2E0E",
        "approval-fg": "#FFD15C",
        "active-dot": "#26A042",
        "active-bg": "#16331D",
        "active-fg": "#6EE58A"
    },
    "light": {
        "attn-dot": "#B3170E",
        "attn-bg": "#FBE0DE",
        "attn-fg": "#9A1610",
        "approval-dot": "#957000",
        "approval-bg": "#FAF0D2",
        "approval-fg": "#6B4E00",
        "active-dot": "#1F8A3B",
        "active-bg": "#DFF3E4",
        "active-fg": "#16602A"
    }
}


def test_status_colours_are_the_same_in_every_theme():
    """Red needs you, amber waits for your approval, green runs: one set for dark modes, one for light modes, in every palette."""
    for name, mode, t in all_blocks():
        for key, value in STATUS[mode].items():
            assert t[key] == value, (name, mode, key)
        for s in ("active", "approval", "attn"):
            assert t[f"pill-{s}-bg"] == t[f"{s}-bg"] and t[f"pill-{s}-fg"] == t[f"{s}-fg"], (name, mode, s)


def test_status_colours_stand_out_in_every_theme():
    for name, mode, t in all_blocks():
        for s in ("active", "approval", "attn"):
            for surface in ("bg", "top", "panel"):
                assert contrast(t[f"{s}-dot"], t[surface]) >= 3, (name, mode, s, surface)
            assert contrast(t[f"{s}-fg"], t[f"{s}-bg"]) >= 4.5, (name, mode, s)
        # Red and green differ in lightness too, for people who do not tell them apart by hue.
        assert contrast(t["attn-dot"], t["active-dot"]) >= 1.3, (name, mode)


def test_retropunk_and_wachovsky_status_pills_use_their_status_colours():
    for name, mode, t in theme_blocks():
        if name not in ("retropunk", "wachovsky"):
            continue
        for pill, status in (("wait", "wait"),):
            assert t[f"pill-{pill}-bg"] == t[f"{status}-bg"] and t[f"pill-{pill}-fg"] == t[f"{status}-fg"], (name, mode, pill)


def test_everyday_readability():
    """Field and button edges stand out from the card; in light modes, small grey text and the paused dot have margin."""
    for name, mode, t in all_blocks():
        assert contrast(t["line"], t["panel"]) >= 3, (name, mode, "line")
        if mode == "light":
            assert contrast(t["muted"], t["column"]) >= 5.5, (name, mode, "muted")
            assert contrast(t["paused-dot"], t["panel"]) >= 4.5, (name, mode, "paused-dot")


def test_contrast_rules():
    for name, mode, t in theme_blocks():
        for fg in ("fg", "muted", "link"):
            for bg in ("bg", "top", "column", "panel"):
                assert contrast(t[fg], t[bg]) >= 4.5, (name, mode, fg, bg)
        for bg in ("accent", "accent-hover"):
            assert contrast(t["accent-fg"], t[bg]) >= 4.5, (name, mode, bg)
        assert contrast(t["banner-fg"], t["yellow"]) >= 4.5, (name, mode)
        assert contrast(t["pill-active-fg"], t["pill-active-bg"]) >= 4.5, (name, mode)
        assert contrast(t["check-fg"], t["active-dot"]) >= 3, (name, mode)
        # Every other text color, on every surface it can sit on (spec: "checks every remaining pair").
        for fg in ("muted-strong", "soft", "neutral-fg", "link-hover", "tab-on", "brand-pink", "err", "ok"):
            for bg in ("bg", "top", "column", "panel", "raised"):
                assert contrast(t[fg], t[bg]) >= 4.5, (name, mode, fg, bg)
        for fg, bg in (("err", "err-bg"), ("active-fg", "active-bg"), ("approval-fg", "approval-bg"),
                       ("attn-fg", "attn-bg"), ("wait-fg", "wait-bg"), ("fg", "raised"), ("fg", "done"), ("fg", "err-bg")):
            assert contrast(t[fg], t[bg]) >= 4.5, (name, mode, fg, bg)
        # Terminal text (#E6DFDC) stays readable on the selection, composited over the terminal background.
        assert contrast("#E6DFDC", blend(t["term-selection"], t["term-bg"])) >= 4.5, (name, mode)
    b = blocks()
    for name, mode, t in [*theme_blocks(), ("nextorian", "dark", b[NEXTORIAN_DARK]), ("nextorian", "light", b[NEXTORIAN_LIGHT])]:
        assert contrast(t["switch-knob-off"], t["switch-track-off"]) >= 3, (name, mode)
        assert contrast(t["switch-knob-on"], t["accent"]) >= 3, (name, mode)


def test_current_step_mark_differs_from_done_and_approval_dots():
    # The current step is filled with --brand-pink, done steps with --active-dot (dashboard .steps).
    for name, mode, t in theme_blocks():
        assert t["brand-pink"] not in (t["active-dot"], t["approval-dot"]), (name, mode)


def test_the_logo_follows_the_theme():
    b = blocks()
    # Nextorian keeps the brand colours of the logo; each other palette sets its own.
    for sel in (NEXTORIAN_DARK, NEXTORIAN_LIGHT):
        assert (b[sel]["bot-hat"], b[sel]["bot-body"], b[sel]["bot-badge"]) == ("#C4005E", "#673888", "#FECD40")
    for page in ("dashboard.html", "editor.html"):
        html = (WEB / page).read_text()
        symbol = html[html.index('<symbol id="captain-bot"'):html.index("</symbol>")]
        assert symbol.count('fill="var(--bot-hat)"') == 3 and 'fill="var(--bot-body)"' in symbol and 'fill="var(--bot-badge)"' in symbol
        assert "#C4005E" not in symbol and "#673888" not in symbol and "#FECD40" not in symbol


def test_only_warm_palettes_keep_a_gold_badge():
    b = blocks()
    for sel, body in b.items():
        if "greyscale" in sel or "wachovsky" in sel:
            assert body["bot-badge"] not in (body["yellow"], "#FECD40"), sel
