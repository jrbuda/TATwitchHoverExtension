"""Package the overlay for Twitch CDN upload.

Twitch requires the extension's assets as a .zip with no executables, and the
Extension Manager needs a base URI plus a "Video - Fullscreen View Path".

The dev harness (index.html) and the broadcast artwork (assets/) are excluded:
neither belongs in the shipped extension, and the artwork is not ours to
redistribute through Twitch's CDN.

Twitch serves the uploaded zip from ext-twitch.tv, NOT from our relay, so
app/js/config.js must carry an absolute dataUrl in the zip. The checked-in
config.js keeps dataUrl '' (same origin) because that is what the OBS / bridge
path needs - bridge.py serves the overlay itself. So this script rewrites the
one assignment on its way into the zip and leaves the source file alone.

Usage:
    python tools/build_extension.py
    python tools/build_extension.py --data-url https://overlay.example.com
    TA_DATA_URL=https://overlay.example.com python tools/build_extension.py
"""

import argparse
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "app")
DIST = os.path.join(ROOT, "dist")
OUT = os.path.join(DIST, "the-archives-overlay.zip")

# The relay this deployment actually publishes to. Overridable per build.
DEFAULT_DATA_URL = "https://overlay.budaslounge.com"

# Paths relative to app/ that must not ship.
EXCLUDE_FILES = {"index.html"}
EXCLUDE_DIRS = {"assets"}

CONFIG_REL = "js/config.js"

# Only the real assignment has a trailing comma; the example in the comment
# block above it does not, so anchoring on ^\s*dataUrl: and the comma keeps the
# documentation intact.
CONFIG_DATA_URL_RE = re.compile(r"(?m)^(\s*dataUrl:\s*)'[^']*',")


def config_with_data_url(source: str, data_url: str) -> str:
    """Return config.js source with the real dataUrl assignment rewritten."""
    new, count = CONFIG_DATA_URL_RE.subn(
        lambda m: f"{m.group(1)}'{data_url}',", source, count=1
    )
    if count != 1:
        sys.exit(f"could not find the dataUrl assignment in {CONFIG_REL}")
    return new


# Twitch policy 2.9: the first script of every front-end page.
HELPER = "https://extension-files.twitch.tv/helper/v1/twitch-ext.min.js"
SCRIPT_RE = re.compile(r"<script\b([^>]*)>(.*?)</script>", re.I | re.S)


def check_page(rel: str, html: str) -> None:
    """Stops the build for what a Twitch review rejects outright."""
    scripts = SCRIPT_RE.findall(html)
    if not scripts or f'src="{HELPER}"' not in scripts[0][0]:
        sys.exit(f"{rel}: the Twitch Extension Helper must be the first script")
    if any("src=" not in attributes or body.strip() for attributes, body in scripts):
        sys.exit(f"{rel}: inline scripts are blocked by Twitch's CSP")
    if re.search(r"<iframe\b|\son\w+\s*=", html, re.I):
        sys.exit(f"{rel}: iframes and inline event handlers are not allowed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-url",
        default=os.environ.get("TA_DATA_URL") or DEFAULT_DATA_URL,
        help="absolute relay origin baked into config.js (default: %(default)s)",
    )
    parser.add_argument(
        "--allow-empty-data-url",
        action="store_true",
        help="debug: allow an empty dataUrl (the zip would then poll ext-twitch.tv)",
    )
    args = parser.parse_args()
    data_url = args.data_url.strip().rstrip("/")
    if not data_url and not args.allow_empty_data_url:
        sys.exit("--data-url is empty; the extension zip needs an absolute relay origin")
    if data_url and not data_url.startswith("https://"):
        sys.exit(f"--data-url must be https (Twitch requires it): {data_url}")

    if not os.path.isdir(APP):
        sys.exit(f"no app directory at {APP}")

    config_path = os.path.join(APP, CONFIG_REL)
    with open(config_path, encoding="utf-8") as fh:
        production_config = config_with_data_url(fh.read(), data_url)

    os.makedirs(DIST, exist_ok=True)
    included = []
    skipped = []

    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
        for base, dirs, files in os.walk(APP):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
            for name in sorted(files):
                full = os.path.join(base, name)
                rel = os.path.relpath(full, APP).replace(os.sep, "/")

                if name in EXCLUDE_FILES or rel.startswith("."):
                    skipped.append(rel)
                    continue
                if name.lower().endswith((".psd", ".ai", ".exe", ".dll", ".bat", ".cmd")):
                    skipped.append(rel)
                    continue

                if rel.endswith(".html"):
                    with open(full, encoding="utf-8") as fh:
                        check_page(rel, fh.read())
                if rel == CONFIG_REL:
                    zf.writestr(rel, production_config)
                else:
                    zf.write(full, rel)
                included.append(rel)

    size = os.path.getsize(OUT)
    print(f"wrote {OUT}  ({size:,} bytes, {len(included)} files)")
    print(f"  dataUrl    : {data_url or '(empty)'}")
    for rel in included:
        print(f"  + {rel}")
    if skipped:
        print("excluded:")
        for rel in skipped:
            print(f"  - {rel}")

    print()
    print("Twitch Extension Manager settings:")
    print("  Type of Extension      : Video - Fullscreen")
    print("  View path (viewer)     : overlay.html")
    print("  Video - Fullscreen path: overlay.html")
    print("  Config path            : config.html  (no-op page; the console requires one)")
    print(f"  Testing Base URI       : {data_url or '(host app/ over HTTPS)'}/")
    print("  Request Identity Link  : No  (public champion data needs no viewer identity)")
    print("  Chat Capabilities      : No")


if __name__ == "__main__":
    main()
