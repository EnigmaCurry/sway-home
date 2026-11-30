#!/usr/bin/env python3
"""volpop -- a waybar volume dropdown with pinned per-stream sliders.

One long-lived process (GApplication single instance). Running `volpop`
again toggles the dropdown; `volpop --daemon` starts it hidden so pinned
volumes are enforced from login.

A pin is (application name, optional title substring). Its slider stays in
the dropdown whether or not a matching stream is playing, and its volume is
re-applied whenever a matching stream appears -- which is what makes
"this Firefox tab" stick, since Firefox makes a new stream (named after the
tab title) each time a tab starts playing.

Pins live in ~/.config/volpop/pins.json.
"""

import json
import os
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, Gio, GLib, Gtk, GtkLayerShell, Pango  # noqa: E402

import pulsectl  # noqa: E402

APP_ID = "com.enigmacurry.volpop"
PINS_FILE = os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
    "volpop",
    "pins.json",
)
EPSILON = 0.006  # volumes closer than this are "the same"

CSS = b"""
#volpop-panel {
    background-color: @theme_bg_color;
    border: 1px solid alpha(@theme_fg_color, 0.25);
    border-radius: 8px;
}
#volpop-panel .section {
    font-weight: bold;
    font-size: 0.85em;
    opacity: 0.6;
    margin-top: 6px;
}
#volpop-panel .idle { opacity: 0.55; }
#volpop-panel button.flat { min-width: 24px; min-height: 24px; padding: 2px; }
"""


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
                }
            )
    return out


def save_pins(pins):
    os.makedirs(os.path.dirname(PINS_FILE), exist_ok=True)
    tmp = PINS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(pins, f, indent=2)
        f.write("\n")
    os.replace(tmp, PINS_FILE)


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
        line.pack_start(self.scale, True, True, 0)

        self.value = Gtk.Label(xalign=1)
        self.value.set_width_chars(4)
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
        # Don't fight the user's hand with echoes of their own changes.
        if not self._dragging:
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
        self.pack_start(self.combo, False, False, 0)
        self.pack_start(self.row, False, False, 0)

    def _picked(self, combo):
        name = combo.get_active_id()
        if name:
            self.app.pulse_do(lambda p: p.default_set(self._by_name[name]))

    def _volume(self, v):
        if self.dev:
            self.app.pulse_do(lambda p: p.volume_set_all_chans(self.dev, v))

    def _mute(self, m):
        if self.dev:
            self.app.pulse_do(lambda p: p.mute(self.dev, m))

    def update(self, devices, default_name):
        self._by_name = {d.name: d for d in devices}
        self.dev = self._by_name.get(default_name)
        self.combo.handler_block(self._handler)
        self.combo.remove_all()
        for d in devices:
            self.combo.append(d.name, d.description or d.name)
        if self.dev:
            self.combo.set_active_id(self.dev.name)
        self.combo.handler_unblock(self._handler)
        self.combo.set_visible(len(devices) > 1)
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
        self._refresh_pending = False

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
        self.refresh()

    def hide(self):
        self.window.hide()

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
        self._enforce_pins()
        if self.window.get_visible():
            mics = [s for s in sources if not s.name.endswith(".monitor")]
            self.out_row.update(sinks, info.default_sink_name)
            self.in_row.update(mics, info.default_source_name)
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
        }
        if pin_key(pin) not in {pin_key(p) for p in self.pins}:
            self.pins.append(pin)
            save_pins(self.pins)
        self.refresh()

    def remove_pin(self, pin):
        self.pins = [p for p in self.pins if p is not pin]
        save_pins(self.pins)
        self.refresh()

    # -- UI

    def _build(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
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
        catcher.set_margin_top(4)
        catcher.set_margin_end(8)
        catcher.set_size_request(380, -1)
        catcher.connect("button-press-event", lambda *_a: True)
        backdrop.add(catcher)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(12)
        catcher.add(box)

        self.out_row = DeviceRow(self, "sink")
        self.in_row = DeviceRow(self, "source")
        box.pack_start(self._section("Output"), False, False, 0)
        box.pack_start(self.out_row, False, False, 0)
        box.pack_start(self._section("Input"), False, False, 0)
        box.pack_start(self.in_row, False, False, 0)

        self.pin_title = self._section("Pinned")
        self.pin_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.stream_title = self._section("Playing")
        self.stream_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        for w in (self.pin_title, self.pin_box, self.stream_title, self.stream_box):
            box.pack_start(w, False, False, 0)

        mixer = Gtk.Button(label="Open mixer…")
        mixer.set_margin_top(8)
        mixer.connect("clicked", self._open_mixer)
        box.pack_start(mixer, False, False, 0)

        backdrop.show_all()

    @staticmethod
    def _section(text):
        label = Gtk.Label(label=text.upper(), xalign=0)
        label.get_style_context().add_class("section")
        return label

    @staticmethod
    def _clear(_w, cr):
        cr.set_source_rgba(0, 0, 0, 0)
        cr.set_operator(0)  # cairo.OPERATOR_CLEAR
        cr.paint()
        cr.set_operator(2)  # cairo.OPERATOR_OVER
        return False

    def _key(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        return False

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
        self.stream_title.set_visible(bool(loose))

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
