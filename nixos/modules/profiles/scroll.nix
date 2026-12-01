{ config, lib, pkgs, unstablePkgs, ... }:

# scroll: a sway fork with a scrolling (niri / PaperWM style) layout, as an
# additional login session next to sway. Enable with
# `my.profiles.scroll.enable = true;` (needs the sway profile, whose session
# plumbing, packages and dotfiles it shares).
#
# scroll reads ~/.config/scroll/config (config/scroll/ in this repo), which
# includes the sway config.d/ and layers the scrolling-layout settings and
# bindings on top, so both sessions stay in step.
#
# The login screen then starts scroll by default; F3 in tuigreet picks
# between scroll and sway, and the choice is remembered.

let
  cfg = config.my.profiles.scroll;
  scroll = unstablePkgs.callPackage ../../pkgs/scroll {
    inherit (config.programs.sway) extraSessionCommands;
  };
  sessions = "${config.services.displayManager.sessionData.desktops}/share/wayland-sessions";
in
{
  options.my.profiles.scroll.enable =
    lib.mkEnableOption "the scroll compositor (sway fork with a scrolling layout) as a login session alongside sway";

  config = lib.mkIf cfg.enable {
    assertions = [{
      assertion = config.my.profiles.sway.enable;
      message = "my.profiles.scroll.enable requires my.profiles.sway.enable.";
    }];

    environment.systemPackages = [ scroll ];
    services.displayManager.sessionPackages = [ scroll ];

    services.greetd.settings.default_session.command = lib.mkForce
      "${pkgs.tuigreet}/bin/tuigreet --time --user-menu --sessions ${sessions} --remember-session --cmd scroll";

    # Same portal routing as programs.sway sets for sway
    # (xdg-desktop-portal picks its config by
    # XDG_CURRENT_DESKTOP, which is "scroll" in this session).
    xdg.portal.config.scroll = {
      default = [ "gtk" ];
      "org.freedesktop.impl.portal.ScreenCast" = "wlr";
      "org.freedesktop.impl.portal.Screenshot" = "wlr";
      "org.freedesktop.impl.portal.Inhibit" = "none";
    };
  };
}
