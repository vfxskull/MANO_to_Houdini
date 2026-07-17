"""
install_houdini_package.py -- make Houdini load the HDA automatically, every launch.

Writes a small package .json into Houdini's user prefs telling it to scan this repo's
houdini/ folder for assets. That is the same mechanism SideFX Labs uses.

Why a package and not "just copy the .hda into otls/": the asset finds the pipeline
scripts by looking next to itself (see ONCREATED_CODE in houdini/build_mano_to_houdini_hda.py).
Copying it away from the repo breaks that and you have to fill in the Setup tab by hand.
A package leaves the .hda where it is and points Houdini at it instead.

Usage:
    python install_houdini_package.py            # write into every Houdini pref dir found
    python install_houdini_package.py --dry-run  # show what it would write, change nothing
    python install_houdini_package.py --uninstall

Run with any Python. Houdini does NOT need to be running, but restart it afterwards.
"""
import argparse
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))    # src/
ROOT = os.path.dirname(HERE)                          # repo root -- houdini/ lives here
PACKAGE_NAME = "mano_to_houdini.json"
# The asset is built against 21.0; older majors don't have the KineFX API it needs.
MIN_VERSION = (21, 0)


def find_pref_dirs():
    """Houdini's per-user prefs: $HOME/houdiniX.Y on Windows, ~/Documents/houdiniX.Y on some
    setups, ~/Library/Preferences/houdini/X.Y on macOS. Return every one we recognise."""
    home = os.path.expanduser("~")
    roots = [home, os.path.join(home, "Documents"),
             os.path.join(home, "Library", "Preferences", "houdini")]
    found = []
    for root in roots:
        for path in glob.glob(os.path.join(root, "houdini[0-9]*.[0-9]*")):
            if not os.path.isdir(path):
                continue
            m = re.search(r"houdini(\d+)\.(\d+)$", path.replace("\\", "/"))
            if m and (int(m.group(1)), int(m.group(2))) >= MIN_VERSION:
                found.append(path)
    return sorted(set(found))


def package_body():
    app = ROOT.replace("\\", "/")
    return {
        "enable": True,
        # MANO_TO_HOUDINI is also handy to type into file dialogs inside Houdini.
        "env": [
            {"MANO_TO_HOUDINI": app},
            # "&" MUST stay: it means "and Houdini's default scan paths". Without it this
            # replaces them and other assets (SideFX Labs, studio otls) silently vanish.
            {"HOUDINI_OTLSCAN_PATH": {
                "value": ["$MANO_TO_HOUDINI/houdini", "&"],
                "method": "append",
            }},
        ],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="print, don't write")
    ap.add_argument("--uninstall", action="store_true", help="remove the package file")
    args = ap.parse_args()

    hda = os.path.join(ROOT, "houdini", "mano_to_houdini.hda")
    if not args.uninstall and not os.path.isfile(hda):
        sys.exit("ERROR: no houdini/mano_to_houdini.hda found next to this repo's src/ folder.\n"
                 "       Run this from inside the repo.")

    prefs = find_pref_dirs()
    if not prefs:
        # First-ever launch hasn't happened, so the dir doesn't exist. Making it is safe:
        # Houdini picks up packages/ on startup whether or not it created the folder.
        default = os.path.join(os.path.expanduser("~"), "houdini21.0")
        print("No Houdini prefs folder found (has Houdini ever been launched?).")
        print("Using the default location: %s" % default)
        prefs = [default]

    body = package_body()
    for pref in prefs:
        target = os.path.join(pref, "packages", PACKAGE_NAME)

        if args.uninstall:
            if os.path.isfile(target):
                if args.dry_run:
                    print("[dry-run] would remove %s" % target)
                else:
                    os.remove(target)
                    print("removed %s" % target)
            else:
                print("not installed: %s" % target)
            continue

        if args.dry_run:
            print("[dry-run] would write %s:\n%s" % (target, json.dumps(body, indent=4)))
            continue

        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            json.dump(body, f, indent=4)
        print("wrote %s" % target)

    if not args.dry_run and not args.uninstall:
        print("\nRestart Houdini, then in a /obj geo node: Tab -> MANO to Houdini 1.00")
        print("To undo: python install_houdini_package.py --uninstall")


if __name__ == "__main__":
    main()
