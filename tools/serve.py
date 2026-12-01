"""Serve the overlay over HTTP for OBS Browser Source testing.

Preferred over file:// because it rules out local-file quirks entirely, and it
sends no-store headers so OBS never serves you a stale overlay.css or main.js.

Usage: python tools/serve.py [port]      (default 8770)
"""

import functools
import http.server
import os
import socket
import socketserver
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8770

OVERLAY_PATH = "/app/overlay.html"


class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        super().end_headers()

    def log_message(self, fmt, *args):
        # Keep the console readable; the overlay polls nothing, so this is quiet.
        sys.stderr.write("  %s\n" % (fmt % args))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    handler = functools.partial(Handler, directory=ROOT)

    try:
        httpd = Server(("127.0.0.1", PORT), handler)
    except OSError as exc:
        sys.exit(f"Could not bind 127.0.0.1:{PORT} - {exc}\n"
                 f"Something else is using that port. Try: python tools/serve.py 8771")

    base = f"http://127.0.0.1:{PORT}"

    print(f"Serving {ROOT}")
    print(f"  bound to {base} (this machine only)\n")
    print("Paste this into an OBS Browser Source (1920x1080):\n")
    print(f"  {base}{OVERLAY_PATH}?source=ddragon\n")
    print("Other useful URLs:")
    print(f"  {base}/app/index.html?debug=1              dev harness, artwork + debug")
    print(f"  {base}{OVERLAY_PATH}?debug=1              hit areas and halos on")
    print(f"  {base}{OVERLAY_PATH}?source=stub          offline, no network")
    print(f"  {base}{OVERLAY_PATH}?champs=Ahri,Jax,Thresh,LeeSin,Zoe,"
          f"Garen,Orianna,Kaisa,Pantheon,Malzahar")
    print("\nCtrl+C to stop.")

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
