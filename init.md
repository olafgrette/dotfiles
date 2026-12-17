# Setting up a machine

Operational notes for `init.sh`, `aconf.sh`, and the Arch system layer. The
README covers what this repository is; this file covers what to type.

## Layers

- `install.sh` — the portable `$HOME` layer. Runs on personal, work, and remote
  hosts, including unknown hosts. `--background` skips Dux setup, Starship
  installation, shader downloads, and Linux user lingering. Python 3 is required
  for the shared installation lock.
- `aconf.sh` — the Arch system layer: explicit packages, reviewed `/etc`, unit
  enablement. Refuses any host not listed in `personal-hosts`, and any host
  that is not Arch.
- `init.sh` — once per box. Runs the system layer, then `dms setup`, then
  `install.sh`.

Declarations live in `aconfmgr/`, at the top level rather than under `.config/`,
because they are not part of the `$HOME` mirror and were never linked into it.

## Fresh personal Arch host

The installer reads the eligible hostnames from `personal-hosts`.

1. **Set the hostname first.** `sudo hostnamectl set-hostname <short>`.
   `init.sh` refuses to run as root, before the hostname is set, or on a host
   absent from `personal-hosts`.
2. **Btrfs root with a configured Timeshift.** `apply` creates a snapshot
   before it changes anything and aborts if that fails. Timeshift's own
   configuration is not managed — set it up by hand.

3. **Clean up orphans before the first apply.** aconfmgr prunes orphaned
   packages recursively, so anything left over from installation gets swept as
   a side effect of convergence. Do it deliberately instead:

   ```sh
   pacman -Qdtq | sudo pacman -Rns -
   ```

4. **Run it.**

   ```sh
   curl -fsSL https://raw.githubusercontent.com/olafgrette/dotfiles/main/init.sh | sh
   ```

   It clones over HTTPS if needed, delegates to `aconf.sh apply`, stops to ask
   for `dms setup` if `~/.config/hypr` is missing, then runs `install.sh`.
   An existing `~/dotfiles` is left alone; it prints the `git remote set-url`
   to flip to SSH.

5. **Enroll what stays manual.** Nothing here starts or restarts services.
   The common aconfmgr layer globally enables the Drive user service, but its
   path condition leaves it inactive until the local rclone config exists:

   ```sh
   ./aconf.sh apply       # already completed when init.sh succeeds
   secret-sync pull       # create gdrive: with its Bitwarden OAuth client
   rclone config reconnect gdrive:  # obtain the user OAuth token
   systemctl --user start rclone-gdrive.service
   ```

   `rclone config` obtains the Google OAuth token. Bitwarden supplies only the
   OAuth client ID and client secret; the token remains local and writable.

## What the first apply writes

Most managed objects are common intent, so a fresh host gets almost all of them
on the first run. Two are worth knowing about in advance:

- **`/etc/pacman.conf`** is replaced with this repository's copy — the current
  pacnew with `[multilib]` and the signed OpenAI repository enabled. Extra
  repositories configured on the new machine would be overwritten.
- **`/etc/locale.gen`** is reduced to the single `en_US.UTF-8` line. `aconf.sh`
  runs `locale-gen` in its postflight, so the locale is regenerated
  immediately.

`aconfmgr apply` uses its normal prompts to review change groups before applying them.

On a new machine, `aconf.sh apply` downloads and runs the official OpenAI Arch
installer after confirmation and the Timeshift snapshot, before aconfmgr runs.
This imports the verified signing key and installs `chatgpt-bin`, with a full
system upgrade and pacman's normal confirmation. It then refreshes the online
repository with another full upgrade transaction: the installer uses a temporary
repository for its verified initial package. Bootstrap is skipped when the
OpenAI repository, its sync database, and `chatgpt-bin` are already present.
Failures stop the apply and can be retried. The keyring stays machine-local.
No separate ChatGPT setup is needed before `init.sh`.

## Host intent

At boot, systemd-tmpfiles seeds Dux Greeter's session memory with
`hyprland-uwsm.desktop` if the memory file is absent. Fresh machines default to
UWSM-managed Hyprland; existing session selections remain unchanged.

A declared host with no file under `aconfmgr/hosts/` converges against common
intent alone and prints a warning — a new machine must be able to bootstrap
before anyone has written its host file. Write the overlay afterward.

Only hardware belongs there. The exception is `hosts/hyprvm`, a disposable
test VM, which also drops heavy apps it never runs. `hosts/lightshow` is AMD
microcode, the NVIDIA stack, Xorg helpers and virtualization; `hosts/olaf-x1c`
is Intel microcode and the userspace half of Intel Arc graphics. Everything
else — locale, timezone, pacman, FUSE, greetd, the Timeshift scheduler, boot
entries — is common.

## Other hosts

For Fedora and other hosts using the HOME layer:

```sh
git clone https://github.com/olafgrette/dotfiles.git ~/dotfiles
~/dotfiles/install.sh
./readiness.sh
```

No system layer. `readiness.sh` reports what is missing without installing it.

## Day to day

```sh
./aconf.sh lint     # compile and lint the configuration
./aconf.sh diff     # managed-file drift; packages are not included
./aconf.sh save     # capture inverse drift to aconfmgr/99-unsorted.sh
./aconf.sh apply    # snapshot, confirm, converge
```

`save` writes what the system has that the configuration does not. Review
`99-unsorted.sh`, move anything wanted into real declarations, and empty it —
`apply` should never run with unsorted intent outstanding.

`diff` compares file contents and symlinks only. It does not compare packages,
and it does not compare file modes. Those need checking separately:

```sh
comm -3 <(pacman -Qeq | sort) <(awk '
    { p = ($2 == "--foreign") ? $3 : $2 }
    $1 == "AddPackage"    { declared[p] = 1 }
    $1 == "RemovePackage" { delete declared[p] }
    END { for (p in declared) print p }' aconfmgr/20-packages.sh \
    aconfmgr/30-system.sh aconfmgr/hosts/$(uname -n) | sort)
```

Empty output means declared intent and installed explicit packages agree.

## If an apply goes wrong

Nothing restores automatically. `aconf.sh` creates a Timeshift snapshot
commented `pre-aconfmgr-<host>-<timestamp>` before it touches anything.

```sh
sudo timeshift --list
sudo timeshift --restore --snapshot '<name>'
```

The transaction does not modify the EFI bootloader, so the restore does not
need to rewrite it. On lightshow `/home` is a separate `@home` subvolume
excluded from backup, so a restore reverts the system and the package database
without touching `$HOME` — verify that holds on any other machine before
relying on it.

## Secrets

The repository is public and `aconfmgr/99-scope.sh` is fail-closed: every
`/etc` path is ignored unless a declaration registers it. That is deliberate,
and it is what keeps `/etc/cloudflared/`, the ufw rules, `sshd_config`, and
network configuration out.

Credentials live outside the repository and are set up by hand on each machine:
`~/.config/rclone/rclone.conf`, tailscale state, cloudflared tunnel
credentials, SSH host keys. The common aconfmgr layer owns the rclone user unit
and its global enablement, but not this user-owned config.

Personal file secrets can be materialized explicitly from Bitwarden with:

```sh
secret-sync pull
```

`secret-sync` and `private-sync` refuse hosts absent from `personal-hosts`
before accessing Bitwarden or Drive. Neither has a bypass flag.

This is deliberately manual: it prompts for a fresh vault unlock, fetches the
current vault, shows every destination it will change, confirms with a default
of no, writes atomically, and locks the CLI vault on exit. It is never run by
`install.sh` or `background-startup`.

The two Bitwarden item IDs and their destinations are fixed in the Fish
function. The SSH Key item writes its verified `privateKey`/`publicKey` pair to
`~/.ssh/id_ed25519` and `.pub` with modes `0600`/`0644`; the existing native SSH
agent remains the consumer. The Google OAuth Login item's username/password
populate `client_id` and `client_secret` in the `[gdrive]` remote. OAuth tokens
and every other rclone setting remain local and writable.

When `rclone.conf` or its `[gdrive]` remote is absent, `secret-sync` creates a
minimal remote with `type = drive`, `scope = drive`, and the Bitwarden client
credentials. Run `rclone config reconnect gdrive:` afterward to obtain the
Google OAuth token. Later pulls preserve that mutable token. The token and all
other machine enrollment state remain unmanaged.

### Encrypted personal SSH configuration

`private-sync ssh` uses rclone crypt and bisync for one file:
`~/.ssh/config.shared`. Only `gdrive:private-sync/` contains encrypted data;
the rest of Drive is unchanged. The encrypted `ssh/` subtree holds the shared
config, an access-check sentinel, and any conflict copies. Run sync manually
on one machine at a time; its local lock does not coordinate other hosts.

Create a Bitwarden **Login** item named exactly `private-sync (rclone)`.
Generate two independent 64-character random alphanumeric strings. Store the
encryption password in Username and the salt in Password. Retain both for
recovery: changing either requires re-encrypting existing data. The command
unlocks Bitwarden afresh, fetches these values, passes obscured credentials
to rclone through its child environment, then locks the vault. It does not
persist them in rclone.conf. The existing `gdrive` OAuth enrollment is required.

On the first machine, review `~/.ssh/config` for personal-only content, then:

```sh
private-sync ssh --prepare
private-sync ssh --resync local
private-sync ssh --dry-run
private-sync ssh
```

Preparation preserves the original as `~/.ssh/config.before-private-sync`,
copies it to `config.shared`, and installs this entry point:

```sshconfig
Include config.local
Host *
    Include config.shared
```

`config.local` stays local. The `Host *` resets the scope left by an included
local file. Existing additional Include files are not synchronized; review
their portability separately. No private keys or known_hosts are synchronized.

On another personal machine with an existing config, prepare it first and
review any machine-specific entries into `config.local`, then run
`private-sync ssh --resync vault`. This explicitly prefers the encrypted copy
where both sides have the same file. If there is no existing config, run:

```sh
private-sync ssh --resync vault
private-sync ssh --prepare
```

Preparation creates the entry point above with mode `0600`, preserves the
downloaded shared config and any `config.local`, and sets the SSH directory
mode to `0700`. Repeating preparation leaves this setup unchanged.

Ordinary runs copy local edits into `~/.local/share/private-sync/ssh/`, sync,
then atomically install a nonempty, conflict-free result with mode `0600`.
Failures, remote deletion, conflicts, or concurrent local edits preserve the
active config. State is in `~/.local/state/private-sync/`.

On conflict, reconcile `config.shared.conflict*` in the staging directory and
the active `~/.ssh/config.shared`. Save copies outside staging, put the reviewed
result in the active file, remove the resolved staging conflict files, then
run ordinary sync to propagate the result and conflict-file deletions.
If bisync requires recovery, review both sides and explicitly choose
`--resync local` or `--resync vault`. Never choose a winner automatically.
An initial dry run can fail if the remote directory does not yet exist;
`--resync local` creates it after confirmation. Dry runs leave live SSH files
unchanged but can create local staging/state and access the vault and Drive.
