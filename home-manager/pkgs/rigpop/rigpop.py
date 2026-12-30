#!/usr/bin/env python3
"""rigpop -- the ic705-harness rig page as a waybar dropdown.

One long-lived process (GApplication single instance), like volpop: running
`rigpop` again toggles the dropdown, and `rigpop --daemon` starts it hidden,
with the page already loaded. The page is at $RIGPOP_URL (set by the package).

The dropdown is a layer-shell overlay: it never tiles, and has no workspace.
Esc, a click outside it, or the waybar icon puts it away. When pinned it stays
open, clicks outside it reach the windows below, and it has the keyboard only
after a click in it.

A- and A+ scale all of it, text and window together. (The page fits its text to
the window, so neither would do much alone.) The bottom left corner resizes it at
the same scale; sizes are stored as they are at scale 1. The page has a compact arrangement for
small windows, and changes to its full one from 1000x600 up (landscape).

rigpop never acts on the radio: only the page does, when it is clicked.
Putting it away disarms the page's TRANSMIT button and takes the focus off it.

Settings live in ~/.config/rigpop/settings.json; what the page itself
remembers (its tab, and so on), in ~/.local/share/rigpop.
"""

import json
import os
import sys
from urllib.parse import urlsplit

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("WebKit2", "4.1")
import cairo  # noqa: E402
from gi.repository import Gdk, Gio, GLib, Gtk, GtkLayerShell, WebKit2  # noqa: E402

APP_ID = "com.enigmacurry.rigpop"
URL = os.environ.get("RIGPOP_URL", "")
DEV = bool(os.environ.get("RIGPOP_DEV"))
SETTINGS_FILE = os.path.join(GLib.get_user_config_dir(), "rigpop", "settings.json")
DEFAULTS = {
    "portrait": False,
    "pinned": False,
    "scale": 1.4,
    "landscape_size": [1600, 560],
    "portrait_size": [390, 844],
}
MIN_SIZE = (321, 320)
SCALES = (0.8, 3.0)
RETRY_SECONDS = 5

CSS = """
#rigpop-panel { background: #07090b; border: 1px solid #46525c; border-radius: 6px; }
#rigpop-panel.dev { border-color: #ffb000; }
#rigpop-strip { padding: 2px 6px; font-size: @SIZE@px; }
#rigpop-strip > label { color: #7d8a94; letter-spacing: 1px; }
#rigpop-strip button { color: #a8b4bd; letter-spacing: 1px; min-height: 20px; min-width: 24px; padding: 0 4px;
                       border: none; box-shadow: none; background: none; }
#rigpop-strip button:hover { color: #ffffff; background: #1d252b; }
#rigpop-strip button:checked { color: #ffb43a; background: #2a2010; }
#rigpop-grip { color: #7d8a94; font-size: 14px; }
"""

OFFLINE = """<!doctype html><body style="background:#07090b;color:#a8b4bd;
font:16px monospace;display:grid;place-content:center;height:90vh;text-align:center">
<p>The rig page does not answer.<p>Trying again every few seconds."""

# `disarm` is the page's own function; /qso has none.
REST_JS = """if (typeof disarm === "function") disarm();
if (document.activeElement) document.activeElement.blur();"""


def load_settings():
    settings = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE) as f:
            stored = json.load(f)
        for key, default in DEFAULTS.items():
            value = stored.get(key, default)
            if isinstance(default, bool):
                settings[key] = bool(value)
            elif isinstance(default, float):
                settings[key] = min(max(float(value), SCALES[0]), SCALES[1])
            elif len(value) == 2:
                settings[key] = [max(int(v), m) for v, m in zip(value, MIN_SIZE)]
    except (OSError, ValueError, TypeError, AttributeError):
        pass  # the defaults, then
    return settings


def save_settings(settings):
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(settings, f, indent=2)
    os.replace(tmp, SETTINGS_FILE)


class Sized(Gtk.EventBox):
    """Asks for a size as its *natural* one, so a small display can give less."""

    size = (1, 1)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_get_preferred_width(self):
        return min(100, self.size[0]), self.size[0]

    def do_get_preferred_height(self):
        return min(100, self.size[1]), self.size[1]


class RigPop(Gtk.Application):
    def __init__(self):
        super().__init__(
            application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE
        )
        self.window = None
        self.retry = None
        self.drag = None
        self.settings = load_settings()

    def do_command_line(self, cmd):
        args = cmd.get_arguments()[1:]
        if args not in ([], ["--daemon"]):
            print("usage: rigpop [--daemon]", file=sys.stderr)
            return 2
        if self.window is None:
            self._build()
            self.hold()  # stay when hidden
            self.load()
        if not args:
            self.toggle()
        return 0

    # -- showing and hiding

    def toggle(self):
        if self.window.get_visible():
            self.hide()
        else:
            self.window.show()
            self.view.grab_focus()

    def hide(self):
        self.view.evaluate_javascript(REST_JS, -1, None, None, None, None)
        self.window.hide()

    # -- UI

    def _build(self):
        css = self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        # A transparent surface over the whole output (below the bar's
        # exclusive zone), so a click anywhere outside the panel dismisses it.
        win = self.window = Gtk.ApplicationWindow(application=self)
        win.set_app_paintable(True)
        visual = win.get_screen().get_rgba_visual()
        if visual:
            win.set_visual(visual)
        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_namespace(win, "rigpop")
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.OVERLAY)
        for edge in ("TOP", "BOTTOM", "LEFT", "RIGHT"):
            GtkLayerShell.set_anchor(win, getattr(GtkLayerShell.Edge, edge), True)
        win.connect("draw", self._clear)
        win.connect("delete-event", lambda *_a: self.hide() or True)
        win.connect("key-press-event", self._key)

        backdrop = Gtk.EventBox(visible_window=False)
        backdrop.connect("button-press-event", self._outside)
        win.add(backdrop)

        panel = self.panel = Gtk.EventBox()
        panel.set_name("rigpop-panel")
        panel.set_halign(Gtk.Align.END)
        panel.set_valign(Gtk.Align.START)
        panel.set_margin_top(4)
        panel.set_margin_end(8)
        panel.connect("button-press-event", lambda *_a: True)
        panel.connect("size-allocate", lambda *_a: self._apply_input())
        if DEV:
            panel.get_style_context().add_class("dev")
        backdrop.add(panel)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(1)  # inside the border
        panel.add(box)
        box.pack_start(self._strip(), False, False, 0)
        self.view = self._webview()
        over = Gtk.Overlay()
        over.add(self.view)
        over.add_overlay(self._grip())
        self.page = Sized()
        self.page.add(over)
        box.pack_start(self.page, True, True, 0)

        backdrop.show_all()
        self._resize()
        self._apply_pinned()

    def _strip(self):
        strip = Gtk.Box(spacing=2)
        strip.set_name("rigpop-strip")
        self.label = Gtk.Label(xalign=0)
        strip.pack_start(self.label, True, True, 4)

        def button(text, tip, action, kind=Gtk.Button):
            b = kind(label=text, relief=Gtk.ReliefStyle.NONE)
            b.set_tooltip_text(tip)
            b.set_can_focus(False)  # the keyboard is for the page
            if action:
                b.connect("clicked", action)
            strip.pack_start(b, False, False, 0)
            return b

        button("RELOAD", "Load the page again", lambda _b: self.load())
        button("BROWSER", "Open the page in the web browser", self._browser)
        button("TURN", "Landscape or portrait", self._turn)
        self.pin = button("PIN", "Stay open, and share the keyboard", None, Gtk.ToggleButton)
        self.pin.set_active(self.settings["pinned"])
        self.pin.connect("toggled", self._pin)
        button("CLOSE", "Put it away (Esc, when not pinned)", lambda _b: self.hide())
        # Last, at the edge that stays put, so they stay under the pointer.
        button("A−", "Smaller", lambda _b: self._rescale(-0.1))
        button("A+", "Larger", lambda _b: self._rescale(0.1))
        return strip

    def _grip(self):
        grip = Gtk.EventBox()
        grip.set_name("rigpop-grip")
        grip.add(Gtk.Label(label="◣"))
        grip.set_halign(Gtk.Align.START)
        grip.set_valign(Gtk.Align.END)
        grip.set_tooltip_text("Drag to resize")
        grip.add_events(Gdk.EventMask.BUTTON_MOTION_MASK)
        grip.connect("button-press-event", self._grip_down)
        grip.connect("motion-notify-event", self._grip_move)
        grip.connect("button-release-event", self._grip_up)
        grip.connect(
            "realize",
            lambda w: w.get_window().set_cursor(
                Gdk.Cursor.new_from_name(w.get_display(), "nesw-resize")
            ),
        )
        return grip

    def _webview(self):
        data = os.path.join(GLib.get_user_data_dir(), "rigpop")
        cache = os.path.join(GLib.get_user_cache_dir(), "rigpop")
        context = WebKit2.WebContext(
            website_data_manager=WebKit2.WebsiteDataManager(
                base_data_directory=data, base_cache_directory=cache
            )
        )
        view = WebKit2.WebView(web_context=context)
        view.set_background_color(Gdk.RGBA(0.027, 0.035, 0.043, 1))
        view.get_settings().set_enable_developer_extras(DEV)
        view.connect("size-allocate", self._zoom)
        view.connect("decide-policy", self._policy)
        view.connect("load-failed", self._load_failed)
        view.connect("web-process-terminated", lambda *_a: self._try_later())
        return view

    # -- size

    def _size_key(self):
        return "portrait_size" if self.settings["portrait"] else "landscape_size"

    def _resize(self):
        scale = self.settings["scale"]
        w, h = (round(v * scale) for v in self.settings[self._size_key()])
        self.css.load_from_data(CSS.replace("@SIZE@", str(round(11 * scale))).encode())
        self.page.size = (w, h)
        self.label.set_text(f"RIG  {w} × {h}")
        self.page.queue_resize()

    def _rescale(self, by):
        scale = round(self.settings["scale"] + by, 1)
        self.settings["scale"] = min(max(scale, SCALES[0]), SCALES[1])
        save_settings(self.settings)
        self._resize()

    def _zoom(self, view, a):
        """The scale, or less (but not under 1) where the display is too small."""
        scale = self.settings["scale"]
        w, h = self.page.size
        zoom = max(min(scale, 1), scale * min(1, a.width / w, a.height / h))
        if abs(view.get_zoom_level() - zoom) > 0.005:
            view.set_zoom_level(zoom)
            # The page needs it too: vw and vh do not follow the zoom.
            content = view.get_user_content_manager()
            content.remove_all_style_sheets()
            content.add_style_sheet(
                WebKit2.UserStyleSheet(
                    f":root {{ --zoom: {zoom:.3f}; }}",
                    WebKit2.UserContentInjectedFrames.TOP_FRAME,
                    WebKit2.UserStyleLevel.USER,
                    None,
                    None,
                )
            )

    def _turn(self, _b):
        self.settings["portrait"] = not self.settings["portrait"]
        save_settings(self.settings)
        self._resize()

    def _grip_down(self, _w, ev):
        if ev.button == 1:
            # From the size it really has: the display may have given less.
            a = self.view.get_allocation()
            self.drag = (ev.x_root, ev.y_root, a.width, a.height)
        return True

    def _grip_move(self, _w, ev):
        if self.drag:
            x, y, w, h = self.drag
            size = (w + x - ev.x_root, h + ev.y_root - y)
            self.settings[self._size_key()] = [
                max(round(v / self.settings["scale"]), m)
                for v, m in zip(size, MIN_SIZE)
            ]
            self._resize()
        return True

    def _grip_up(self, _w, _ev):
        if self.drag:
            self.drag = None
            save_settings(self.settings)
        return True

    # -- pinned or not

    def _pin(self, button):
        self.settings["pinned"] = button.get_active()
        save_settings(self.settings)
        self._apply_pinned()

    def _apply_pinned(self):
        mode = GtkLayerShell.KeyboardMode
        GtkLayerShell.set_keyboard_mode(
            self.window, mode.ON_DEMAND if self.settings["pinned"] else mode.EXCLUSIVE
        )
        self._apply_input()

    def _apply_input(self):
        """Pinned, only the panel takes clicks; the rest go to what is below."""
        region = None
        if self.settings["pinned"]:
            a = self.panel.get_allocation()
            region = cairo.Region(cairo.RectangleInt(a.x, a.y, a.width, a.height))
        self.window.input_shape_combine_region(region)

    def _outside(self, _w, _ev):
        if not self.settings["pinned"]:
            self.hide()
        return True

    def _key(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape and not self.settings["pinned"]:
            self.hide()
            return True
        return False

    def _clear(self, _w, cr):
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        return False

    # -- the page

    def load(self):
        if self.retry:
            GLib.source_remove(self.retry)
            self.retry = None
        self.view.load_uri(URL)

    def _open_outside(self, uri):
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except GLib.Error as e:
            print(f"rigpop: cannot open {uri}: {e.message}", file=sys.stderr)

    def _browser(self, _b):
        self._open_outside(URL)
        if not self.settings["pinned"]:
            self.hide()

    def _policy(self, _view, decision, kind):
        """The rig's own pages open here, and any other in the web browser."""
        kinds = WebKit2.PolicyDecisionType
        if kind not in (kinds.NAVIGATION_ACTION, kinds.NEW_WINDOW_ACTION):
            return False
        action = decision.get_navigation_action()
        uri = action.get_request().get_uri()
        ours = urlsplit(uri)[:2] == urlsplit(URL)[:2]
        if kind == kinds.NAVIGATION_ACTION and (ours or not uri.startswith("http")):
            return False
        decision.ignore()
        if ours:
            self.view.load_uri(uri)
        elif action.is_user_gesture():
            self._open_outside(uri)
        return True

    def _load_failed(self, view, _event, uri, error):
        if error.matches(WebKit2.NetworkError.quark(), WebKit2.NetworkError.CANCELLED):
            return False
        if error.matches(
            WebKit2.PolicyError.quark(),
            WebKit2.PolicyError.FRAME_LOAD_INTERRUPTED_BY_POLICY_CHANGE,
        ):
            return True
        view.load_alternate_html(OFFLINE, uri, None)
        self._try_later()
        return True

    def _try_later(self):
        if self.retry is None:
            self.retry = GLib.timeout_add_seconds(RETRY_SECONDS, self._try_again)

    def _try_again(self):
        self.retry = None
        self.load()
        return False


if __name__ == "__main__":
    if not URL:
        sys.exit("rigpop: set RIGPOP_URL to the address of the rig page")
    sys.exit(RigPop().run(sys.argv))
