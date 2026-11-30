{ config, lib, pkgs, ... }:

# Foreign-architecture emulation (binfmt_misc + QEMU user mode): run and
# build arm64 binaries on an x86_64 host, or the reverse. The main use is
# Podman building images for the other architecture
# (`podman build --platform linux/arm64`). Enable with
# `my.profiles.emulation.enable = true;`.
#
# preferStaticEmulators is the part that matters: it is what sets the
# binfmt "F" (fix-binary) flag, so the kernel opens the emulator once at
# registration instead of looking it up inside each container's mount
# namespace, where /nix/store does not exist. Without it the registration
# exists but emulation fails in containers and chroots.

let
  inherit (lib) mkEnableOption mkIf mkOption types;
  cfg = config.my.profiles.emulation;
  native = pkgs.stdenv.hostPlatform.system;
in
{
  options.my.profiles.emulation = {
    enable = mkEnableOption "Foreign-architecture emulation (arm64 on x86_64, or the reverse)";

    systems = mkOption {
      type = types.listOf types.str;
      default =
        if native == "x86_64-linux" then [ "aarch64-linux" ]
        else if native == "aarch64-linux" then [ "x86_64-linux" ]
        else [ ];
      defaultText = lib.literalMD "the other of `x86_64-linux` / `aarch64-linux`";
      example = [ "aarch64-linux" "riscv64-linux" ];
      description = "Systems to register QEMU user-mode emulators for.";
    };
  };

  config = mkIf cfg.enable {
    boot.binfmt = {
      emulatedSystems = cfg.systems;
      preferStaticEmulators = true;
    };
  };
}
