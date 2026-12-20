"""Access control for a shared dashboard: internal network only, and a password.

`vmanager.py web --share` (or the `dashboard` rule's `share: true`) serves the
dashboard on the machine's network address instead of localhost. Then:

- only clients whose address is in `allowed_networks` get an answer (by default
  the private ranges a lab network and its VPN use); everyone else gets 403;
- every page, the project site included, needs a sign-in with the dashboard
  password; a session cookie (HttpOnly, SameSite=Strict) lasts `session_hours`;
- after `max_failed_logins` wrong passwords from one address, that address is
  locked out for `lockout_minutes`.

The password is stored only as a salted PBKDF2 hash in ~/.vai_web_password
(mode 600): one password per user, for all projects. Set it with
`vmanager.py web-password`.
"""

import getpass
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import threading
import time

PASSWORD_FILE = os.path.join(os.path.expanduser("~"), ".vai_web_password")
ITERATIONS = 200000
PRIVATE_NETWORKS = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                    "::1/128", "fc00::/7"]
COOKIE = "vai_session"


def is_loopback(host):
    if host in ("localhost", ""):
        return host == "localhost"
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Password
# ---------------------------------------------------------------------------
def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS).hex()


def has_password(path=PASSWORD_FILE):
    try:
        with open(path) as f:
            return bool(json.load(f).get("hash"))
    except (OSError, ValueError):
        return False


def set_password(password, path=PASSWORD_FILE):
    salt = secrets.token_bytes(16)
    data = {"salt": salt.hex(), "hash": _hash(password, salt), "iterations": ITERATIONS,
            "set": time.strftime("%Y-%m-%d %H:%M")}
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def check_password(password, path=PASSWORD_FILE):
    try:
        with open(path) as f:
            data = json.load(f)
        salt = bytes.fromhex(data["salt"])
        n = int(data.get("iterations", ITERATIONS))
        got = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, n).hex()
        return hmac.compare_digest(got, data["hash"])
    except (OSError, ValueError, KeyError):
        return False


def ask_password(path=PASSWORD_FILE):
    """Interactive: set the dashboard password. Returns True when set."""
    for _ in range(3):
        pw = getpass.getpass("dashboard password (8+ characters): ")
        if len(pw) < 8:
            print("  too short")
            continue
        if getpass.getpass("again: ") != pw:
            print("  they differ")
            continue
        set_password(pw, path)
        print(f"password set ({path}, only a hash is stored)")
        return True
    return False


# ---------------------------------------------------------------------------
# Who may connect, and sessions
# ---------------------------------------------------------------------------
class Gate:
    def __init__(self, cfg, path=PASSWORD_FILE):
        self.path = path
        nets = cfg.get("allowed_networks") or PRIVATE_NETWORKS
        self.networks = [ipaddress.ip_network(n, strict=False) for n in nets]
        self.session_s = float(cfg.get("session_hours", 12)) * 3600
        self.max_failed = int(cfg.get("max_failed_logins", 5))
        self.lockout_s = float(cfg.get("lockout_minutes", 10)) * 60
        self.secure_cookie = bool(cfg.get("tls_cert"))
        self.sessions = {}
        self.failed = {}
        self.lock = threading.Lock()

    def network_ok(self, addr):
        try:
            ip = ipaddress.ip_address(addr.split("%")[0])
        except ValueError:
            return False
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        return any(ip.version == n.version and ip in n for n in self.networks)

    def session_ok(self, cookie_header):
        token = _cookie(cookie_header, COOKIE)
        if not token:
            return False
        with self.lock:
            exp = self.sessions.get(token)
            if exp and exp > time.time():
                return True
            self.sessions.pop(token, None)
        return False

    def locked(self, addr):
        with self.lock:
            n, until = self.failed.get(addr, (0, 0))
            return n >= self.max_failed and until > time.time()

    def login(self, addr, password):
        """A new session token, or None (wrong password or locked out)."""
        if self.locked(addr):
            return None
        if check_password(password, self.path):
            token = secrets.token_urlsafe(32)
            with self.lock:
                self.failed.pop(addr, None)
                now = time.time()
                self.sessions = {t: e for t, e in self.sessions.items() if e > now}
                self.sessions[token] = now + self.session_s
            return token
        time.sleep(1)
        with self.lock:
            n, _ = self.failed.get(addr, (0, 0))
            if n >= self.max_failed:
                n = 0
            self.failed[addr] = (n + 1, time.time() + self.lockout_s)
        return None

    def logout(self, cookie_header):
        token = _cookie(cookie_header, COOKIE)
        with self.lock:
            self.sessions.pop(token, None)

    def cookie(self, token):
        attrs = f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={int(self.session_s)}"
        return attrs + ("; Secure" if self.secure_cookie else "")


def _cookie(header, name):
    for part in (header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v
    return ""


def safe_next(value):
    """Only a path on this server (no //host, no scheme)."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    return value


# ---------------------------------------------------------------------------
# The link to print
# ---------------------------------------------------------------------------
def local_addresses():
    """This machine's name and its non-loopback addresses (best effort, no traffic sent)."""
    names, addrs = [], []
    fqdn = socket.getfqdn()
    if fqdn and fqdn != "localhost":
        names.append(fqdn)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            a = info[4][0]
            if not a.startswith("127.") and a not in addrs:
                addrs.append(a)
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # UDP connect sends nothing; it picks the route's address
        a = s.getsockname()[0]
        s.close()
        if not a.startswith("127.") and a not in addrs:
            addrs.append(a)
    except OSError:
        pass
    return names, addrs
