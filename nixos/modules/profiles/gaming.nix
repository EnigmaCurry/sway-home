{ config, lib, ... }:

# Gaming: Steam, gamescope (also offered as a login session), and the
# xone driver for Xbox One / Series controllers and their wireless
# dongle. Enable with `my.profiles.gaming.enable = true;`.
#
# Steam and the xone dongle firmware are unfree, so the host must also
# set `nixpkgs.config.allowUnfree = true;` (or an allowUnfreePredicate).
# That is left to the host on purpose: it is a system-wide policy, not
# something a profile should flip as a side effect.

let
  inherit (lib) mkEnableOption mkIf;
  cfg = config.my.profiles.gaming;
in
{
  options.my.profiles.gaming.enable =
    mkEnableOption "Gaming (Steam, gamescope, Xbox controller driver; needs allowUnfree)";

  config = mkIf cfg.enable {
    programs.steam = {
      enable = true;
      remotePlay.openFirewall = true;                # Steam Remote Play
      dedicatedServer.openFirewall = true;           # Source Dedicated Server
      localNetworkGameTransfers.openFirewall = true; # Local Network Game Transfers
      gamescopeSession.enable = true;
    };
    programs.gamescope.enable = true;
    hardware.xone.enable = true;
  };
}
