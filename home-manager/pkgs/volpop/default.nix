{ lib, stdenvNoCC, python3, wrapGAppsHook3, gobject-introspection, gtk3
, gtk-layer-shell, librsvg, adwaita-icon-theme
# dev: built from a local sway-home checkout (admin dev-test), not a pinned
# revision. The dropdown then wears a "DEV BUILD" banner and accent border.
, dev ? false }:

# volpop: the volume dropdown behind waybar's volume module (source:
# ./volpop.py). Shows the default output/input and *pinned* streams (other
# playing streams unfold on request): sliders that stay in the menu whether or not the stream
# is live, matched by application + title substring (a Firefox tab is its
# own stream, named after the tab title). A pin's volume is re-applied
# whenever a matching stream appears. Pins are created from the menu and
# kept in ~/.config/volpop/pins.json.
stdenvNoCC.mkDerivation {
  name = "volpop";
  dontUnpack = true;
  nativeBuildInputs = [ wrapGAppsHook3 gobject-introspection ];
  buildInputs = [
    gtk3
    gtk-layer-shell
    librsvg # SVG loader for the symbolic icons
    (python3.withPackages (p: [ p.pygobject3 p.pulsectl ]))
  ];
  installPhase = ''
    install -Dm755 ${./volpop.py} $out/bin/volpop
  '';
  # A bare sway session has no full icon theme; the pin and microphone
  # icons come from Adwaita.
  preFixup = ''
    gappsWrapperArgs+=(--prefix XDG_DATA_DIRS : ${adwaita-icon-theme}/share)
  '' + lib.optionalString dev ''
    gappsWrapperArgs+=(--set VOLPOP_DEV 1)
  '';
}
