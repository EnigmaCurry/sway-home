#!/usr/bin/env python3
"""volpop -- a waybar volume dropdown with pinned per-stream sliders.

One long-lived process (GApplication single instance). Running `volpop`
again toggles the dropdown; `volpop --daemon` starts it hidden so pinned
volumes are enforced from login. Under home-manager that daemon is
volpop.service, which is restarted whenever an upgrade changes volpop.

The dropdown shows the default output/input and the pinned streams. Other
playing streams sit behind a disclosure line ("N other streams") that folds
back up each time the dropdown closes.

A pin is (application name, optional title substring). Its slider stays in
the dropdown whether or not a matching stream is playing, and its volume is
re-applied whenever a matching stream appears -- which is what makes
"this Firefox tab" stick, since Firefox makes a new stream (named after the
tab title) each time a tab starts playing.

Two outputs can be declared as the "headphones" and the "speakers" (set once,
from the settings button at the bottom of the dropdown). Each pin then
gets a button that flips its streams between the two; the choice is kept
with the pin and re-applied like its volume.

The default input works the same way, with a "headset" and a "desk mic".

Pins live in ~/.config/volpop/pins.json, device roles in outputs.json,
the theme (default, or "matrix") in settings.json.
"""

import json
import math
import os
import random
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("PangoCairo", "1.0")
import cairo  # noqa: E402
from gi.repository import (  # noqa: E402
    Gdk,
    Gio,
    GLib,
    Gtk,
    GtkLayerShell,
    Pango,
    PangoCairo,
)

import pulsectl  # noqa: E402

APP_ID = "com.enigmacurry.volpop"
PINS_FILE = os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
    "volpop",
    "pins.json",
)
ROLES_FILE = os.path.join(os.path.dirname(PINS_FILE), "outputs.json")
SETTINGS_FILE = os.path.join(os.path.dirname(PINS_FILE), "settings.json")
# Set by the nix wrapper when built from a local sway-home checkout
# (`admin dev-test`) rather than a pinned revision.
DEV = bool(os.environ.get("VOLPOP_DEV"))
EPSILON = 0.006  # volumes closer than this are "the same"

# role -> (icon, label)
ROLES = {
    "headphones": ("audio-headphones-symbolic", "Headphones"),
    "speakers": ("audio-speakers-symbolic", "Speakers"),
}

# The default look: the desktop's GTK theme, plus a little layout.
CSS_DEFAULT = b"""
#volpop-panel {
    background-color: @theme_bg_color;
    border: 1px solid alpha(@theme_fg_color, 0.25);
    border-radius: 8px;
}
#volpop-panel.dev { border: 2px solid @warning_color; }
#volpop-panel .dev-banner {
    background-color: @warning_color;
    color: @theme_bg_color;
    font-weight: bold;
    font-size: 0.8em;
    border-radius: 4px;
    padding: 1px 6px;
}
#volpop-panel .section {
    font-weight: bold;
    font-size: 0.85em;
    opacity: 0.6;
    margin-top: 6px;
}
#volpop-panel .idle { opacity: 0.55; }
#volpop-panel button.master-mute { padding: 0 6px; font-size: 0.85em; }
#volpop-panel button.master-mute.on { color: @error_color; font-weight: bold; }
#volpop-panel button.disclosure { padding: 2px 0; margin-top: 4px; opacity: 0.7; }
#volpop-panel button.disclosure:hover { opacity: 1; }
#volpop-panel button.flat { min-width: 24px; min-height: 24px; padding: 2px; }
"""

# The "matrix" look: a phosphor-green terminal. This process is only ever
# the dropdown, so the rules are global -- they also reach the popovers,
# combo menus and tooltips, which are not descendants of the panel.
FONT = "JetBrainsMono Nerd Font, DejaVu Sans Mono, monospace"
BG = (0.0, 0.035, 0.012)  # panel background, drawn by Rain
CSS_MATRIX = b"""
@define-color mx #00ff66;
@define-color mx_fg #a6ffbd;
@define-color mx_bg #010904;
@define-color mx_red #ff3355;
@define-color mx_amber #ffb000;

* {
    font-family: "JetBrainsMono Nerd Font", "DejaVu Sans Mono", monospace;
    text-shadow: none;
    -gtk-icon-shadow: none;
}
label, image { color: @mx_fg; }

/* The background (and the rain on it) is painted by Rain.draw. */
#volpop-panel {
    background: none;
    border: 1px solid alpha(@mx, 0.7);
    border-radius: 3px;
    box-shadow: inset 0 0 28px alpha(@mx, 0.10);
}
#volpop-panel.dev { border-color: @mx_amber; }
.dev-banner {
    background-color: alpha(@mx_amber, 0.9);
    color: @mx_bg;
    font-weight: bold;
    font-size: 0.8em;
    border-radius: 1px;
    padding: 1px 6px;
}
.section {
    color: @mx;
    font-weight: bold;
    font-size: 0.85em;
    letter-spacing: 1px;
    text-shadow: 0 0 6px alpha(@mx, 0.75);
    box-shadow: inset 0 -1px alpha(@mx, 0.28);
    padding-bottom: 2px;
    margin-top: 8px;
    margin-bottom: 2px;
}
.idle { opacity: 0.5; }
.value { color: @mx; text-shadow: 0 0 5px alpha(@mx, 0.6); }

button {
    background-image: none;
    background-color: alpha(@mx, 0.07);
    color: @mx_fg;
    border: 1px solid alpha(@mx, 0.38);
    border-radius: 2px;
    box-shadow: none;
    outline-color: alpha(@mx, 0.5);
    transition: all 120ms ease-out;
}
button:hover {
    background-color: alpha(@mx, 0.20);
    border-color: @mx;
    box-shadow: 0 0 8px alpha(@mx, 0.45);
}
button:active { background-color: alpha(@mx, 0.35); }
button:checked {
    background-color: alpha(@mx, 0.30);
    border-color: @mx;
    box-shadow: inset 0 0 10px alpha(@mx, 0.45);
}
button:checked label, button:checked image {
    color: #eafff0;
    text-shadow: 0 0 6px @mx;
    -gtk-icon-shadow: 0 0 6px @mx;
}
button:disabled { opacity: 0.4; }
button.flat { background-color: transparent; border-color: transparent; }
button.flat:hover { background-color: alpha(@mx, 0.18); border-color: alpha(@mx, 0.6); }
button.flat { min-width: 24px; min-height: 24px; padding: 2px; }
button.suggested-action { background-color: alpha(@mx, 0.28); border-color: @mx; }
button.master-mute { padding: 0 6px; font-size: 0.85em; }
button.master-mute.on { border-color: @mx_red; background-color: alpha(@mx_red, 0.15); }
button.master-mute.on label, button.master-mute.on image {
    color: @mx_red;
    font-weight: bold;
    text-shadow: 0 0 6px alpha(@mx_red, 0.8);
}
button.disclosure { padding: 2px 0; margin-top: 4px; opacity: 0.75; }
button.disclosure:hover { opacity: 1; }

scale { padding: 8px 4px; }
scale trough {
    min-height: 6px;
    background-image: none;
    background-color: alpha(@mx, 0.10);
    border: 1px solid alpha(@mx, 0.32);
    border-radius: 0;
    outline: none;
}
scale highlight {
    background-image: linear-gradient(to right, #06702d, @mx);
    border: none;
    border-radius: 0;
    box-shadow: 0 0 7px alpha(@mx, 0.8);
}
scale slider {
    min-width: 7px;
    min-height: 18px;
    margin: -7px 0;
    background-image: none;
    background-color: #dcffe6;
    border: 1px solid @mx;
    border-radius: 1px;
    box-shadow: 0 0 9px @mx;
}
scale slider:hover { background-color: white; }
scale.muted highlight {
    background-image: linear-gradient(to right, #5a0d1c, @mx_red);
    box-shadow: 0 0 6px alpha(@mx_red, 0.6);
    opacity: 0.6;
}
scale.muted slider { border-color: @mx_red; box-shadow: 0 0 7px @mx_red; }

popover, menu, tooltip, tooltip.background {
    background-image: none;
    background-color: @mx_bg;
    border: 1px solid alpha(@mx, 0.7);
    border-radius: 2px;
}
popover { box-shadow: 0 0 14px alpha(@mx, 0.35); }
menu menuitem { color: @mx_fg; padding: 4px 8px; }
menu menuitem:hover { background-color: alpha(@mx, 0.25); }
entry {
    background-image: none;
    background-color: black;
    color: @mx_fg;
    caret-color: @mx;
    border: 1px solid alpha(@mx, 0.5);
    border-radius: 0;
    box-shadow: none;
}
entry:focus { border-color: @mx; box-shadow: 0 0 8px alpha(@mx, 0.5); }
entry selection, label selection { background-color: alpha(@mx, 0.4); color: white; }
"""


# key -> (label, css). Chosen in the settings popover, kept in settings.json.
THEMES = {
    "default": ("Default", CSS_DEFAULT),
    "matrix": ("Matrix", CSS_MATRIX),
}


def load_theme():
    try:
        with open(SETTINGS_FILE) as f:
            theme = json.load(f).get("theme")
    except (OSError, ValueError, AttributeError):
        theme = None
    return theme if theme in THEMES else "default"


# --- eye candy (matrix theme) --------------------------------------------------------


def _rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class Rain:
    """Digital rain behind the panel's controls. Glyphs are rendered once
    into alpha masks; a frame is then just a few hundred mask blits. Only
    ticked while the dropdown is open."""

    CW, CH = 13, 16  # cell size
    GLYPHS = "ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜﾝ0123456789:=*+<>¦"

    def __init__(self, widget):
        self.widget = widget
        self.masks = None
        self.cols = []
        self.size = (0, 0)

    def _make_masks(self):
        scale = self.widget.get_scale_factor()
        desc = Pango.FontDescription(FONT + " 10")
        self.masks = []
        for ch in self.GLYPHS:
            surf = cairo.ImageSurface(cairo.FORMAT_A8, self.CW * scale, self.CH * scale)
            surf.set_device_scale(scale, scale)
            cr = cairo.Context(surf)
            layout = PangoCairo.create_layout(cr)
            layout.set_font_description(desc)
            layout.set_text(ch, -1)
            if layout.get_unknown_glyphs_count():
                continue  # no installed font has it; no tofu in the rain
            w, h = layout.get_pixel_size()
            cr.move_to((self.CW - w) / 2, (self.CH - h) / 2)
            cr.set_source_rgba(1, 1, 1, 1)
            PangoCairo.show_layout(cr, layout)
            self.masks.append(surf)

    def _column(self, rows, fresh=False):
        return {
            # fresh: staggered above the top edge, so opening "rains in"
            "head": -random.uniform(0, rows * (0.9 if fresh else 0.5)),
            "speed": random.uniform(0.25, 0.8),
            "len": random.randint(6, 22),
            "glyphs": [random.randrange(len(self.masks)) for _ in range(rows)],
        }

    def restart(self):
        self.size = (0, 0)

    def _layout(self, w, h):
        if self.masks is None:
            self._make_masks()
        self.size = (w, h)
        rows = h // self.CH + 1
        self.cols = [self._column(rows, fresh=True) for _ in range(w // self.CW + 1)]

    def tick(self):
        if not self.masks:
            return
        rows = self.size[1] // self.CH + 1
        for i, c in enumerate(self.cols):
            c["head"] += c["speed"]
            if c["head"] - c["len"] > rows:
                self.cols[i] = self._column(rows)
            elif random.random() < 0.15:  # a glyph flickers into another
                c["glyphs"][random.randrange(rows)] = random.randrange(len(self.masks))

    def draw(self, widget, cr):
        w, h = widget.get_allocated_width(), widget.get_allocated_height()
        if (w, h) != self.size:
            self._layout(w, h)
        cr.save()
        _rounded(cr, 0, 0, w, h, 3)
        cr.clip()
        cr.set_source_rgba(*BG, 0.94)
        cr.paint()
        for i, c in enumerate(self.cols):
            x, head, length = i * self.CW, int(c["head"]), c["len"]
            for j in range(length):
                row = head - j
                if not 0 <= row < len(c["glyphs"]):
                    continue
                if j == 0:
                    cr.set_source_rgba(0.75, 1.0, 0.82, 0.50)
                else:
                    cr.set_source_rgba(0.0, 1.0, 0.4, 0.30 * (1 - j / length) ** 1.4)
                cr.mask_surface(self.masks[c["glyphs"][row]], x, row * self.CH)
        # CRT scanlines over the rain (the controls are drawn on top, clean)
        cr.set_source_rgba(0, 0, 0, 0.22)
        for y in range(0, h, 3):
            cr.rectangle(0, y, w, 1)
        cr.fill()
        cr.restore()
        return False  # go on to the border and the children


# --- pins -------------------------------------------------------------


def load_pins():
    try:
        with open(PINS_FILE) as f:
            pins = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for p in pins if isinstance(pins, list) else []:
        if isinstance(p, dict) and p.get("app"):
            out.append(
                {
                    "app": str(p["app"]),
                    "title": str(p.get("title") or ""),
                    "volume": float(p.get("volume", 1.0)),
                    "muted": bool(p.get("muted", False)),
                    # None: wherever the system puts it
                    "output": p.get("output") if p.get("output") in ROLES else None,
                }
            )
    return out


def _save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def save_pins(pins):
    _save(PINS_FILE, pins)


# The same idea for inputs. Kept under "inputs" in the roles file.
INPUT_ROLES = {
    "headset": ("audio-headset-symbolic", "Headset"),
    "desk": ("audio-input-microphone-symbolic", "Desk mic"),
}


def load_roles():
    """(output role -> sink name or None, input role -> source name or None)."""
    try:
        with open(ROLES_FILE) as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    ins = data.get("inputs")
    if not isinstance(ins, dict):
        ins = {}
    return (
        {r: (str(data[r]) if data.get(r) else None) for r in ROLES},
        {r: (str(ins[r]) if ins.get(r) else None) for r in INPUT_ROLES},
    )


def pin_key(pin):
    return (pin["app"], pin["title"].lower())


def pin_label(pin):
    return f"{pin['title']} · {pin['app']}" if pin["title"] else pin["app"]


def stream_app(si):
    p = si.proplist
    return p.get("application.name") or p.get("application.process.binary") or "?"


def stream_title(si):
    t = si.proplist.get("media.name") or si.name or ""
    return "" if t in ("(null)", "AudioStream", "Playback") else t


def match_pin(pins, si):
    """Most specific pin wins: a title pin beats an app-wide pin."""
    app, title = stream_app(si), stream_title(si).lower()
    best = None
    for pin in pins:
        if pin["app"] != app:
            continue
        if pin["title"]:
            if pin["title"].lower() in title and (
                best is None or len(pin["title"]) > len(best["title"])
            ):
                best = pin
        elif best is None:
            best = pin
    return best


# --- widgets ----------------------------------------------------------


class SliderRow(Gtk.Box):
    """label / [mute] [slider] [extra button]. Calls back on user input only."""

    def __init__(self, on_volume, on_mute, mute_icons):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._on_volume, self._on_mute = on_volume, on_mute
        self._icons = mute_icons  # (unmuted, muted)
        self._dragging = False
        self._muted = False

        self.header = Gtk.Box(spacing=6)
        self.label = Gtk.Label(xalign=0)
        self.label.set_ellipsize(Pango.EllipsizeMode.END)
        self.label.set_max_width_chars(38)
        self.header.pack_start(self.label, True, True, 0)
        self.pack_start(self.header, False, False, 0)

        line = Gtk.Box(spacing=4)
        self.mute_btn = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
        self.mute_btn.get_style_context().add_class("flat")
        self.mute_img = Gtk.Image()
        self.mute_btn.add(self.mute_img)
        self.mute_btn.connect("clicked", lambda _b: self._on_mute(not self._muted))
        line.pack_start(self.mute_btn, False, False, 0)

        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self.scale.set_draw_value(False)
        self.scale.set_increments(2, 10)
        self._handler = self.scale.connect("value-changed", self._changed)
        self.scale.connect("button-press-event", self._press)
        self.scale.connect("button-release-event", self._release)
        self.scale.connect("scroll-event", self._scroll)
        self._scroll_acc = 0.0  # touchpads scroll in fractions of a notch
        self._scrolled = 0.0  # when the wheel last moved the slider
        line.pack_start(self.scale, True, True, 0)

        self.value = Gtk.Label(xalign=1)
        self.value.set_width_chars(4)
        self.value.get_style_context().add_class("value")
        line.pack_start(self.value, False, False, 0)

        self.buttons = Gtk.Box(spacing=0)
        line.pack_start(self.buttons, False, False, 0)
        self.pack_start(line, False, False, 0)

    def add_button(self, icon, tooltip, callback=None):
        b = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.MENU)
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("flat")
        b.set_tooltip_text(tooltip)
        if callback:
            b.connect("clicked", callback)
        self.buttons.pack_start(b, False, False, 0)
        return b

    def _press(self, *_a):
        self._dragging = True
        return False

    def _release(self, *_a):
        self._dragging = False
        return False

    def _scroll(self, scale, ev):
        """One wheel notch = 1%, whatever GTK's own idea of a wheel step."""
        if ev.direction == Gdk.ScrollDirection.SMOOTH:
            _ok, dx, dy = ev.get_scroll_deltas()
            self._scroll_acc += dx - dy
            steps = int(self._scroll_acc)  # truncates toward zero
            self._scroll_acc -= steps
        elif ev.direction in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.RIGHT):
            steps = 1
        else:
            steps = -1
        if steps:
            self._scrolled = time.monotonic()
            scale.set_value(round(scale.get_value()) + steps)
        return True

    def _changed(self, scale):
        v = scale.get_value()
        self.value.set_text(f"{v:.0f}%")
        self._on_volume(v / 100.0)

    def update(self, text, volume, muted, tooltip=None, idle=False):
        self.label.set_text(text)
        self.label.set_tooltip_text(tooltip or text)
        ctx = self.label.get_style_context()
        (ctx.add_class if idle else ctx.remove_class)("idle")
        self._muted = muted
        self.mute_img.set_from_icon_name(
            self._icons[1 if muted else 0], Gtk.IconSize.MENU
        )
        self.mute_btn.set_tooltip_text("Unmute" if muted else "Mute")
        ctx = self.scale.get_style_context()
        (ctx.add_class if muted else ctx.remove_class)("muted")
        # Don't fight the user's hand with echoes of their own changes.
        # (A late echo mid-scroll would knock the slider back a notch or two.)
        if not self._dragging and time.monotonic() - self._scrolled > 0.3:
            self.scale.handler_block(self._handler)
            # 0-100 normally; widen only for something already boosted.
            self.scale.set_range(0, 150 if volume > 1.0 + EPSILON else 100)
            self.scale.set_value(volume * 100)
            self.scale.handler_unblock(self._handler)
            self.value.set_text(f"{volume * 100:.0f}%")


SPEAKER = ("audio-volume-high-symbolic", "audio-volume-muted-symbolic")
MIC = (
    "microphone-sensitivity-high-symbolic",
    "microphone-sensitivity-muted-symbolic",
)


class DeviceRow(Gtk.Box):
    """Default sink/source: device chooser + slider."""

    def __init__(self, app, kind):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.app, self.kind = app, kind
        self.dev = None
        self.combo = Gtk.ComboBoxText()
        cell = self.combo.get_cells()[0]
        cell.set_property("ellipsize", Pango.EllipsizeMode.END)
        cell.set_property("max-width-chars", 40)
        self._handler = self.combo.connect("changed", self._picked)
        self.row = SliderRow(self._volume, self._mute, SPEAKER if kind == "sink" else MIC)
        self.row.remove(self.row.header)
        self.chooser = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        # Headphones | Speakers | Other -- stands in for the dropdown once
        # both roles are declared; the dropdown then only lists the others.
        self.segments = Gtk.Box(spacing=0, homogeneous=True)
        self.segments.get_style_context().add_class("linked")
        self.seg = {}
        self.want_other = False  # "Other" clicked, nothing picked yet
        self._syncing = False
        self.role_defs = ROLES if kind == "sink" else INPUT_ROLES
        group = None
        for key, (icon, label) in [*self.role_defs.items(), ("other", (None, "Other"))]:
            b = Gtk.RadioButton.new_from_widget(group)
            group = group or b
            b.set_mode(False)  # draw as a toggle button
            inner = Gtk.Box(spacing=6)
            inner.set_halign(Gtk.Align.CENTER)
            if icon:
                inner.add(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
            inner.add(Gtk.Label(label=label))
            b.add(inner)
            b.connect("toggled", self._segment, key)
            self.segments.pack_start(b, True, True, 0)
            self.seg[key] = b
        self.chooser.pack_start(self.segments, False, False, 0)
        self.chooser.pack_start(self.combo, False, False, 0)
        self.pack_start(self.chooser, False, False, 0)
        self.pack_start(self.row, False, False, 0)

    def _roles(self):
        return self.app.roles if self.kind == "sink" else self.app.in_roles

    def _picked(self, combo):
        name = combo.get_active_id()
        if name:
            self.want_other = False
            self.app.pulse_do(lambda p: p.default_set(self._by_name[name]))

    def _segment(self, button, key):
        if self._syncing or not button.get_active():
            return
        if key == "other":
            if len(self._others) == 1:
                target = self._others[0]
            else:
                # Several candidates: open the dropdown and let them pick.
                self.want_other = True
                self.app.refresh()
                return
        else:
            target = self._by_name.get(self._roles()[key])
        self.want_other = False
        if target is not None:
            self.app.pulse_do(lambda p: p.default_set(target))

    def _volume(self, v):
        if self.dev:
            self.app.pulse_do(lambda p: p.volume_set_all_chans(self.dev, v))

    def _mute(self, m):
        if self.dev:
            self.app.pulse_do(lambda p: p.mute(self.dev, m))

    def update(self, devices, default_name):
        self._by_name = {d.name: d for d in devices}
        self.dev = self._by_name.get(default_name)
        roles, defs = self._roles(), self.role_defs
        role_of = {name: r for r, name in roles.items() if name}
        segmented = len(role_of) == len(defs)
        self._others = [d for d in devices if d.name not in role_of]
        current = role_of.get(default_name, "other")
        if current == "other" or not self._others:
            self.want_other = False
        shown = "other" if self.want_other else current

        self.combo.handler_block(self._handler)
        self.combo.remove_all()
        for d in self._others if segmented else devices:
            tag = f"  [{defs[role_of[d.name]][1]}]" if d.name in role_of else ""
            self.combo.append(d.name, (d.description or d.name) + tag)
        if self.dev and not self.want_other:
            self.combo.set_active_id(self.dev.name)
        self.combo.handler_unblock(self._handler)

        if segmented:
            self._syncing = True
            self.seg[shown].set_active(True)
            self._syncing = False
            for r in defs:
                self.seg[r].set_sensitive(roles[r] in self._by_name)
            self.seg["other"].set_sensitive(bool(self._others))
            self.combo.set_visible(shown == "other")
            self.chooser.set_visible(True)
        else:
            self.combo.set_visible(True)
            self.chooser.set_visible(len(devices) > 1)
        self.segments.set_visible(segmented)
        self.set_visible(self.dev is not None)
        if self.dev:
            self.row.update(
                self.dev.description, self.dev.volume.value_flat, bool(self.dev.mute)
            )


# --- application ------------------------------------------------------


class VolPop(Gtk.Application):
    def __init__(self):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.window = None
        self.pulse = None
        self.pins = load_pins()
        self.assigned = {}  # sink-input index -> pin key it was last matched to
        self.pin_rows = {}  # pin key -> SliderRow
        self.stream_rows = {}  # sink-input index -> SliderRow
        self.streams = []
        self.roles, self.in_roles = load_roles()
        self.sinks = []
        self.default_sink = None
        self.mics = []
        self.show_others = False  # unpinned streams unfolded? reset on hide
        self._refresh_pending = False
        self.theme = load_theme()
        self.sections = []  # (label, text): the panel's headings
        self.pop_sections = []  # same, for the settings popover while open
        self._anim_id = 0
        self._frame = 0

    # -- lifecycle

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()
        self._build()
        threading.Thread(target=self._listen, daemon=True).start()
        self.refresh()

    def do_command_line(self, cmdline):
        args = cmdline.get_arguments()[1:]
        if "--daemon" in args:
            pass
        elif self.window.get_visible():
            self.hide()
        else:
            self.show()
        return 0

    def show(self):
        self.window.show()
        self._start_effects()
        self.refresh()

    def _start_effects(self):
        """The matrix theme's rain and decode-in headings; a no-op otherwise."""
        if self.theme != "matrix":
            return
        self.rain.restart()
        self._frame = 0
        # Open on noise, not on a flash of the final text. After show(): the
        # headings measure too tall on the very first map until re-set.
        self._decode()
        if not self._anim_id:
            self._anim_id = GLib.timeout_add(50, self._animate)

    DECODE_FRAMES = 9  # section headings resolve out of noise in ~0.45s

    def _animate(self):
        if not self.window.get_visible() or self.theme != "matrix":
            self._anim_id = 0
            return False
        self._frame += 1
        if self._frame <= self.DECODE_FRAMES:
            self._decode()
        self.rain.tick()
        self.panel.queue_draw()
        return True

    def _decode(self):
        for label, text in self.sections:
            text = self._heading(text)
            n = len(text) * self._frame // self.DECODE_FRAMES
            label.set_text(
                text[:n]
                + "".join(
                    c if c == " " else random.choice("01<>#$%&=+*/\\")
                    for c in text[n:]
                )
            )

    def hide(self):
        self.window.hide()
        self.show_others = False
        self.out_row.want_other = self.in_row.want_other = False

    # -- pulse plumbing

    def pulse_do(self, fn):
        """Run fn(pulse), reconnecting once if the server went away."""
        for attempt in (0, 1):
            try:
                if self.pulse is None:
                    self.pulse = pulsectl.Pulse("volpop")
                return fn(self.pulse)
            except (pulsectl.PulseError, pulsectl.PulseOperationFailed) as e:
                if isinstance(e, pulsectl.PulseOperationFailed) and attempt == 0:
                    # e.g. the stream vanished between refresh and click
                    return None
                try:
                    if self.pulse:
                        self.pulse.close()
                except Exception:
                    pass
                self.pulse = None
        return None

    def _listen(self):
        """Background thread: poke the main loop whenever anything changes."""
        while True:
            try:
                with pulsectl.Pulse("volpop-events") as p:

                    def stop(_ev):
                        raise pulsectl.PulseLoopStop

                    p.event_mask_set("sink", "source", "sink_input", "server")
                    p.event_callback_set(stop)
                    GLib.idle_add(self.queue_refresh)
                    while True:
                        p.event_listen()
                        GLib.idle_add(self.queue_refresh)
            except Exception:
                time.sleep(2)  # pipewire restarting; try again

    def queue_refresh(self):
        if not self._refresh_pending:
            self._refresh_pending = True
            GLib.timeout_add(40, self._refresh_now)
        return False

    def _refresh_now(self):
        self._refresh_pending = False
        self.refresh()
        return False

    # -- state sync

    def refresh(self):
        state = self.pulse_do(
            lambda p: (
                p.server_info(),
                p.sink_list(),
                p.source_list(),
                p.sink_input_list(),
            )
        )
        if state is None:
            return
        info, sinks, sources, self.streams = state
        self.sinks, self.default_sink = sinks, info.default_sink_name
        self.mics = [s for s in sources if not s.name.endswith(".monitor")]
        self._enforce_pins()
        if self.window.get_visible():
            self.out_row.update(sinks, info.default_sink_name)
            self.in_row.update(self.mics, info.default_source_name)
            all_muted = bool(self.mics) and all(s.mute for s in self.mics)
            self.mic_mute_img.set_from_icon_name(MIC[1 if all_muted else 0], Gtk.IconSize.MENU)
            self.mic_mute_label.set_text("All inputs muted" if all_muted else "Mute all")
            ctx = self.mic_mute.get_style_context()
            (ctx.add_class if all_muted else ctx.remove_class)("on")
            self.mic_mute.set_tooltip_text(
                "Unmute every input" if all_muted else "Mute every input, not just the default"
            )
            self.mic_mute.set_visible(bool(self.mics))
            self._render_streams()

    def _enforce_pins(self):
        """New match -> push the pin's volume onto the stream. Existing match
        whose volume changed elsewhere (pavucontrol, the app) -> pin follows."""
        dirty = False
        live = set()
        for si in self.streams:
            live.add(si.index)
            pin = match_pin(self.pins, si)
            key = pin_key(pin) if pin else None
            if key != self.assigned.get(si.index):
                self.assigned[si.index] = key
                if pin:
                    self._apply(si, pin)
            elif pin:
                vol, muted = si.volume.value_flat, bool(si.mute)
                if abs(vol - pin["volume"]) > EPSILON or muted != pin["muted"]:
                    pin["volume"], pin["muted"] = vol, muted
                    dirty = True
                    for other in self.streams:
                        if other.index != si.index and match_pin(self.pins, other) is pin:
                            self._apply(other, pin)
            if pin:
                self._route(si, pin)
        for idx in set(self.assigned) - live:
            del self.assigned[idx]
        if dirty:
            self._save_soon()

    def _apply(self, si, pin):
        if abs(si.volume.value_flat - pin["volume"]) > EPSILON:
            self.pulse_do(lambda p: p.volume_set_all_chans(si, pin["volume"]))
            si.volume.value_flat = pin["volume"]
        if bool(si.mute) != pin["muted"]:
            self.pulse_do(lambda p: p.mute(si, pin["muted"]))
            si.mute = int(pin["muted"])

    def _route(self, si, pin):
        """Keep a pin's stream on its chosen output, when that output exists."""
        name = self.roles.get(pin.get("output"))
        sink = next((s for s in self.sinks if s.name == name), None) if name else None
        if sink is not None and si.sink != sink.index:
            self.pulse_do(lambda p: p.sink_input_move(si.index, sink.index))
            si.sink = sink.index

    # -- output roles

    def set_role(self, roles, role, name):
        """Declare a device (or None) for a role, in self.roles or
        self.in_roles. A device holds at most one role."""
        for r in roles:
            if name and roles[r] == name:
                roles[r] = None
        roles[role] = name or None
        _save(ROLES_FILE, {**self.roles, "inputs": self.in_roles})
        self.refresh()

    def pin_role(self, pin, matched=()):
        """Which role the pin is on: its own choice, else where it is playing
        (or would play)."""
        if pin["output"]:
            return pin["output"]
        by_index = {s.index: s.name for s in self.sinks}
        name = by_index.get(matched[0].sink) if matched else self.default_sink
        return next((r for r, n in self.roles.items() if n and n == name), None)

    def toggle_pin_output(self, pin):
        matched = [s for s in self.streams if match_pin(self.pins, s) is pin]
        pin["output"] = (
            "speakers" if self.pin_role(pin, matched) == "headphones" else "headphones"
        )
        save_pins(self.pins)
        self.refresh()

    _save_id = 0

    def _save_soon(self):
        if self._save_id:
            GLib.source_remove(self._save_id)

        def go():
            self._save_id = 0
            save_pins(self.pins)
            return False

        self._save_id = GLib.timeout_add(500, go)

    # -- pin actions

    def set_pin(self, pin, volume=None, muted=None):
        if volume is not None:
            pin["volume"] = volume
        if muted is not None:
            pin["muted"] = muted
        for si in self.streams:
            if match_pin(self.pins, si) is pin:
                self._apply(si, pin)
        self._save_soon()
        if muted is not None:
            self._render_streams()

    def add_pin(self, si, title):
        pin = {
            "app": stream_app(si),
            "title": title.strip(),
            "volume": si.volume.value_flat,
            "muted": bool(si.mute),
            "output": None,
        }
        if pin_key(pin) not in {pin_key(p) for p in self.pins}:
            self.pins.append(pin)
            save_pins(self.pins)
        self.refresh()

    def remove_pin(self, pin):
        # Streams the pin had sent to the headphones/speakers go back to the
        # default output, like any other unpinned stream.
        default = next((s for s in self.sinks if s.name == self.default_sink), None)
        if pin["output"] and default is not None:
            for si in self.streams:
                if match_pin(self.pins, si) is pin and si.sink != default.index:
                    self.pulse_do(
                        lambda p, si=si: p.sink_input_move(si.index, default.index)
                    )
        self.pins = [p for p in self.pins if p is not pin]
        save_pins(self.pins)
        self.refresh()

    # -- UI

    def _build(self):
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        # A transparent surface over the whole output (below the bar's
        # exclusive zone), so a click anywhere outside the panel dismisses it.
        win = self.window = Gtk.ApplicationWindow(application=self)
        win.set_app_paintable(True)
        visual = win.get_screen().get_rgba_visual()
        if visual:
            win.set_visual(visual)
        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_namespace(win, "volpop")
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.OVERLAY)
        for edge in (
            GtkLayerShell.Edge.TOP,
            GtkLayerShell.Edge.BOTTOM,
            GtkLayerShell.Edge.LEFT,
            GtkLayerShell.Edge.RIGHT,
        ):
            GtkLayerShell.set_anchor(win, edge, True)
        GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.EXCLUSIVE)
        win.connect("draw", self._clear)
        win.connect("delete-event", lambda *_a: self.hide() or True)
        win.connect("key-press-event", self._key)

        backdrop = Gtk.EventBox(visible_window=False)
        backdrop.connect("button-press-event", lambda *_a: self.hide() or True)
        win.add(backdrop)

        catcher = Gtk.EventBox()
        catcher.set_name("volpop-panel")
        catcher.set_halign(Gtk.Align.END)
        catcher.set_valign(Gtk.Align.START)
        catcher.set_size_request(380, -1)
        catcher.connect("button-press-event", lambda *_a: True)
        self.panel = catcher
        self.rain = Rain(catcher)
        catcher.connect(
            "draw", lambda w, cr: self.theme == "matrix" and self.rain.draw(w, cr)
        )
        # the halo is painted on the window, around the panel's allocation
        catcher.connect("size-allocate", lambda *_a: win.queue_draw())
        backdrop.add(catcher)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(12)
        catcher.add(box)

        if DEV:
            catcher.get_style_context().add_class("dev")
            banner = Gtk.Label(label="DEV BUILD \u2014 local sway-home checkout")
            banner.get_style_context().add_class("dev-banner")
            box.pack_start(banner, False, False, 0)

        self.out_row = DeviceRow(self, "sink")
        self.in_row = DeviceRow(self, "source")
        box.pack_start(self._section("Output default"), False, False, 0)
        box.pack_start(self.out_row, False, False, 0)
        in_head = Gtk.Box(spacing=6)
        in_head.pack_start(self._section("Input default"), True, True, 0)
        self.mic_mute = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
        self.mic_mute.get_style_context().add_class("master-mute")
        inner = Gtk.Box(spacing=4)
        self.mic_mute_img = Gtk.Image()
        self.mic_mute_label = Gtk.Label()
        inner.pack_start(self.mic_mute_img, False, False, 0)
        inner.pack_start(self.mic_mute_label, False, False, 0)
        self.mic_mute.add(inner)
        self.mic_mute.set_valign(Gtk.Align.END)
        self.mic_mute.connect("clicked", self._mute_all_mics)
        in_head.pack_start(self.mic_mute, False, False, 0)
        box.pack_start(in_head, False, False, 0)
        box.pack_start(self.in_row, False, False, 0)

        self.pin_title = self._section("Pinned")
        self.pin_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.stream_title = Gtk.Button(relief=Gtk.ReliefStyle.NONE)
        self.stream_title.get_style_context().add_class("disclosure")
        self.stream_title.add(Gtk.Label(xalign=0))
        self.stream_title.connect("clicked", self._toggle_others)
        self.stream_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        for w in (self.pin_title, self.pin_box, self.stream_title, self.stream_box):
            box.pack_start(w, False, False, 0)

        foot = Gtk.Box(spacing=4)
        foot.set_margin_top(8)
        mixer = Gtk.Button(label="Open mixer…")
        mixer.connect("clicked", self._open_mixer)
        foot.pack_start(mixer, True, True, 0)
        gear = Gtk.Button.new_from_icon_name("emblem-system-symbolic", Gtk.IconSize.MENU)
        gear.set_tooltip_text("Settings: name the headphones, speakers and microphones")
        gear.connect("clicked", self._settings_popover)
        foot.pack_start(gear, False, False, 0)
        box.pack_start(foot, False, False, 0)

        backdrop.show_all()
        self._apply_theme()

    def set_theme(self, theme):
        if theme not in THEMES or theme == self.theme:
            return
        self.theme = theme
        _save(SETTINGS_FILE, {"theme": theme})
        self._apply_theme()
        self._start_effects()

    def _apply_theme(self):
        matrix = self.theme == "matrix"
        self.css.load_from_data(THEMES[self.theme][1])
        self.panel.set_margin_top(12 if matrix else 4)  # room for the halo
        self.panel.set_margin_end(14 if matrix else 8)
        for label, text in self.sections + self.pop_sections:
            label.set_text(self._heading(text))
        self.window.queue_draw()

    def _heading(self, text):
        return ("// " if self.theme == "matrix" else "") + text.upper()

    def _section(self, text, popover=False):
        label = Gtk.Label(label=self._heading(text), xalign=0)
        label.get_style_context().add_class("section")
        (self.pop_sections if popover else self.sections).append((label, text))
        return label

    def _clear(self, _w, cr):
        cr.set_source_rgba(0, 0, 0, 0)
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        if self.theme != "matrix":
            return False
        # A phosphor halo around the panel.
        a = self.panel.get_allocation()
        rgb = (1.0, 0.69, 0.0) if DEV else (0.0, 1.0, 0.4)
        for i in range(1, 15):
            cr.set_source_rgba(*rgb, 0.16 * (1 - i / 15) ** 2)
            _rounded(cr, a.x - i, a.y - i, a.width + 2 * i, a.height + 2 * i, 3 + i)
            cr.set_line_width(1.5)
            cr.stroke()
        return False

    def _key(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        return False

    def _toggle_others(self, _b):
        self.show_others = not self.show_others
        self._render_streams()

    def _mute_all_mics(self, _b):
        """Master input mute: any input live -> mute all; all muted -> unmute all."""
        mute = not all(s.mute for s in self.mics)
        for s in self.mics:
            if bool(s.mute) != mute:
                self.pulse_do(lambda p, s=s: p.mute(s, mute))

    def _settings_popover(self, button):
        """Set-once choices: which devices are the headphones/speakers and
        the headset/desk mic."""
        pop = Gtk.Popover(relative_to=button)
        grid = Gtk.Grid(row_spacing=6, column_spacing=8)
        for side in ("top", "bottom", "start", "end"):
            getattr(grid, f"set_margin_{side}")(10)
        hint = Gtk.Label(
            label="Name two of each to get one-click switching.\n"
            "Pinned streams can be flipped between the two outputs.",
            xalign=0,
        )
        hint.get_style_context().add_class("idle")
        grid.attach(hint, 0, 0, 2, 1)
        combos = []  # (roles dict, role, combo)
        self.pop_sections = []
        syncing = [False]

        def sync():
            syncing[0] = True
            for roles, role, combo in combos:
                combo.set_active_id(roles[role] or "")
            syncing[0] = False

        def picked(combo, roles, role):
            if not syncing[0]:
                self.set_role(roles, role, combo.get_active_id() or None)
                sync()  # the sibling role may just have lost this device

        n = 1
        for title, defs, roles, devices in (
            ("Outputs", ROLES, self.roles, self.sinks),
            ("Inputs", INPUT_ROLES, self.in_roles, self.mics),
        ):
            grid.attach(self._section(title, popover=True), 0, n, 2, 1)
            n += 1
            present = {d.name for d in devices}
            for role, (icon, label) in defs.items():
                head = Gtk.Box(spacing=6)
                head.add(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
                head.add(Gtk.Label(label=label, xalign=0))
                grid.attach(head, 0, n, 1, 1)
                combo = Gtk.ComboBoxText()
                cell = combo.get_cells()[0]
                cell.set_property("ellipsize", Pango.EllipsizeMode.END)
                cell.set_property("max-width-chars", 30)
                combo.append("", "(not set)")
                for d in devices:
                    combo.append(d.name, d.description or d.name)
                for name in roles.values():
                    if name and name not in present:
                        combo.append(name, f"{name} (disconnected)")
                combo.connect("changed", picked, roles, role)
                grid.attach(combo, 1, n, 1, 1)
                combos.append((roles, role, combo))
                n += 1
        sync()

        grid.attach(self._section("Appearance", popover=True), 0, n, 2, 1)
        grid.attach(Gtk.Label(label="Theme", xalign=0), 0, n + 1, 1, 1)
        theme = Gtk.ComboBoxText()
        for key, (label, _css) in THEMES.items():
            theme.append(key, label)
        theme.set_active_id(self.theme)
        theme.connect("changed", lambda c: self.set_theme(c.get_active_id()))
        grid.attach(theme, 1, n + 1, 1, 1)

        pop.add(grid)
        grid.show_all()
        pop.popup()

    def _open_mixer(self, _b):
        self.hide()
        subprocess.Popen(["pavucontrol"], start_new_session=True)

    def _render_streams(self):
        by_pin = {pin_key(p): [] for p in self.pins}
        loose = []
        for si in self.streams:
            pin = match_pin(self.pins, si)
            (by_pin[pin_key(pin)] if pin else loose).append(si)

        # pinned
        both_roles = all(self.roles.values())
        for key in set(self.pin_rows) - set(by_pin):
            self.pin_rows.pop(key).destroy()
        for pin in self.pins:
            key = pin_key(pin)
            row = self.pin_rows.get(key)
            if row is None:
                row = SliderRow(
                    lambda v, pin=pin: self.set_pin(pin, volume=v),
                    lambda m, pin=pin: self.set_pin(pin, muted=m),
                    SPEAKER,
                )
                row.out_btn = row.add_button(
                    "audio-speakers-symbolic",
                    "",
                    lambda _b, pin=pin: self.toggle_pin_output(pin),
                )
                row.add_button(
                    "window-close-symbolic", "Unpin", lambda _b, pin=pin: self.remove_pin(pin)
                )
                self.pin_rows[key] = row
                self.pin_box.pack_start(row, False, False, 0)
                row.show_all()
            matched = by_pin[key]
            names = "\n".join(stream_title(s) or stream_app(s) for s in matched)
            row.update(
                pin_label(pin) + ("" if matched else "  (not playing)"),
                pin["volume"],
                pin["muted"],
                tooltip=names or None,
                idle=not matched,
            )
            role = self.pin_role(pin, matched)
            other = "speakers" if role == "headphones" else "headphones"
            row.out_btn.get_image().set_from_icon_name(
                ROLES[role or "speakers"][0], Gtk.IconSize.MENU
            )
            ctx = row.out_btn.get_style_context()
            (ctx.remove_class if pin["output"] else ctx.add_class)("idle")
            row.out_btn.set_tooltip_text(
                (f"On the {ROLES[role][1].lower()}" if role else "On another output")
                + f" \u2014 click for {ROLES[other][1].lower()}"
            )
            row.out_btn.set_visible(both_roles)

        # everything else that is playing
        live = {si.index for si in loose}
        for idx in set(self.stream_rows) - live:
            self.stream_rows.pop(idx).destroy()
        for si in loose:
            row = self.stream_rows.get(si.index)
            if row is None:
                row = SliderRow(
                    lambda v, i=si.index: self._stream_set(i, volume=v),
                    lambda m, i=si.index: self._stream_set(i, muted=m),
                    SPEAKER,
                )
                btn = row.add_button("view-pin-symbolic", "Pin to this menu")
                btn.connect("clicked", self._pin_popover, si.index)
                self.stream_rows[si.index] = row
                self.stream_box.pack_start(row, False, False, 0)
                row.show_all()
            title, app = stream_title(si), stream_app(si)
            row.update(
                f"{title} · {app}" if title else app,
                si.volume.value_flat,
                bool(si.mute),
            )

        self.pin_title.set_visible(bool(self.pins))
        n = len(loose)
        what = "other stream" if self.pins else "playing stream"
        self.stream_title.get_child().set_text(
            f"▾ Hide {what}s"
            if self.show_others
            else f"▸ {n} {what}{'' if n == 1 else 's'}"
        )
        self.stream_title.set_visible(bool(loose))
        self.stream_box.set_visible(self.show_others and bool(loose))

    def _stream(self, index):
        return next((s for s in self.streams if s.index == index), None)

    def _stream_set(self, index, volume=None, muted=None):
        si = self._stream(index)
        if si is None:
            return
        if volume is not None:
            self.pulse_do(lambda p: p.volume_set_all_chans(si, volume))
        if muted is not None:
            self.pulse_do(lambda p: p.mute(si, muted))

    def _pin_popover(self, button, index):
        si = self._stream(index)
        if si is None:
            return
        app = stream_app(si)
        pop = Gtk.Popover(relative_to=button)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(10)
        box.add(Gtk.Label(label=f"Pin {app} streams whose title contains:", xalign=0))
        entry = Gtk.Entry(text=stream_title(si), width_chars=34)
        entry.set_placeholder_text(f"(blank: every {app} stream)")
        box.add(entry)
        hint = Gtk.Label(
            label="Trim to the part that stays put, e.g. “YouTube”.", xalign=0
        )
        hint.get_style_context().add_class("idle")
        box.add(hint)
        ok = Gtk.Button(label="Pin")
        ok.get_style_context().add_class("suggested-action")
        box.add(ok)

        def commit(_w):
            pop.popdown()
            self.add_pin(si, entry.get_text())

        ok.connect("clicked", commit)
        entry.connect("activate", commit)
        pop.add(box)
        box.show_all()
        pop.popup()
        entry.grab_focus()


if __name__ == "__main__":
    sys.exit(VolPop().run(sys.argv))
