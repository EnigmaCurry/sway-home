{ config, lib, pkgs, ... }:

# OBS Studio, with per-application audio capture and a virtual camera on
# /dev/video11. Enable with `my.profiles.obs.enable = true;`.

let
  inherit (lib) mkEnableOption mkIf;
  cfg = config.my.profiles.obs;
in
{
  options.my.profiles.obs.enable =
    mkEnableOption "OBS Studio (application audio capture, virtual camera)";

  config = mkIf cfg.enable {
    # Via the module rather than environment.systemPackages, because it is
    # the only way to get a plugin in: plugins have to be visible to OBS
    # through its own plugin path, which means wrapping the binary
    # (pkgs.wrapOBS), and the module does that wrapping.
    programs.obs-studio = {
      enable = true;

      plugins = [
        # "Application Audio Capture (PipeWire)" -- capture one program's
        # audio stream as a source. OBS has no built-in way to do that on
        # Linux: the bundled linux-pipewire.so is screen/window capture
        # and a camera source only, and its PulseAudio sources take a
        # whole output device or an input, nothing per-application.
        pkgs.obs-studio-plugins.obs-pipewire-audio-capture
      ];

      # enableVirtualCamera is deliberately left off. It appends its own
      # `options v4l2loopback ...` line to extraModprobeConfig, which
      # would conflict with the one my.virtualCameras writes (see
      # ../virtual-cameras.nix). The entry below gives OBS its device.
    };

    # What "Start Virtual Camera" writes to.
    my.virtualCameras."11" = "OBS Virtual Camera";
  };
}
