#!/usr/bin/env python3
"""
Generates cleartext_confession.pcap for ADWA CTF 'Gud Fela' (beginner network).
AUTHOR EYES ONLY: this script contains the full solution.

Story: a legit staff member uses the FTP server, then an outsider brute-forces
the 'ftpadmin' account, logs in, browses, steals client_list.txt (flag inside)
and uploads a defacement note.
"""
import calendar, json, os, random
from scapy.all import Ether, IP, TCP, UDP, DNS, DNSQR, DNSRR, Raw, wrpcap

FLAG = (os.environ.get("FLAG") or os.environ.get("ADWA_FLAG")
        or os.environ.get("CHALLENGE_FLAG"))
if not FLAG:
    raise RuntimeError("FLAG, ADWA_FLAG, or CHALLENGE_FLAG is required")

OUTPUT_PATH = os.environ.get("OUTPUT_PATH")
if not OUTPUT_PATH:
    filename = os.environ.get("OUTPUT_FILENAME")
    if not filename:
        filenames = os.environ.get("OUTPUT_FILENAMES")
        if filenames:
            try:
                parsed = json.loads(filenames)
            except json.JSONDecodeError:
                parsed = filenames.split(",")
            if isinstance(parsed, list):
                if len(parsed) != 1:
                    raise RuntimeError("OUTPUT_FILENAMES must contain exactly one filename")
                filename = parsed[0]
            else:
                filename = parsed
    filename = filename or "cleartext_confession.pcap"
    OUTPUT_PATH = os.path.join("/output", filename)
os.makedirs(os.path.dirname(OUTPUT_PATH) or ".", exist_ok=True)

random.seed(20261205)
ATT, FTP, STAFF, DNSS = "198.51.100.23", "10.10.8.21", "10.10.5.23", "10.10.5.1"
FMAC, GMAC = "02:42:0a:0a:08:15", "02:42:0a:0a:08:01"

pkts, t = [], float(calendar.timegm((2026, 12, 5, 21, 40, 12)))


def add(p, gap=(0.01, 0.4)):
    global t
    t += random.uniform(*gap)
    p.time = t
    pkts.append(p)


def pkt(src, dst, l4):
    ms = FMAC if src == FTP else GMAC
    md = FMAC if dst == FTP else GMAC
    return Ether(src=ms, dst=md) / IP(src=src, dst=dst) / l4


class Tcp:
    """a = initiator (client), b = responder. fwd=True means a -> b."""
    def __init__(self, a, b, dport):
        self.a, self.b, self.dport = a, b, dport
        self.sport = random.randint(40000, 60000)
        self.cs, self.ss = random.randint(1, 2**31), random.randint(1, 2**31)
        self._s(True, "S", b"", ack0=True); self.cs += 1
        self._s(False, "SA", b""); self.ss += 1
        self._s(True, "A", b"")

    def _s(self, fwd, flags, data=b"", gap=(0.001, 0.03), ack0=False):
        if fwd:
            p = pkt(self.a, self.b, TCP(sport=self.sport, dport=self.dport, flags=flags,
                                        seq=self.cs, ack=0 if ack0 else self.ss))
        else:
            p = pkt(self.b, self.a, TCP(sport=self.dport, dport=self.sport, flags=flags,
                                        seq=self.ss, ack=self.cs))
        add(p / Raw(data) if data else p, gap)

    def send(self, fwd, data, gap=(0.001, 0.05)):
        if isinstance(data, str):
            data = data.encode()
        for i in range(0, len(data), 1380):
            chunk = data[i:i + 1380]
            self._s(fwd, "PA", chunk, gap if i == 0 else (0.0005, 0.003))
            if fwd: self.cs += len(chunk)
            else: self.ss += len(chunk)
            self._s(not fwd, "A", b"", (0.0005, 0.01))

    def close(self, first_fwd=True):
        a, b = first_fwd, not first_fwd
        self._s(a, "FA")
        if a: self.cs += 1
        else: self.ss += 1
        self._s(b, "FA")
        if b: self.cs += 1
        else: self.ss += 1
        self._s(a, "A")


def dns_query(name, ans="93.184.216.34"):
    sp, xid = random.randint(40000, 60000), random.randint(0, 65535)
    add(pkt(STAFF, DNSS, UDP(sport=sp, dport=53) / DNS(id=xid, rd=1, qd=DNSQR(qname=name))))
    add(pkt(DNSS, STAFF, UDP(sport=53, dport=sp) / DNS(
        id=xid, qr=1, rd=1, ra=1, qd=DNSQR(qname=name),
        an=DNSRR(rrname=name, type="A", rdata=ans, ttl=60))))


# ------------------------------------------------------------ FTP helpers
pasv_port = [50000]


class Ftp:
    def __init__(self, client):
        self.client = client
        self.c = Tcp(client, FTP, 21)
        self.c.send(False, "220 (vsFTPd 3.0.5)\r\n", (0.005, 0.05))

    def cmd(self, line, reply, think=(1.0, 5.0)):
        self.c.send(True, line + "\r\n", think)
        self.c.send(False, reply + "\r\n", (0.001, 0.03))

    def login(self, user, pw, ok, think=(1.0, 5.0)):
        self.cmd("USER " + user, "331 Please specify the password.", think)
        self.cmd("PASS " + pw, "230 Login successful." if ok else "530 Login incorrect.", think)

    def _pasv(self, think):
        port = pasv_port[0]; pasv_port[0] += 1
        self.cmd("PASV", f"227 Entering Passive Mode (10,10,8,21,{port // 256},{port % 256}).", think)
        return Tcp(self.client, FTP, port)

    def download(self, cmdline, banner, payload, think=(1.0, 5.0)):
        d = self._pasv(think)
        self.cmd(cmdline, banner, (0.2, 1.0))
        d.send(False, payload, (0.005, 0.05))
        d.close(first_fwd=False)
        self.c.send(False, "226 " + ("Directory send OK." if cmdline.startswith("LIST")
                                     else "Transfer complete.") + "\r\n", (0.001, 0.03))

    def upload(self, name, payload, think=(1.0, 5.0)):
        d = self._pasv(think)
        self.cmd("STOR " + name, "150 Ok to send data.", (0.2, 1.0))
        d.send(True, payload, (0.005, 0.05))
        d.close(first_fwd=True)
        self.c.send(False, "226 Transfer complete.\r\n", (0.001, 0.03))

    def quit(self):
        self.cmd("QUIT", "221 Goodbye.", (1.0, 4.0))
        self.c.close(first_fwd=False)


# ------------------------------------------------------------ file contents
CLIENT_LIST = (
    "MATA HOLDINGS - CLIENT LIST (CONFIDENTIAL)\r\n"
    "==========================================\r\n"
    "1. Selam Logistics    acct 00417   tier A\r\n"
    "2. Abay Trading       acct 00532   tier B\r\n"
    "3. Tana Imports       acct 00689   tier A\r\n"
    "4. Walia Consulting   acct 00701   tier C\r\n"
    "\r\n"
    f"internal audit token: {FLAG}\r\n")
NOTE = ("YOUR FTP SERVER WAS BREACHED.\r\n"
        "Reason 1: a weak password.\r\n"
        "Reason 2: FTP sends everything in cleartext.\r\n"
        "Fix both. - an uninvited friend\r\n")
ROOT_LIST = (
    "drwxr-xr-x    2 1001     1001         4096 Nov 29 09:14 backups\r\n"
    "drwxr-xr-x    2 1001     1001         4096 Nov 30 16:02 public\r\n"
    "-rw-r--r--    1 1001     1001          118 Dec 01 11:20 welcome.txt\r\n")
BACKUPS_LIST = (
    "-rw-r--r--    1 1001     1001         2210 Nov 28 17:45 payroll_2025.csv.bak\r\n"
    f"-rw-r--r--    1 1001     1001 {len(CLIENT_LIST):>12} Dec 01 08:30 client_list.txt\r\n"
    "-rw-r--r--    1 1001     1001         1544 Nov 20 10:10 old_logo.png.bak\r\n")

# ------------------------------------------------------------ 1. normal staff use
dns_query("files.matahold.internal", FTP)
s = Ftp(STAFF)
s.login("hanna", "Tana#Lake41", True)
s.cmd("PWD", '257 "/home/hanna" is the current directory')
s.download("LIST", "150 Here comes the directory listing.",
           "-rw-r--r--    1 1002     1002          902 Dec 02 14:11 timesheet.xlsx\r\n")
s.quit()
dns_query("slack.com")
dns_query("github.com")
t += 4 * 3600 + 1200   # hours later, late at night

# ------------------------------------------------------------ 2. brute force
attempts = [("admin", "admin"), ("admin", "123456"), ("admin", "password"),
            ("root", "root"), ("root", "toor"), ("ftp", "ftp"),
            ("ftp", "password"), ("test", "test"), ("user", "user"),
            ("backup", "backup"), ("ftpadmin", "ftpadmin"), ("ftpadmin", "Welcome2026")]
fast = (0.002, 0.04)
for grp in (attempts[0:3], attempts[3:6], attempts[6:9]):
    f = Ftp(ATT)
    for u, p in grp:
        f.login(u, p, False, fast)
    f.c.close(first_fwd=False)          # vsftpd drops the connection after 3 failures
    t += random.uniform(0.2, 0.6)

# ------------------------------------------------------------ 3. success + loot
f = Ftp(ATT)
f.login(*attempts[9], False, fast)
f.login(*attempts[10], False, fast)
f.login(*attempts[11], True, fast)
f.cmd("SYST", "215 UNIX Type: L8", (2.0, 5.0))
f.cmd("PWD", '257 "/" is the current directory', (1.5, 4.0))
f.cmd("TYPE I", "200 Switching to Binary mode.", (1.5, 4.0))
f.download("LIST", "150 Here comes the directory listing.", ROOT_LIST, (1.5, 4.0))
f.cmd("CWD backups", "250 Directory successfully changed.", (3.0, 7.0))
f.download("LIST", "150 Here comes the directory listing.", BACKUPS_LIST, (1.5, 4.0))
f.download("RETR client_list.txt",
           f"150 Opening BINARY mode data connection for client_list.txt ({len(CLIENT_LIST)} bytes).",
           CLIENT_LIST, (4.0, 9.0))
f.cmd("CWD /", "250 Directory successfully changed.", (2.0, 5.0))
f.upload("YOUR_FTP_IS_NOT_SECURE.txt", NOTE, (3.0, 8.0))
f.quit()

# ------------------------------------------------------------ 4. tail noise
dns_query("update.microsoft.com")

wrpcap(OUTPUT_PATH, pkts)
print(len(pkts), "packets")
