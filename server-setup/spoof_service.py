"""Location toggle service.

Runs on the always-on server. Holds (or drops) a simulated-location session on
the phone over the network, and exposes it as four URLs:

    /on  /off  /toggle  /status      (all need ?key=<token>)

Settings live in config.json next to this file.
"""
import http.server
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse

BASE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(BASE, "config.json"), encoding="utf-8") as fh:
    CFG = json.load(fh)

PHONE = CFG["phone_ip"]
LAT = str(CFG["lat"])
LON = str(CFG["lon"])
TOKEN = CFG["token"]
PORT = int(CFG.get("port", 8765))
LABEL = CFG.get("label", "spoofed location")

# The pairing record lives in this user's home folder, whoever the service runs as.
ENV = dict(os.environ, USERPROFILE=CFG["home"])
PMD = [sys.executable, "-m", "pymobiledevice3"]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OUT_LOG = os.path.join(BASE, "child.out.log")
ERR_LOG = os.path.join(BASE, "child.err.log")


def log(message):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
    with open(os.path.join(BASE, "service.log"), "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def run_tool(args, timeout):
    """Run one pymobiledevice3 command to completion; return (ok, last line of output)."""
    try:
        done = subprocess.run(
            PMD + args, env=ENV, capture_output=True, text=True, timeout=timeout,
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
        )
        lines = (done.stderr or done.stdout or "").strip().splitlines()
        errors = [ln.split("ERROR", 1)[-1].strip() for ln in lines if "ERROR" in ln]
        return done.returncode == 0, (errors[-1] if errors else (lines[-1] if lines else ""))
    except subprocess.TimeoutExpired:
        return False, "timed out"


class Spoofer:
    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.want_on = False
        self.pending_clear = False
        self.last_error = ""

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def _kill(self):
        if self.running():
            self.proc.kill()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        self.proc = None

    def _start_once(self):
        """Start the session; True once the tool reports it is holding the location."""
        self._kill()
        out = open(OUT_LOG, "wb")
        err = open(ERR_LOG, "wb")
        self.proc = subprocess.Popen(
            PMD + ["developer", "dvt", "simulate-location", "set",
                   "--remotepairing-host", PHONE, LAT, LON],
            stdin=subprocess.PIPE, stdout=out, stderr=err, env=ENV, creationflags=NO_WINDOW,
        )
        deadline = time.time() + 40
        while time.time() < deadline:
            if self.proc.poll() is not None:
                break
            try:
                with open(OUT_LOG, "rb") as fh:
                    if b"ENTER" in fh.read():
                        return True
            except OSError:
                pass
            time.sleep(0.5)
        try:
            with open(ERR_LOG, "r", encoding="utf-8", errors="replace") as fh:
                lines = [ln.strip() for ln in fh if "ERROR" in ln]
            self.last_error = lines[-1].split("ERROR", 1)[-1].strip() if lines else "no answer from the phone"
        except OSError:
            self.last_error = "no answer from the phone"
        self._kill()
        return False

    def _start(self):
        if self._start_once():
            return True
        # After a phone restart the developer image has to be mounted again.
        log(f"start failed ({self.last_error}); trying to mount the developer image")
        mounted, detail = run_tool(["mounter", "auto-mount", "--remotepairing-host", PHONE], 300)
        log(f"mount: ok={mounted} {detail}")
        return self._start_once()

    def on(self):
        with self.lock:
            self.want_on = True
            self.pending_clear = False
            if self.running():
                return True
            ok = self._start()
            if not ok:
                self.want_on = False
            log(f"on -> {'ok' if ok else 'FAILED: ' + self.last_error}")
            return ok

    def off(self):
        with self.lock:
            self.want_on = False
            self._kill()
            ok, detail = run_tool(
                ["developer", "dvt", "simulate-location", "clear", "--remotepairing-host", PHONE], 60)
            # If the phone cannot be reached now, the watcher clears it as soon as it can.
            self.pending_clear = not ok
            if not ok:
                self.last_error = detail or "could not reach the phone to clear"
            log(f"off -> clear ok={ok} {detail if not ok else ''}")
            return ok

    def watch(self):
        """Bring the session back if it drops while it is meant to be on."""
        while True:
            time.sleep(15)
            if self.want_on and not self.running():
                with self.lock:
                    if self.want_on and not self.running():
                        ok = self._start_once()
                        log(f"session dropped; restart -> {'ok' if ok else 'failed: ' + self.last_error}")
            elif self.pending_clear and not self.want_on:
                with self.lock:
                    if self.pending_clear and not self.want_on:
                        ok, _ = run_tool(
                            ["developer", "dvt", "simulate-location", "clear",
                             "--remotepairing-host", PHONE], 60)
                        if ok:
                            self.pending_clear = False
                            log("pending clear -> done")


SPOOFER = Spoofer()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, text):
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        key = urllib.parse.parse_qs(url.query).get("key", [""])[0]
        if key != TOKEN:
            self.reply(403, "Forbidden")
            return
        action = url.path.strip("/")
        if action == "toggle":
            action = "off" if SPOOFER.want_on else "on"
        if action == "on":
            if SPOOFER.on():
                self.reply(200, f"ON: {LABEL}")
            else:
                self.reply(200, "NOT ON: the phone did not accept the connection. "
                                "It must be on Wi-Fi, unlocked, with Tailscale connected.")
        elif action == "off":
            if SPOOFER.off():
                self.reply(200, "OFF: real location")
            else:
                # Ending the session is enough to restore the real location (tested on mobile data).
                self.reply(200, "OFF: real location (session ended)")
        elif action == "status":
            if SPOOFER.running():
                self.reply(200, f"ON: {LABEL}")
            elif SPOOFER.want_on:
                self.reply(200, "ON requested, but the session is down; retrying")
            elif SPOOFER.pending_clear:
                self.reply(200, "OFF: waiting for the phone to be on Wi-Fi to confirm the clear")
            else:
                self.reply(200, "OFF: real location")
        else:
            self.reply(404, "Not found")


def main():
    log(f"service starting on port {PORT}")
    threading.Thread(target=SPOOFER.watch, daemon=True).start()
    server = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
