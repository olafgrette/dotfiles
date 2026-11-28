"""Enroll writable XDG Git configs in one HOME-wide personal identity."""

import codecs
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
ACTIVATION = ".local/state/dotfiles/git-personal.inc"
REFERENCE = b"~/" + ACTIVATION.encode()
PREFIX = b"[include]\n\tpath = " + REFERENCE + b" # dotfiles personal-hosts\n"
BLOCK = re.compile(rb'(?m)^[ \t]*\[include\][ \t]*\r?\n[ \t]*path[ \t]*=[ \t]*"?'
                   + re.escape(REFERENCE) + rb'"?[ \t]+# dotfiles personal-hosts[ \t]*\r?(?:\n|\Z)')
STAMP = b"# Managed by dotfiles install.sh: "


@contextmanager
def locked(path):
    lock = path.with_name(path.name + ".lock")
    try:
        lock.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        sys.exit(f"Cannot manage Git defaults: lock already exists: {lock}")
    try:
        yield
    finally:
        lock.unlink()


def replace(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        try:
            output.write(data)
            output.flush()
            if path.exists():
                os.fchmod(output.fileno(), stat.S_IMODE(path.stat().st_mode))
            os.replace(output.name, path)
        finally:
            Path(output.name).unlink(missing_ok=True)


def activation_bytes(configs, snippet):
    # Keep the enrolled destinations with the switch. The checksum detects user
    # edits before we replace or remove the file, including after a checkout move.
    body = b"# " + json.dumps(configs, sort_keys=True).encode() + b"\n" + snippet
    return STAMP + hashlib.sha256(body).hexdigest().encode() + b"\n" + body


def registered(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        sys.exit(f"Conflicting Git activation path: {path}")
    if not path.exists():
        return {}, b""
    data = path.read_bytes()
    header, _, body = data.partition(b"\n")
    if header != STAMP + hashlib.sha256(body).hexdigest().encode():
        sys.exit(f"Conflicting or edited Git activation file: {path}")
    return json.loads(body.split(b"\n", 1)[0][2:]), data


def configured(data, personal):
    bom = codecs.BOM_UTF8 if data.startswith(codecs.BOM_UTF8) else b""
    data = data[len(bom):]

    def remove(match):
        # A global write can add another include.path under our section. Keep
        # its section header if the next setting still needs one.
        next_entry = re.search(rb"(?m)^[ \t]*([^ \t\r\n#;])", data[match.end():])
        return b"[include]\n" if next_entry and next_entry[1] != b"[" else b""

    clean = BLOCK.sub(remove, data)
    return bom + (PREFIX if personal else b"") + clean


def install(personal):
    switch = Path.home() / ACTIVATION
    if not personal and not os.path.lexists(switch):
        return
    if switch.resolve().is_relative_to(ROOT):
        sys.exit("Cannot manage Git defaults: activation points into the dotfiles checkout")
    switch.parent.mkdir(parents=True, exist_ok=True)
    with locked(switch):
        configs, previous = registered(switch)
        if personal:
            xdg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
            config = (xdg / "git/config").resolve()
            if config.is_relative_to(ROOT):
                sys.exit("Cannot manage Git defaults: writable global config points into the dotfiles checkout")
            if config == switch.resolve():
                sys.exit("Cannot manage Git defaults: writable global config points to the activation file")
            if config.exists() and not config.is_file():
                sys.exit(f"Cannot manage Git defaults: {config} is not a regular file")
            config.parent.mkdir(parents=True, exist_ok=True)
            with locked(config):
                exists = config.exists()
                old = config.read_bytes() if exists else b""
                # If the user replaced a generated file, enroll the new file
                # as pre-existing. Its empty contents must also survive withdrawal.
                if not BLOCK.search(old.removeprefix(codecs.BOM_UTF8)):
                    configs[str(config)] = not exists
                else:
                    configs.setdefault(str(config), False)
                active = activation_bytes(configs, (ROOT / ".config/git/personal.inc").read_bytes())
                if active != previous:
                    replace(switch, active)
                new = configured(old, True)
                if new != old:
                    replace(config, new)
            return

        # Disable every enrolled include before cleanup. Retain the receipt on
        # a busy or unreadable config so a later install can finish withdrawal.
        inactive = activation_bytes(configs, b"")
        if inactive != previous:
            replace(switch, inactive)
        for name, created in configs.items():
            config = Path(name)
            if config.resolve() != config or not config.is_file():
                continue
            with locked(config):
                old = config.read_bytes()
                new = configured(old, False)
                if old != new:
                    if created and not new:
                        config.unlink()
                    else:
                        replace(config, new)
        switch.unlink()


if __name__ == "__main__":
    if sys.argv[1:] not in (["personal"], ["work"]):
        sys.exit("usage: install.py personal|work")
    try:
        install(sys.argv[1] == "personal")
    except OSError as error:
        sys.exit(f"Cannot manage Git defaults: {error}")
