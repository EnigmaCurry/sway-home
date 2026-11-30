{ config, lib, ... }:

# Bluetooth: the BlueZ stack plus blueman. The sway config already
# autostarts blueman-applet (tray icon) when it is on PATH and has
# floating-window rules for blueman-manager, so this is all a sway host
# needs. Enable with `my.profiles.bluetooth.enable = true;`.

let
  inherit (lib) mkEnableOption mkIf;
  cfg = config.my.profiles.bluetooth;
in
{
  options.my.profiles.bluetooth.enable =
    mkEnableOption "Bluetooth (BlueZ + blueman tray applet)";

  config = mkIf cfg.enable {
    hardware.bluetooth = {
      enable = true;
      powerOnBoot = true;
      settings.General.Experimental = true; # battery reporting for BLE devices
    };
    services.blueman.enable = true;
  };
}
