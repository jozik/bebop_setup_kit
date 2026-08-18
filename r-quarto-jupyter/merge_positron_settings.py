"""
Merge the keys Positron needs into its remote Machine settings.json
(~/.positron-server/data/Machine/settings.json).

Companion to the kit's merge_vscode_settings.py, which configures the vscode-R
extension via r.rterm.linux / r.rpath.linux pointing at the ~/.local/bin/R shim.
Positron ignores those keys entirely and runs its own R discovery, which rejects
that shim: on Linux it only accepts a binary whose file contains both the literal
comment "Shell wrapper for R executable" and an R_HOME_DIR assignment, the shape
of a genuine R front-end script. The two-line exec shim has neither, so Positron
logs "Binary is not a shell script wrapping the executable" followed by
"All discovered R installations are unusable by Positron".

Pointing positron.r.customBinaries at the real conda front-end fixes it. That
file does contain both markers, and reports R_HOME_DIR as <home>/miniforge3/lib/R.

Same behaviour as merge_vscode_settings.py:
- Creates the file with `{}` if it doesn't exist.
- Backs up the existing file to `<path>.bak.<unix-ts>` before writing.
- Preserves any keys we don't manage. Warns (but still overwrites) if one of our
  managed keys is already set to a different value.
- Idempotent: re-running is a no-op (no backup is written) when all keys already
  have the desired values.

Run this on the remote host, not the laptop.

Usage: merge_positron_settings.py [path-to-R-front-end]

setup_bebop_env.sh passes "$MINIFORGE/bin/R" so the two stay in step if the
install prefix ever changes. The default matches the layout that script creates.
"""

import json
import shutil
import sys
import time
from pathlib import Path

SETTINGS_PATH = Path.home() / ".positron-server" / "data" / "Machine" / "settings.json"

R_BINARY = str(Path.home() / "miniforge3" / "bin" / "R")
if len(sys.argv) > 1:
    R_BINARY = str(Path(sys.argv[1]).expanduser())

# The shim to keep out of discovery, so it stops logging as an "Invalid
# installation". It stays on disk for the vscode-R extension, which needs it.
#
# Both the nominal and the symlink-resolved path are listed. Positron resolves
# candidates before comparing them against this list, and on LCRC $HOME is
# /home/<user> symlinked to /gpfs/fs1/home/<user>, so a nominal-only entry never
# matches. customBinaries does not need this treatment: Positron resolves those
# itself. dict.fromkeys dedupes while preserving order for hosts where the two
# paths are identical.
_SHIM = Path.home() / ".local" / "bin" / "R"
_EXCLUDE = list(dict.fromkeys([str(_SHIM), str(_SHIM.resolve())]))

DESIRED = {
    # Absolute path to the real R front-end. Positron does not expand "~".
    "positron.r.customBinaries": [R_BINARY],
    "positron.r.interpreters.exclude": _EXCLUDE,
}


def main() -> int:
    if not Path(R_BINARY).exists():
        print(f"[error] no R front-end at {R_BINARY}", file=sys.stderr)
        print("        Adjust R_BINARY, or install R into miniforge3 first.", file=sys.stderr)
        return 1

    marker_ok = False
    home_ok = False
    with open(R_BINARY, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "Shell wrapper for R executable" in line:
                marker_ok = True
            if "R_HOME_DIR" in line:
                home_ok = True
    if not (marker_ok and home_ok):
        print(f"[error] {R_BINARY} does not look like an R front-end script.", file=sys.stderr)
        print(f"        Shell wrapper marker: {marker_ok}, R_HOME_DIR: {home_ok}", file=sys.stderr)
        print("        Positron would reject it too. Not writing settings.", file=sys.stderr)
        return 1
    print(f"[check]  {R_BINARY} has both discovery markers")

    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)

    if SETTINGS_PATH.exists():
        with SETTINGS_PATH.open() as f:
            text = f.read()
        try:
            existing = json.loads(text) if text.strip() else {}
        except json.JSONDecodeError as exc:
            print(f"[error] {SETTINGS_PATH} is not valid JSON: {exc}", file=sys.stderr)
            print("        Refusing to overwrite. Please fix the file by hand.", file=sys.stderr)
            return 1
        if not isinstance(existing, dict):
            print(f"[error] {SETTINGS_PATH} top level is not a JSON object", file=sys.stderr)
            return 1
    else:
        existing = {}

    changes = []
    conflicts = []
    for key, want in DESIRED.items():
        if key not in existing:
            changes.append((key, None, want))
        elif existing[key] != want:
            conflicts.append((key, existing[key], want))
            changes.append((key, existing[key], want))

    if not changes:
        print(f"[skip]   {SETTINGS_PATH} already has all required keys")
        return 0

    if SETTINGS_PATH.exists():
        backup = SETTINGS_PATH.with_suffix(SETTINGS_PATH.suffix + f".bak.{int(time.time())}")
        shutil.copy2(SETTINGS_PATH, backup)
        print(f"[backup] {backup}")

    for key, old, new in changes:
        if old is None:
            print(f"[add]    {key} = {json.dumps(new)}")
        else:
            print(f"[update] {key}: {json.dumps(old)} -> {json.dumps(new)}")

    merged = dict(existing)
    merged.update(DESIRED)

    with SETTINGS_PATH.open("w") as f:
        json.dump(merged, f, indent=2, sort_keys=True)
        f.write("\n")
    print(f"[wrote]  {SETTINGS_PATH}")

    if conflicts:
        print("", file=sys.stderr)
        print("[warn] The following keys had different prior values and were overwritten:", file=sys.stderr)
        for key, old, new in conflicts:
            print(f"  {key}: was {json.dumps(old)}, now {json.dumps(new)}", file=sys.stderr)
        print("  The previous file is preserved in the .bak above.", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
