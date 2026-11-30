{ config, lib, pkgs, ... }:

# Virtual cameras (v4l2loopback): loopback capture devices, for anything
# that needs to *write* a video stream other programs can open as a
# webcam. Declare one per attribute, keyed by its /dev/videoN number:
#
#   my.virtualCameras."10" = "Android";   # /dev/video10, card label "Android"
#
# Every module that wants a device adds its own entry (the obs profile
# claims /dev/video11) and they are merged into a single modprobe line.
# That merging is the reason this option exists: boot.extraModprobeConfig
# is a string that concatenates, so two modules each writing their own
# `options v4l2loopback ...` line would hand the module two conflicting
# device counts.
#
# Pinned numbers, because without `video_nr` the module picks the first
# free minor, which moves depending on what real hardware grabbed first
# -- and producers (scrcpy, OBS) want a device path in a config file.
#
# `devices=N` is not redundant with an N-element `video_nr`. As of 0.15
# the module creates nothing on its own: it registers /dev/v4l2loopback
# and waits for `v4l2loopback-ctl add`. `devices` is the opt-out, and it
# is read before video_nr is consulted, so both are needed.
#
# `exclusive_caps=1` makes a device announce itself as OUTPUT-only until
# a producer opens it, then flip to CAPTURE-only. Consumers that
# enumerate cameras up front (Chromium, Firefox, anything via pipewire)
# otherwise offer an idle loopback in the device picker, where selecting
# it yields a black frame.

let
  cfg = config.my.virtualCameras;
  numbers = lib.sort (a: b: a < b) (map lib.toInt (lib.attrNames cfg));
  label = n:
    let l = cfg.${toString n};
    in if lib.hasInfix " " l then ''"${l}"'' else l;
  commas = lib.concatStringsSep ",";
in
{
  options.my.virtualCameras = lib.mkOption {
    type = lib.types.attrsOf (lib.types.strMatching ''[^,"]+'');
    default = { };
    example = { "10" = "Android"; };
    description = ''
      v4l2loopback devices to create at boot: /dev/videoN number -> card
      label (the name shown in camera pickers; no commas or quotes).
    '';
  };

  config = lib.mkIf (cfg != { }) {
    boot.extraModulePackages = [ config.boot.kernelPackages.v4l2loopback ];
    boot.kernelModules = [ "v4l2loopback" ];
    boot.extraModprobeConfig = ''
      options v4l2loopback devices=${toString (lib.length numbers)} video_nr=${commas (map toString numbers)} card_label=${commas (map label numbers)} exclusive_caps=${commas (map (_: "1") numbers)}
    '';

    # v4l-utils: `v4l2-ctl --list-devices` (confirm the devices exist and
    # carry the right labels), `v4l2-ctl -d10 --all` (the format a
    # producer negotiated). v4l2loopback-ctl adds, removes and queries
    # devices at runtime, the only way to change one without a reboot.
    environment.systemPackages = [
      pkgs.v4l-utils
      config.boot.kernelPackages.v4l2loopback.bin
    ];
  };
}
