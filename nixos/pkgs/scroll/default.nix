{ lib, stdenv, fetchFromGitHub, symlinkJoin, makeWrapper, writeShellScriptBin
, sway-unwrapped, wlroots, lua5_4, readline, hwdata, glslang, swaybg, dbus
# Shell snippet run once before the compositor starts (the NixOS module
# passes programs.sway.extraSessionCommands).
, extraSessionCommands ? "" }:

# scroll: a sway fork with a scrolling (niri / PaperWM style) layout. It keeps
# sway's config syntax and IPC (it exports SWAYSOCK, so swaymsg and waybar's
# sway/* modules keep working); the binaries are renamed scroll, scrollmsg,
# scrollbar and scrollnag. https://github.com/dawsers/scroll
#
# Not in nixpkgs, and upstream ships no flake. Must be called from
# nixpkgs_unstable: the vendored wlroots needs a newer libdrm than
# nixos-26.05 carries.
let
  unwrapped = stdenv.mkDerivation (finalAttrs: {
    pname = "scroll-unwrapped";
    version = "1.12.21";

    src = fetchFromGitHub {
      owner = "dawsers";
      repo = "scroll";
      tag = finalAttrs.version;
      hash = "sha256-WlCM+g2fY3Kr5B5zf+TVpPHCJpflO/fmAKz9yuoCAsI=";
    };

    strictDeps = true;
    depsBuildBuild = sway-unwrapped.depsBuildBuild or [ ];
    # scroll vendors its own patched wlroots as a meson subproject, so this
    # needs the build inputs of both sway and wlroots (minus nixpkgs' wlroots).
    nativeBuildInputs = sway-unwrapped.nativeBuildInputs
      ++ wlroots.nativeBuildInputs ++ [ glslang hwdata ];
    buildInputs =
      (lib.filter (p: (p.pname or "") != "wlroots") sway-unwrapped.buildInputs)
      ++ wlroots.buildInputs ++ [ lua5_4 readline ];

    mesonFlags = [
      (lib.mesonOption "sd-bus-provider" "libsystemd")
      (lib.mesonEnable "tray" true)
      # link the vendored wlroots statically into the scroll binary
      (lib.mesonOption "default_library" "static")
      (lib.mesonBool "werror" false)
    ];

    meta = {
      description = "i3/sway-compatible Wayland compositor with a scrolling (PaperWM/niri-style) layout";
      homepage = "https://github.com/dawsers/scroll";
      license = lib.licenses.mit;
      platforms = lib.platforms.linux;
      mainProgram = "scroll";
    };
  });

  # Same job as nixpkgs' sway wrapper: session commands once, and a D-Bus
  # session bus for the compositor.
  baseWrapper = writeShellScriptBin "scroll" ''
    set -o errexit
    if [ ! "$_SCROLL_WRAPPER_ALREADY_EXECUTED" ]; then
      export XDG_CURRENT_DESKTOP=scroll
      ${extraSessionCommands}
      export _SCROLL_WRAPPER_ALREADY_EXECUTED=1
    fi
    if [ "$DBUS_SESSION_BUS_ADDRESS" ]; then
      export DBUS_SESSION_BUS_ADDRESS
      exec ${lib.getExe unwrapped} "$@"
    elif [ -n "$XDG_RUNTIME_DIR" ] && [ -S "$XDG_RUNTIME_DIR/bus" ]; then
      export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
      exec ${lib.getExe unwrapped} "$@"
    else
      exec ${dbus}/bin/dbus-run-session ${lib.getExe unwrapped} "$@"
    fi
  '';
in
symlinkJoin {
  pname = "scroll";
  inherit (unwrapped) version;
  paths = [ baseWrapper unwrapped ];
  nativeBuildInputs = [ makeWrapper ];
  # `output ... bg` spawns swaybg from PATH (nixpkgs' sway has the path
  # patched in instead).
  postBuild = ''
    wrapProgram $out/bin/scroll --prefix PATH : ${lib.makeBinPath [ swaybg ]}
  '';
  passthru = {
    inherit unwrapped;
    providedSessions = [ "scroll" ];
  };
  inherit (unwrapped) meta;
}
