#!/usr/bin/env bb

;;; ============================================================
;;; setup-host.bb
;;; ============================================================
;;;
;;; Generate a fresh, self-contained NixOS flake repo for ONE host and
;;; place it on the target install at /mnt/home/<user>/nixos.
;;;
;;; The generated repo holds only this host's config (disko.nix +
;;; hardware.nix + config.nix) and pulls in sway-home as a pinned flake
;;; input -- sway-home itself holds no per-host config. After install it
;;; becomes a normal user-owned git repo you edit and `sudo nixos-rebuild
;;; switch` from (ownership is fixed up by `setup install`, once the user
;;; exists in the installed system).
;;;
;;; Run AFTER `setup disk` (which writes /mnt/etc/nixos/disko.nix and
;;; mounts the target under /mnt). Run `setup install` next.
;;;
;;; One of the `setup-*` installer tools: run as `setup-host`, or via the
;;; dispatcher as `setup host`.
;;; ============================================================

(require '[babashka.pods :as pods])
(pods/load-pod ["script-wizard" "pod"])

(ns setup-host
  (:require [babashka.fs :as fs]
            [babashka.process :as proc]
            [clojure.string :as str]
            [pod.enigmacurry.script-wizard :as sw]))

;; sway-home flake ref the generated host repo depends on (it exports
;; lib.mkHost). Override at runtime with `setup host --sway-home-ref REF`.
(def default-sway-home-ref "github:EnigmaCurry/sway-home/master")

;;; ============================================================
;;; Output / command helpers
;;; ============================================================

(defn stderr [& args]
  (binding [*out* *err*] (apply println args)))

(defn die [& msg]
  (when (seq msg) (binding [*out* *err*] (apply println "ERROR:" msg)))
  (System/exit 1))

(defn root? []
  (= "0" (str/trim (:out (proc/shell {:out :string :continue true} "id" "-u")))))

(defn run!
  "Echo and run a command, inheriting stdio. Dies on a non-zero exit
  unless :check false. Pass :dir to set the working directory."
  [{:keys [check dir] :or {check true}} & args]
  (println (str "+ " (str/join " " args)))
  (let [opts (cond-> {:continue true} dir (assoc :dir dir))
        r (apply proc/shell opts args)]
    (when (and check (not (zero? (:exit r))))
      (die (str "command failed (exit " (:exit r) "): " (str/join " " args))))
    r))

(defn capture
  "Run a command, return trimmed stdout (empty string on failure)."
  [{:keys [dir]} & args]
  (let [opts (cond-> {:out :string :err :string :continue true} dir (assoc :dir dir))
        r (apply proc/shell opts args)]
    (if (zero? (:exit r)) (str/trim (:out r)) "")))

(defn authorized-keys
  "SSH public keys currently authorized to log into the live ISO (baked
  into the image by nix_build_iso.bb). Seeded into the host's config.nix
  so the installed machine is reachable -- public keys, safe to commit."
  []
  (->> ["/etc/ssh/authorized_keys.d/root"
        "/root/.ssh/authorized_keys"
        (str (fs/path (System/getProperty "user.home") ".ssh/authorized_keys"))]
       (mapcat (fn [f] (when (fs/exists? f) (str/split-lines (slurp f)))))
       (map str/trim)
       (filter #(re-find #"^(ssh-|ecdsa-|sk-)" %))
       distinct
       vec))

;;; ============================================================
;;; Generated file contents
;;; ============================================================

(defn flake-nix [{:keys [host user system ref adopt?]}]
  (str
   "{\n"
   "  description = \"NixOS host: " host "\";\n\n"
   "  # sway-home is the shared config library; this repo holds only the\n"
   "  # per-host bits below. Update the pin with `nix flake update`.\n"
   "  inputs.sway-home.url = \"" ref "\";\n\n"
   "  outputs = { self, sway-home, ... }: {\n"
   "    nixosConfigurations." host " = sway-home.lib.mkHost {\n"
   "      hostName = \"" host "\";\n"
   "      userName = \"" user "\";\n"
   ;; Desktop vs server is chosen in config.nix via my.profiles.sway.enable
   ;; (along with every other profile), so there is no profile arg here.
   ;; system defaults to x86_64-linux in mkHost; only emit it otherwise.
   (when (not= system "x86_64-linux")
     (str "      system = \"" system "\";\n"))
   "\n"
   ;; Adopt reuses the installer's hardware-configuration.nix (filesystems
   ;; and all) in place of a disko.nix; the ISO flow generates disko + a
   ;; filesystem-less hardware.nix instead.
   (if adopt?
     (str "      # Per-host config: hardware.nix (the installer's existing\n"
          "      # hardware-configuration.nix, kept WITH its filesystems) and\n"
          "      # config.nix (everything else: locale, packages, services).\n")
     (str "      # Per-host config: disko.nix (disk layout), hardware.nix (detected\n"
          "      # hardware, no filesystems), config.nix (everything else, incl.\n"
          "      # locale, packages, services).\n"))
   "      modules = [\n"
   (when-not adopt? "        ./disko.nix\n")
   "        ./hardware.nix\n"
   "        ./config.nix\n"
   "      ];\n"
   "    };\n"
   "  };\n"
   "}\n"))

;; The composable profiles offered by `setup host` and rendered into the
;; generated config.nix as `my.profiles.<key>.enable` toggles. Each maps to a
;; module in sway-home's nixos/modules/profiles/.
(def profile-catalog
  [["dotfiles" "Shell/CLI home environment (bashrc, ~/.config dotfiles, emacs, CLI tools) -- no GUI"]
   ["sway"    "Sway desktop (greetd login, sway, fonts, firefox; implies dotfiles)"]
   ["scroll"  "scroll compositor (sway fork with a niri-style scrolling layout; needs sway)"]
   ["sound"   "PipeWire audio"]
   ["podman"  "Podman containers (Docker-compatible)"]
   ["flatpak" "Flatpak + Flathub remote"]
   ["libvirt" "libvirt/KVM virtualization (the `vm` command, virt-manager)"]
   ["thunar"  "Thunar file manager (with GVfs / SMB support)"]
   ["bluetooth" "Bluetooth (BlueZ + blueman tray applet)"]
   ["obs"     "OBS Studio (application audio capture, virtual camera)"]
   ["gaming"  "Gaming (Steam, gamescope, Xbox controller driver; needs allowUnfree)"]
   ["emulation" "Foreign-architecture emulation (arm64 on x86_64, or the reverse)"]])

;; Render one aligned `my.profiles.<key>.enable = true;` line: uncommented
;; when selected, a commented example otherwise.
(defn- profile-line [selected [key desc]]
  (let [enabled (contains? selected key)
        lead    (str (if enabled "  " "  # ") "my.profiles." key ".enable")
        pad     (apply str (repeat (max 1 (- 31 (count lead))) \space))]
    (str lead pad "= true;   # " desc "\n")))

(defn config-nix [{:keys [user ssh-keys tz profiles]}]
  (str
   "{ inputs, host, config, pkgs, unstablePkgs, lib, ... }:\n\n"
   "{\n"
   "  # Host-specific overrides. This is imported into the shared sway-home\n"
   "  # configuration, so anything set here wins (use lib.mkForce to beat a\n"
   "  # value that merges).\n\n"
   "  # --- Locale / keyboard ---\n"
   "  time.timeZone = \"" tz "\";\n"
   "  i18n.defaultLocale = \"en_US.UTF-8\";\n"
   "  services.xserver.xkb = { layout = \"us\"; variant = \"\"; options = \"ctrl:nocaps\"; };\n"
   "  console.useXkbConfig = true;\n\n"
   "  # SSH is enabled (key-only) by the shared config. These are the public\n"
   "  # keys allowed to log in as " user ".\n"
   (if (seq ssh-keys)
     (str "  # (Pre-filled from the keys already authorized for you -- add/remove.)\n"
          "  users.users.\"" user "\".openssh.authorizedKeys.keys = [\n"
          (str/join "" (map #(str "    \"" % "\"\n") ssh-keys))
          "  ];\n\n")
     (str "  # WARNING: no keys were found on the ISO. Add at least one or you\n"
          "  # will be locked out (sshd is key-only):\n"
          "  # users.users.\"" user "\".openssh.authorizedKeys.keys = [ \"ssh-ed25519 AAAA...\" ];\n\n"))
   "  # Let `sudo nixos-rebuild --flake ~/nixos` (root) read this\n"
   "  # user-owned repo without git's \"dubious ownership\" error.\n"
   "  programs.git.config.safe.directory = \"/home/" user "/nixos\";\n\n"
   "  # --- Allow incoming network ports ------\n"
   "  # networking.firewall.allowedTCPPorts = [ 22 80 443 ];\n\n"
   "  # --- System-wide /etc/hosts overrides ---\n"
   "  # /etc/hosts is a read-only symlink into the Nix store, so edit it\n"
   "  # declaratively here. Entries apply to every user and to root (handy\n"
   "  # for LAN hostnames, pinning a service to a specific IP, or blackholing\n"
   "  # a domain to 0.0.0.0). Rebuild with `admin switch` to apply.\n"
   "  # networking.hosts = {\n"
   "  #   \"192.168.1.10\" = [ \"nas\" \"nas.lan\" ];\n"
   "  #   \"10.0.0.5\"     = [ \"gitlab.example.com\" ];\n"
   "  #   \"0.0.0.0\"      = [ \"ads.example.com\" ];\n"
   "  # };\n"
   "  # # Or as a free-form /etc/hosts fragment:\n"
   "  # networking.extraHosts = ''\n"
   "  #   192.168.1.10 nas nas.lan\n"
   "  # '';\n\n"
   "  # --- Packages: stable and unstable in one list, no flake.nix edits ---\n"
   "  # environment.systemPackages = [\n"
   "  #   pkgs.btop            # from the stable channel\n"
   "  #   unstablePkgs.zellij  # from nixpkgs-unstable\n"
   "  # ];\n\n"
   "  # --- Enable services ---\n"
   "  # services.printing.enable = true;\n"
   "  # services.qemuGuest.enable = true;   # QEMU guest agent (when this host is a QEMU/KVM VM)\n\n"
   "  # --- Profiles (sway-home) --------------------------------------------\n"
   "  # Composable toggles -- each enables a fully-wired subsystem (daemon,\n"
   "  # groups, packages and all). Defined in nixos/modules/profiles/ in\n"
   "  # sway-home. sway = the graphical desktop; the rest are additive add-ons.\n"
   "  # (Chosen at install time; flip any of these and run `just switch`.)\n"
   (apply str (map #(profile-line profiles %) profile-catalog))
   "\n"
   "  # --- Extra Flatpak apps (needs the flatpak profile above) ------------\n"
   "  # Declared through nix-flatpak: installed on the next rebuild and\n"
   "  # kept updated on every one after. Find app IDs with\n"
   "  # `flatpak search <name>`, on flathub.org, or in the Bazaar app.\n"
   "  # (Apps you install by hand with `flatpak install` are left alone.)\n"
   "  # home-manager.users.\"" user "\".services.flatpak.packages = [\n"
   "  #   \"org.localsend.localsend_app\"\n"
   "  # ];\n"
   "\n"
   "  # --- Appearance ------------------------------------------------------\n"
   "  # Dark UI for GTK4/libadwaita apps (including sandboxed Flatpaks like\n"
   "  # Bazaar, via xdg-desktop-portal-gtk). Only takes effect when the sway\n"
   "  # profile is enabled. Set false for light mode.\n"
   "  my.profiles.darkMode.enable = true;\n"
   "\n"
   "  # --- Optional: Solokey (FIDO2) sudo authentication -------------------\n"
   "  # Touch a hardware key instead of typing a password for sudo. Full\n"
   "  # walkthrough (PIN, registration, the modes, escape hatches) is in the\n"
   "  # book: https://book.rymcg.tech/nixos-workstation/sudo-solokey/\n"
   "  #\n"
   "  # Register your key(s) first, paste the pamu2fcfg line below, uncomment\n"
   "  # this block, then pick ONE mode.\n"
   "  #\n"
   "  # environment.etc.\"u2f_keys\".text = ''\n"
   "  #   " user ":hQ2k...,es256,+presence:tZ9p...,es256,+presence\n"
   "  # '';\n"
   "  # security.pam.u2f.settings = { cue = true; authfile = \"/etc/u2f_keys\"; };\n"
   "  # # Turn u2f on for the sudo PAM service ONLY (not login, ssh, greetd):\n"
   "  # security.pam.services.sudo.u2fAuth = true;\n"
   "  #\n"
   "  # -- Pick ONE mode --\n"
   "  # Mode 1 -- KEY ONLY (no password asked; lose every key => no sudo):\n"
   "  # security.pam.u2f.control            = \"sufficient\";\n"
   "  # security.pam.services.sudo.unixAuth = false;\n"
   "  # Mode 2 -- KEY OR PASSWORD (touch, or fall back to your password):\n"
   "  # security.pam.u2f.control            = \"sufficient\";\n"
   "  # Mode 3 -- KEY AND PASSWORD (real two-factor; both every time):\n"
   "  # security.pam.u2f.control            = \"required\";\n"
   "  #\n"
   "  # -- Optional: also unlock sudo REMOTELY over SSH (Mode 1 or 2 only) --\n"
   "  # Authenticate against a FIDO2 (-sk) SSH key in your forwarded agent, so\n"
   "  # the touch happens on the key in your laptop. Create it with\n"
   "  # `ssh-keygen -t ed25519-sk` and add the public key to authorizedKeys\n"
   "  # above. Connect with `ssh -A`. Do NOT combine with Mode 3 (this path\n"
   "  # is sufficient and short-circuits the second factor).\n"
   "  # security.pam.sshAgentAuth.enable        = true;\n"
   "  # security.pam.services.sudo.sshAgentAuth = true;\n\n"
   "  # --- Desktop programs ---\n"
   "  # programs.firefox.enable = true;\n"
   "  # programs.gnupg.agent = { enable = true; enableSSHSupport = true; };\n"
   "}\n"))

;; sway-home's shell startup runs a git-identity wizard (config/bash/git-setup.sh)
;; on first interactive login when ~/.config/git/config.local is missing
;; user.name or user.email. Writing that file here from the answers we already
;; have keeps the first NixOS login non-interactive.
(defn git-config-local [{:keys [name email branch]}]
  (str
   "# Written by setup-host from the answers given at install time.\n"
   "# Local git identity for this user; not committed to ~/nixos.\n"
   "[user]\n"
   "\tname = " name "\n"
   "\temail = " email "\n"
   "[init]\n"
   "\tdefaultBranch = " branch "\n"))

(defn sway-home-vendor-dir
  "Path, relative to $HOME, where `git vendor` would clone the sway-home
  ref: ~/git/vendor/{org}/{repo} with the org lowercased. Derived from the
  ref so a fork's generated Justfile points at the fork's own checkout."
  [ref]
  (if-let [[_ owner repo] (re-matches #"(?:github|gitlab):([^/]+)/([^/?#]+).*" (str ref))]
    (str "git/vendor/" (str/lower-case owner) "/" repo)
    "git/vendor/enigmacurry/sway-home"))

(defn justfile
  "The per-host Justfile. `admin` (sway-home's config/bash alias) points
  just at it, so these recipe names are the host's admin verbs.

  The flake-* recipes and the `upgrade` pre-check delegate to sway-home's
  bin/flake-sync.bb, which compares every pin against its git upstream.
  They exist because this repo's `nix flake update` cannot pull a
  transitive input forward on its own: sway-home's lockfile is what pins
  emacs, script-wizard and friends, so a commit pushed to one of those
  reaches the machine only once sway-home's lock is bumped and pushed too."
  [{:keys [host ref]}]
  (let [vendor (sway-home-vendor-dir ref)]
    (str/join
     "\n"
     ["set shell := [\"bash\", \"-eu\", \"-o\", \"pipefail\", \"-c\"]"
      "set positional-arguments"
      ""
      "# flake-sync.bb keeps the pin chain (this repo -> sway-home -> source"
      "# repos) in sync. Prefer the sway-home checkout over the ~/bin symlink:"
      "# the checkout is editable, and is the newer copy right after you change"
      "# it. Both are optional -- only the flake-* recipes require it."
      (str "sway_home := env(\"SWAY_HOME\", home_directory() / \"" vendor "\")")
      (str "flake_sync := if path_exists(sway_home / \"bin/flake-sync.bb\") == \"true\" "
           "{ sway_home / \"bin/flake-sync.bb\" } else { home_directory() / \"bin/flake-sync.bb\" }")
      ""
      "# print help"
      "help:"
      "    @just -l"
      ""
      "# Rebuild NixOS and switch to the new generation"
      "switch:"
      (str "    sudo nixos-rebuild switch --flake .#" host)
      ""
      "# Rebuild and test (reverts on reboot)"
      "test:"
      (str "    sudo nixos-rebuild test --flake .#" host)
      ""
      "# Update the sway-home pin (and other inputs)"
      "update:"
      "    #!/usr/bin/env bash"
      "    set -euo pipefail"
      "    # Resolve github: inputs as the logged-in `gh` user when there is one."
      "    # Anonymous api.github.com requests are capped at 60 an hour per IP,"
      "    # and past that nix quietly keeps the stale pin (\"using cached version\")."
      "    nl=$'\\n'"
      "    if [[ \"${NIX_CONFIG:-}\" != *access-tokens* ]] && token=$(gh auth token --hostname github.com 2>/dev/null) && [ -n \"$token\" ]; then"
      "        export NIX_CONFIG=\"${NIX_CONFIG:+$NIX_CONFIG$nl}access-tokens = github.com=$token\""
      "    fi"
      "    nix flake update"
      ""
      "# Update inputs, rebuild and switch; warns if a pin is behind upstream, or --force runs flake-upgrade first"
      "upgrade *flags:"
      "    #!/usr/bin/env bash"
      "    set -euo pipefail"
      "    just=(\"{{ just_executable() }}\" -f \"{{ justfile() }}\")"
      "    force="
      "    for flag in \"$@\"; do"
      "        case \"$flag\" in"
      "            --force) force=1 ;;"
      "            *) echo \"upgrade: unknown option '$flag' (the only one is --force)\" >&2; exit 2 ;;"
      "        esac"
      "    done"
      "    if [ -n \"$force\" ]; then"
      "        # Declining its plan exits non-zero, which stops the upgrade here."
      "        \"${just[@]}\" flake-upgrade"
      "    else"
      "        \"${just[@]}\" _flake-preflight"
      "    fi"
      "    \"${just[@]}\" update"
      "    \"${just[@]}\" switch"
      ""
      "# Upgrade without the pin check (offline, or to deliberately keep the pins)"
      "upgrade-keep-pins: update switch"
      ""
      "# Report which flake pins are behind their github upstreams"
      "flake-check: _have-flake-sync"
      "    #!/usr/bin/env bash"
      "    set -uo pipefail"
      "    {{ flake_sync }} check"
      "    status=$?"
      "    # 3 means \"a pin is stale\": a finding to act on, not a failure to report."
      "    if [ \"$status\" = 3 ]; then exit 0; else exit \"$status\"; fi"
      ""
      "# Pull every pin forward (push source repos, bump sway-home's locks, relock here)"
      "flake-upgrade: _have-flake-sync"
      "    @{{ flake_sync }} upgrade"
      ""
      "# Warn before a rebuild that would silently use stale pins. Skipped without"
      "# complaint when flake-sync.bb is absent (a host with no sway-home checkout"
      "# cannot bump the upstream locks anyway) -- so `upgrade` still works there."
      "_flake-preflight:"
      "    #!/usr/bin/env bash"
      "    set -euo pipefail"
      "    if [ -x \"{{ flake_sync }}\" ]; then"
      "        {{ flake_sync }} preflight"
      "    fi"
      ""
      "_have-flake-sync:"
      "    #!/usr/bin/env bash"
      "    set -euo pipefail"
      "    if [ ! -x \"{{ flake_sync }}\" ]; then"
      "        echo \"flake-sync.bb not found at {{ flake_sync }}\" >&2"
      "        echo \"Clone sway-home to {{ sway_home }}, set SWAY_HOME to where it lives,\" >&2"
      "        echo \"or use 'upgrade-keep-pins' to rebuild without the pin check.\" >&2"
      "        exit 1"
      "    fi"
      ""
      "# --- Development: try the local sway-home checkout without publishing it ---"
      "# The dev-* recipes build this host against the checkout at {{ sway_home }}"
      "# as it is on disk -- uncommitted and untracked files included -- in place"
      "# of the pinned revision. flake.lock is not touched, so nothing here can"
      "# leak into a commit; `switch` (or a reboot) returns to the pinned config."
      "# The checkout's own flake.lock still decides nixpkgs and its other inputs."
      "dev_override := \"--override-input sway-home path:\" + sway_home + \" --no-write-lock-file\""
      ""
      "# Build against the local sway-home checkout and show what would change (activates nothing)"
      "dev-build: _have-sway-home"
      (str "    nixos-rebuild build --flake .#" host " {{ dev_override }}")
      "    nix store diff-closures /run/current-system ./result"
      ""
      "# Activate a build of the local sway-home checkout (no boot entry; reverts on reboot)"
      "dev-test: _have-sway-home"
      (str "    sudo nixos-rebuild test --flake .#" host " {{ dev_override }}")
      ""
      "_have-sway-home:"
      "    #!/usr/bin/env bash"
      "    set -euo pipefail"
      "    if [ ! -f \"{{ sway_home }}/flake.nix\" ]; then"
      "        echo \"No sway-home checkout at {{ sway_home }}\" >&2"
      "        echo \"Clone it there, or set SWAY_HOME to where it lives.\" >&2"
      "        exit 1"
      "    fi"
      ""
      "# Run git in this config repo from any directory (e.g. admin git status)"
      "git *args:"
      "    @git -C \"{{justfile_directory()}}\" \"$@\""
      ""])))

(def gitignore "result\nresult-*\n")

;;; ============================================================
;;; CLI
;;; ============================================================

(defn usage []
  (println "Usage: setup-host [options]   (or: setup host [options])")
  (println)
  (println "Generate a per-host NixOS flake repo that depends on sway-home, then")
  (println "commit it. Two flows:")
  (println)
  (println "  (default)  ISO install: writes /mnt/home/<user>/nixos, run as root")
  (println "             after `setup disk` (uses disko + a filesystem-less hardware.nix).")
  (println "  --adopt    Adopt an existing install (e.g. the official NixOS installer):")
  (println "             writes ~/nixos as your normal user, reusing the existing")
  (println "             /etc/nixos/hardware-configuration.nix instead of disko. Run")
  (println "             `sudo nixos-rebuild switch` yourself afterward.")
  (println)
  (println "Options:")
  (println "  --host NAME           Hostname (prompted if omitted).")
  (println "  --user NAME           Primary username (prompted; --adopt defaults to you).")
  (println "  --profiles LIST       Comma-separated profiles to enable: sway,sound,podman,flatpak,libvirt,thunar,bluetooth,obs,gaming,emulation.")
  (println "                        Multi-select prompt if omitted; none = minimal server.")
  (println "  --git-name NAME       Git user.name for the first user's ~/.config/git/config.local")
  (println "                        (skips the first-login git identity wizard).")
  (println "  --git-email EMAIL     Git user.email (required if --git-name is given).")
  (println "  --git-branch NAME     Git init.defaultBranch (default: master).")
  (println "  --adopt               Adopt the running system instead of a /mnt install target.")
  (println "  --sway-home-ref REF   Override the sway-home flake ref.")
  (println "  --root DIR            Target mount (default: /mnt; ignored with --adopt).")
  (println "  -h, --help            Show help."))

(defn parse-args [args]
  (loop [args args opts {:root "/mnt" :ref default-sway-home-ref}]
    (if-let [a (first args)]
      (case a
        "--host"          (recur (drop 2 args) (assoc opts :host (second args)))
        "--user"          (recur (drop 2 args) (assoc opts :user (second args)))
        "--profiles"      (recur (drop 2 args) (assoc opts :profiles (set (remove str/blank? (str/split (second args) #",")))))
        "--profile"       (recur (drop 2 args) (update opts :profiles (fnil conj #{}) (second args)))
        "--git-name"      (recur (drop 2 args) (assoc opts :git-name (second args)))
        "--git-email"     (recur (drop 2 args) (assoc opts :git-email (second args)))
        "--git-branch"    (recur (drop 2 args) (assoc opts :git-branch (second args)))
        "--sway-home-ref" (recur (drop 2 args) (assoc opts :ref (second args)))
        "--adopt"         (recur (drop 1 args) (assoc opts :adopt true))
        "--root"          (recur (drop 2 args) (assoc opts :root (second args)))
        ("-h" "--help")   (do (usage) (System/exit 0))
        (do (stderr "Unknown option:" a) (usage) (System/exit 2)))
      opts)))

;;; ============================================================
;;; Main
;;; ============================================================

(defn -main []
  (let [opts   (parse-args *command-line-args*)
        adopt? (:adopt opts)
        ;; ISO flow installs into a mounted target (/mnt); adopt runs on the
        ;; already-booted system and builds the repo in the live root.
        root   (if adopt? "/" (:root opts))]
    (when (and (not adopt?) (not (root?)))
      (die "must run as root (it writes under" (str root "/home") "and runs nixos-generate-config)."))
    (when (and adopt? (root?))
      (die "run --adopt as your normal user, not root -- it builds ~/nixos and git-inits it as you."))
    (doseq [bin (cond-> ["nix" "git"] (not adopt?) (conj "nixos-generate-config"))]
      (when-not (fs/which bin) (die (str "'" bin "' not found."))))
    (when-not (fs/exists? root)
      (die (str root " does not exist -- run `setup disk` first to mount the target.")))
    (let [disko-src   (str (fs/path root "etc/nixos/disko.nix"))
          hw-existing (str (fs/path root "etc/nixos/hardware-configuration.nix"))]
      (when (and (not adopt?) (not (fs/exists? disko-src)))
        (die (str disko-src " not found -- run `setup disk` first.")))
      (when (and adopt? (not (fs/exists? hw-existing)))
        (die (str hw-existing " not found -- expected on a machine installed by\n"
                  "the official NixOS installer. --adopt reuses it instead of disko.")))

      (println (if adopt?
                 "== Adopt this machine as a sway-home host =="
                 "== Generate a per-host NixOS config =="))
      (println)

      (let [host (or (:host opts) (str/trim (sw/ask "Hostname" :default "nixos")))
            user (or (:user opts)
                     (if adopt?
                       (str/trim (sw/ask "Primary username" :default (str/trim (capture {} "id" "-un"))))
                       (loop []
                         (let [u (str/trim (sw/ask "Primary username"))]
                           (if (str/blank? u)
                             (do (println "Username is required.") (recur))
                             u)))))
            tz   (str/trim (sw/ask "Time zone" :default "America/Denver"))
            ;; Git identity for this user's ~/.config/git/config.local. If the
            ;; caller passed --git-name/--git-email, use those verbatim; else
            ;; prompt (blank name = skip and let the first-login wizard handle
            ;; it). We require email whenever name is provided so we never
            ;; write a half-filled file that would re-trigger the wizard.
            git-cfg (if-let [n (some-> (:git-name opts) str/trim not-empty)]
                      {:name   n
                       :email  (or (some-> (:git-email opts) str/trim not-empty)
                                   (die "--git-name requires --git-email"))
                       :branch (or (some-> (:git-branch opts) str/trim not-empty) "master")}
                      (let [n (str/trim (sw/ask "Git user.name for commits (blank to skip; you'll be prompted on first login)" :default ""))]
                        (when-not (str/blank? n)
                          {:name   n
                           :email  (loop []
                                     (let [e (str/trim (sw/ask "Git user.email"))]
                                       (if (str/blank? e)
                                         (do (println "Email is required.") (recur))
                                         e)))
                           :branch (str/trim (sw/ask "Git init.defaultBranch" :default "master"))})))
            profiles (or (:profiles opts)
                         (let [labels     (mapv (fn [[k d]] (str k " - " d)) profile-catalog)
                               label->key (zipmap labels (map first profile-catalog))
                               chosen     (sw/select "Select profiles to enable (space toggles, enter confirms; none = minimal server):" labels)]
                           (set (keep label->key chosen))))
            ssh-keys (authorized-keys)
            system (str/trim (capture {} "nix" "eval" "--impure" "--raw" "--expr" "builtins.currentSystem"))
            system (if (str/blank? system) "x86_64-linux" system)
            repo (if adopt?
                   (str (fs/path (System/getProperty "user.home") "nixos"))
                   (str (fs/path root "home" user "nixos")))]

        (when (and (str/blank? host) (str/blank? user))
          (die "hostname and username are required."))

        (let [exists? (fs/exists? repo)]
          (println)
          (println "================ Review =================")
          (println "Hostname:     " host)
          (println "Username:     " user)
          (println "Profiles:     " (if (seq profiles) (str/join " " (sort profiles)) "(none -- minimal server, sshd only)"))
          (println "Time zone:    " tz)
          (println "Git identity: " (if git-cfg
                                      (str (:name git-cfg) " <" (:email git-cfg) ">  (defaultBranch=" (:branch git-cfg) ")")
                                      "(skipped -- shell will prompt on first login)"))
          (println "System:       " system)
          (println "Disk:         " (if adopt? "reuse existing partitions (no disko)" "disko (from `setup disk`)"))
          (println "SSH keys:     " (if (seq ssh-keys)
                                      (str (count ssh-keys) (if adopt? " (from your authorized_keys)" " (seeded from ISO)"))
                                      "NONE FOUND -- you must add one in config.nix"))
          (println "sway-home:    " (:ref opts))
          (println "Host repo:    " repo (when exists? "  (EXISTS -- will be overwritten)"))
          (println "=========================================")
          (println)
          (when-not (sw/confirm "Generate this host config?" :default :yes)
            (println "Aborted.") (System/exit 0))
          ;; Overwrite an existing repo (re-runnable dev loop) after confirm.
          (when exists? (fs/delete-tree repo)))

        ;; 1. Hardware. ISO: generate it WITHOUT filesystems (disko owns those).
        ;;    Adopt: reuse the installer's hardware-configuration.nix as-is,
        ;;    keeping the filesystems it detected (there is no disko).
        (println)
        (if adopt?
          (println "== Reusing existing hardware-configuration.nix (with filesystems) ==")
          (do (println "== Detecting hardware (nixos-generate-config --no-filesystems) ==")
              (run! {} "nixos-generate-config" "--root" root "--no-filesystems")))
        (let [hw-src hw-existing]
          (when-not (fs/exists? hw-src)
            (die (str "expected " hw-src " after nixos-generate-config.")))

          ;; 2. Assemble the host repo.
          (println)
          (println "== Writing host repo:" repo "==")
          (fs/create-dirs repo)
          (when-not adopt?
            (fs/copy disko-src (fs/path repo "disko.nix") {:replace-existing true}))
          (fs/copy hw-src (fs/path repo "hardware.nix") {:replace-existing true})
          (spit (str (fs/path repo "flake.nix"))
                (flake-nix {:host host :user user :system system :ref (:ref opts) :adopt? adopt?}))
          (spit (str (fs/path repo "config.nix")) (config-nix {:user user :ssh-keys ssh-keys :tz tz :profiles profiles}))
          (spit (str (fs/path repo "Justfile")) (justfile {:host host :ref (:ref opts)}))
          (spit (str (fs/path repo ".gitignore")) gitignore)
          (doseq [f (cond->> ["flake.nix" "hardware.nix" "config.nix" "Justfile" ".gitignore"]
                      (not adopt?) (cons "disko.nix"))]
            (println (str "  wrote " f)))

          ;; Pre-seed the user's git identity so sway-home's first-login shell
          ;; wizard (config/bash/git-setup.sh) sees the file populated and
          ;; stays silent. ISO path writes into /mnt; `setup install` chowns
          ;; /home/<user> recursively so ownership sorts itself out.
          (when git-cfg
            (let [home-dir (if adopt?
                             (System/getProperty "user.home")
                             (str (fs/path root "home" user)))
                  git-dir  (fs/path home-dir ".config" "git")
                  git-file (fs/path git-dir "config.local")]
              (fs/create-dirs git-dir)
              (spit (str git-file) (git-config-local git-cfg))
              (println (str "  wrote " git-file))))

          ;; 3. Show the generated flake (the part that wires it together).
          (println)
          (println "---------------- flake.nix ----------------")
          (print (slurp (str (fs/path repo "flake.nix"))))
          (println "-------------------------------------------")

          ;; 4. Init git and pin sway-home (fetches it -> flake.lock).
          (println)
          (println "== Initializing git + pinning inputs ==")
          (run! {:dir repo} "git" "init" "-q" "-b" "main")
          (run! {:dir repo} "git" "add" "-A")
          (println)
          (println "== Resolving sway-home (nix flake lock) ==")
          (run! {:dir repo} "nix" "--extra-experimental-features" "nix-command flakes"
                "flake" "lock")
          (run! {:dir repo} "git" "add" "flake.lock")
          (run! {:dir repo} "git"
                "-c" "user.name=setup-host" "-c" "user.email=setup-host@localhost"
                "commit" "-q" "-m" (str "Initial config for " host))

          (println)
          (println "== git log ==")
          (run! {:dir repo} "git" "--no-pager" "log" "--oneline" "-1" "--stat")

          (println)
          (println "✅ Host repo ready at" repo)
          (when-not adopt?
            (println "   (still root-owned; `setup install` fixes ownership after install.)"))
          (println)
          (println "Next step:")
          (if adopt?
            (println (str "  cd " repo " && sudo nixos-rebuild switch --flake .#" host))
            (println (str "  setup install   # nixos-install --flake " repo "#" host))))))))

(-main)
