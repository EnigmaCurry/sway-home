{ lib, stdenvNoCC, python3, wrapGAppsHook3, gobject-introspection, gtk3
, gtk-layer-shell, webkitgtk_4_1, glib-networking, gst_all_1
# the address of the rig page
, url
# dev: built from a local sway-home checkout, as for volpop. The dropdown
# then has an amber border, and the web inspector in its context menu.
, dev ? false }:

# rigpop: the rig page of ic705-harness as a dropdown behind waybar's radio
# icon (source: ./rigpop.py). GStreamer is for the audio of past contacts.
stdenvNoCC.mkDerivation {
  name = "rigpop";
  dontUnpack = true;
  nativeBuildInputs = [ wrapGAppsHook3 gobject-introspection ];
  buildInputs = [
    gtk3
    gtk-layer-shell
    webkitgtk_4_1
    glib-networking
    gst_all_1.gstreamer
    gst_all_1.gst-plugins-base
    gst_all_1.gst-plugins-good
    (python3.withPackages (p: [ p.pygobject3 p.pycairo ]))
  ];
  installPhase = ''
    install -Dm755 ${./rigpop.py} $out/bin/rigpop
  '';
  preFixup = ''
    gappsWrapperArgs+=(--set-default RIGPOP_URL ${lib.escapeShellArg url})
  '' + lib.optionalString dev ''
    gappsWrapperArgs+=(--set RIGPOP_DEV 1)
  '';
  meta.mainProgram = "rigpop";
}
