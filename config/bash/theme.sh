# GTK_THEME is exported by the darkMode NixOS profile
# (environment.sessionVariables), so sway-launched apps see it too.
# Omarchy sets its own Qt theming, so leave it alone there.
[[ -d /usr/share/omarchy ]] || export QT_QPA_PLATFORMTHEME=qt5ct
