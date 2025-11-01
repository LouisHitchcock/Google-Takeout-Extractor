#!/usr/bin/env python3
import os, sys, glob, zipfile, time, json, signal, threading, shutil, collections, itertools
from concurrent.futures import ThreadPoolExecutor, as_completed

# Import configuration
try:
    import config
except ImportError:
    print("ERROR: Missing config.py. Please copy config.example.py to config.py and configure your paths.")
    sys.exit(1)

# ---------- PATHS / SETTINGS ----------
SRC = config.SRC
OUT = config.OUT
PROCESSED = config.PROCESSED
TOOLS_DIR = config.TOOLS_DIR

STATE_PATH   = os.path.join(TOOLS_DIR, "takeout_state.json")
LOCK_PATH    = os.path.join(TOOLS_DIR, "takeout.lock")
PAUSE_PATH   = os.path.join(TOOLS_DIR, "PAUSE")

LOG_PATH     = os.path.join(TOOLS_DIR, "extract.log")
STATUS_TXT   = os.path.join(TOOLS_DIR, "status.txt")
STATUS_ANSI  = os.path.join(TOOLS_DIR, "status_ansi.txt")

FILES_HISTORY = os.path.join(TOOLS_DIR, "files_history.log")
FILES_RECENT  = os.path.join(TOOLS_DIR, "files_recent.txt")
PLANNED_DIR   = os.path.join(TOOLS_DIR, "planned")

ZIPS_SUMMARY_TXT = os.path.join(TOOLS_DIR, "zips_summary.txt")

DASHBOARD_TXT  = os.path.join(TOOLS_DIR, "dashboard.txt")
DASHBOARD_ANSI = os.path.join(TOOLS_DIR, "dashboard_ansi.txt")

LOG_INTERVAL = config.LOG_INTERVAL
CHUNK = config.CHUNK
MAX_WORKERS = min(config.MAX_WORKERS, os.cpu_count() or 2)
BAR_WIDTH = config.BAR_WIDTH
RECENT_MAX = config.RECENT_MAX
# -------------------------------------

def _c(code: str) -> str: return f"\033[{code}m"
RESET   = _c("0")
COL_OK  = _c("32")
COL_INF = _c("36")
COL_WRN = _c("33")
COL_ERR = _c("31")
COL_DIM = _c("90")

bytes_done = 0
files_done = 0
zips_done  = 0
lock = threading.Lock()
stop_event = threading.Event()
start_ts = time.time()
_recent = collections.deque(maxlen=RECENT_MAX)

# -------------- UTILITIES --------------
def human(n: float) -> str:
    for u in ("B","KiB","MiB","GiB","TiB"):
        if n < 1024 or u == "TiB": return f"{n:,.1f} {u}"
        n /= 1024

def ensure_dirs():
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(PROCESSED, exist_ok=True)
    os.makedirs(TOOLS_DIR, exist_ok=True)
    os.makedirs(PLANNED_DIR, exist_ok=True)

def log(msg: str):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG_PATH, "a") as f:
        f.write(f"[{ts}] {msg}\n")

def append_history(path: str):
    with open(FILES_HISTORY, "a") as f:
        f.write(path + "\n")
    _recent.append(path)
    with open(FILES_RECENT, "w") as f:
        f.write("\n".join(_recent) + ("\n" if _recent else ""))

def load_state():
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, "r") as f: return json.load(f)
        except Exception:
            pass
    return {"processed": {}, "errors": {}}

def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f: json.dump(state, f, indent=2, sort_keys=True)
    os.replace(tmp, STATE_PATH)

def acquire_lock():
    try:
        fd = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode()); os.close(fd)
    except FileExistsError:
        print(f"{COL_ERR}Another instance is running (lock: {LOCK_PATH}).{RESET}")
        sys.exit(1)

def release_lock():
    try: os.remove(LOCK_PATH)
    except FileNotFoundError: pass

def handle_signal(signum, frame): stop_event.set()
def paused() -> bool: return os.path.exists(PAUSE_PATH)

# -------------- DISCOVERY & ACCOUNTING --------------
def list_unprocessed_zips(state):
    all_zips = sorted(glob.glob(os.path.join(SRC, "takeout-*.zip")))
    todo = []
    for z in all_zips:
        name = os.path.basename(z)
        if name in state["processed"]:
            continue
        if os.path.exists(os.path.join(PROCESSED, name)):
            state["processed"][name] = {"moved_to": os.path.join(PROCESSED, name), "ts": int(time.time())}
            continue
        todo.append(z)
    return todo

def scan_bytes_files(zip_paths):
    total_b = 0; total_f = 0
    for z in zip_paths:
        try:
            with zipfile.ZipFile(z) as zf:
                infos = [i for i in zf.infolist() if not i.is_dir()]
                total_f += len(infos)
                total_b += sum(i.file_size for i in infos)
        except Exception:
            pass
    return total_b, total_f

def write_planned_list(zpath):
    zname = os.path.basename(zpath)
    out = os.path.join(PLANNED_DIR, f"{zname}.list")
    try:
        with zipfile.ZipFile(zpath) as zf, open(out, "w") as f:
            for i in zf.infolist():
                if not i.is_dir(): f.write(i.filename + "\n")
    except Exception as e:
        log(f"plan list failed for {zname}: {e}")

# -------------- CPU STATS (usage + temps) --------------
_prev_totals = None
_prev_cores  = {}  # core_name -> (total, idle)

def _read_proc_stat():
    total = idle = 0
    cores = {}
    try:
        with open("/proc/stat") as f:
            for line in f:
                if line.startswith("cpu "):
                    parts = line.split()
                    vals  = list(map(int, parts[1:11]))
                    idle  = vals[3] + vals[4]
                    total = sum(vals[:8])
                elif line.startswith("cpu") and line[3:].strip().isdigit():
                    parts = line.split()
                    core  = parts[0]
                    vals  = list(map(int, parts[1:11]))
                    c_idle  = vals[3] + vals[4]
                    c_total = sum(vals[:8])
                    cores[core] = (c_total, c_idle)
    except Exception:
        pass
    return total, idle, cores

def _cpu_usage():
    global _prev_totals, _prev_cores
    tot, idle, cores = _read_proc_stat()
    overall = 0.0
    percore = {}
    if _prev_totals is not None:
        d_tot  = max(1, tot  - _prev_totals[0])
        d_idle = max(0, idle - _prev_totals[1])
        overall = (1.0 - (d_idle / d_tot)) * 100.0
    for c, (t, i) in cores.items():
        pt, pi = _prev_cores.get(c, (None, None))
        if pt is not None:
            dt = max(1, t - pt)
            di = max(0, i - pi)
            percore[c] = (1.0 - (di / dt)) * 100.0
    _prev_totals = (tot, idle)
    _prev_cores  = cores
    return overall, percore

def _read_cpu_temps():
    """
    Return (avg_c, max_c, count) from /sys/class/hwmon.
    Prefer hwmon devices named 'coretemp', 'k10temp', etc.
    """
    def read_num(p):
        try:
            v = int(open(p).read().strip())
            return v / (1000.0 if v > 200 else 1.0)
        except Exception:
            return None

    temps = []
    try:
        for hw in sorted(os.listdir("/sys/class/hwmon")):
            base = os.path.join("/sys/class/hwmon", hw)
            name_path = os.path.join(base, "name")
            if not os.path.exists(name_path):
                continue
            n = open(name_path).read().strip().lower()
            if n not in ("coretemp", "k10temp", "zenpower", "x86_pkg_temp", "acpitz"):
                continue
            for fn in os.listdir(base):
                if fn.startswith("temp") and fn.endswith("_input"):
                    val = read_num(os.path.join(base, fn))
                    if val is not None:
                        temps.append(val)
    except Exception:
        pass

    if temps:
        return (sum(temps)/len(temps), max(temps), len(temps))
    return (None, None, 0)

def _fmt_cpu_line():
    """Build plain + ANSI cpu line strings (overall %, first 12 cores, temps)."""
    overall, cores = _cpu_usage()
    avg, mx, _n = _read_cpu_temps()

    core_names = sorted(cores.keys(), key=lambda s: int(s[3:]) if s[3:].isdigit() else s)
    pcs = [f"{cn[3:]}:{cores[cn]:.0f}%" for cn in core_names[:12]]
    cores_str = " ".join(pcs)

    if mx is None:
        temp_plain = "  Temp n/a"
        temp_ansi  = f"  {COL_DIM}Temp n/a{RESET}"
    else:
        temp_plain = f"  Temp {avg:.0f}/{mx:.0f}°C" if avg is not None else f"  Temp {mx:.0f}°C"
        hot = (mx >= 80)
        temp_ansi  = f"  {COL_WRN if hot else COL_INF}" + (f"Temp {avg:.0f}/{mx:.0f}°C" if avg is not None else f"Temp {mx:.0f}°C") + RESET

    plain = f"CPU {overall:>4.0f}%  [{cores_str}]{temp_plain}"
    ansi  = f"{COL_INF}CPU {overall:>4.0f}%{RESET}  {COL_DIM}[{cores_str}]{RESET}{temp_ansi}"
    return plain, ansi

# -------------- STATUS & DASHBOARD --------------
def make_status_line(z_done, z_tot, f_done, f_tot, b_done, b_tot, speed):
    pct = (b_done / b_tot * 100) if b_tot else 0.0
    fill = int((pct / 100.0) * BAR_WIDTH)
    bar_plain = "[" + "#"*fill + "-"*(BAR_WIDTH-fill) + "]"
    bar_col = f"{COL_OK}{'█'*fill}{COL_DIM}{'░'*(BAR_WIDTH-fill)}{RESET}"
    base = f"ZIPs {z_done}/{z_tot}  Files {f_done}/{f_tot}  Prog {pct:5.1f}% {bar_plain}  Data {human(b_done)}/{human(b_tot)}  Rate {human(speed)}/s  Workers {MAX_WORKERS}"
    base_col = (f"{COL_INF}ZIPs{RESET} {z_done}/{z_tot}  "
                f"{COL_INF}Files{RESET} {f_done}/{f_tot}  "
                f"{COL_INF}Prog{RESET} {pct:5.1f}% {bar_col}  "
                f"{COL_INF}Data{RESET} {human(b_done)}/{human(b_tot)}  "
                f"{COL_INF}Rate{RESET} {human(speed)}/s  "
                f"{COL_INF}Workers{RESET} {MAX_WORKERS}")
    if paused(): base += "  PAUSED"; base_col += f"  {COL_WRN}PAUSED{RESET}"
    return base, base_col

def build_zip_summary_text(state):
    """Return (plain_text, ansi_coloured) two-column Pending (left) vs Completed (right) with [OK]/[WARN]."""
    with lock:
        completed_entries = []
        for name, meta in state.get("processed", {}).items():
            verified = bool(meta.get("verified"))
            label = ("[OK]  " if verified else "[WARN] ") + name
            completed_entries.append((label, verified))
    completed_entries.sort(key=lambda x: x[0].lower())
    pending = sorted(
        os.path.basename(p)
        for p in glob.glob(os.path.join(SRC, "takeout-*.zip"))
        if os.path.basename(p) not in state.get("processed", {})
    )

    left_header  = f"Pending ({len(pending)})"
    right_header = f"Completed ({len(completed_entries)})"

    left  = [left_header]  + pending
    right = [right_header] + [lab for lab, _v in completed_entries]
    rows  = list(itertools.zip_longest(left, right, fillvalue=""))
    colw  = max(18, *(len(r[0]) for r in rows if r[0])) + 4  # based on plain lval

    ts_plain = time.strftime("Updated: %Y-%m-%d %H:%M:%S")
    ts_ansi  = f"{COL_DIM}{ts_plain}{RESET}"
    rule_plain = "-" * (colw + 28)
    rule_ansi  = f"{COL_DIM}{rule_plain}{RESET}"

    plain_lines = [ts_plain, rule_plain]
    ansi_lines  = [ts_ansi,  rule_ansi]

    for lval, rval in rows:
        # plain
        plain_lines.append(f"{lval:<{colw}}{rval or ''}")

        # coloured with ANSI-safe padding
        if lval.startswith("Pending"):
            lcol = f"{COL_DIM}{lval}{RESET}"
        else:
            lcol = lval

        if rval:
            if rval.startswith("Completed"):
                rcol = f"{COL_DIM}{rval}{RESET}"
            elif rval.startswith("[OK]"):
                rcol = f"{COL_OK}{rval}{RESET}"
            elif rval.startswith("[WARN]"):
                rcol = f"{COL_WRN}{rval}{RESET}"
            else:
                rcol = rval
        else:
            rcol = ""

        pad = " " * max(0, colw - len(lval))
        ansi_lines.append(f"{lcol}{pad}{rcol}")

    return "\n".join(plain_lines) + "\n", "\n".join(ansi_lines) + "\n"

def write_zip_summary_files(state):
    plain, _ = build_zip_summary_text(state)
    tmp = ZIPS_SUMMARY_TXT + ".tmp"
    with open(tmp, "w") as f: f.write(plain)
    os.replace(tmp, ZIPS_SUMMARY_TXT)

def printer(total_zips, total_files, total_bytes, state):
    is_tty = sys.stdout.isatty()
    while not stop_event.is_set():
        time.sleep(LOG_INTERVAL)
        with lock:
            elapsed = max(1e-6, time.time() - start_ts)
            speed = bytes_done / elapsed
            plain, ansi = make_status_line(zips_done, total_zips, files_done, total_files, bytes_done, total_bytes, speed)
        summary_plain, summary_ansi = build_zip_summary_text(state)
        cpu_plain, cpu_ansi = _fmt_cpu_line()

        try:
            with open(STATUS_TXT, "w") as f:  f.write(plain + "\n")
            with open(STATUS_ANSI, "w") as f: f.write(ansi + "\n")
        except Exception:
            pass

        dash_plain = cpu_plain + "\n" + plain + "\n\n" + summary_plain
        dash_ansi  = cpu_ansi  + "\n" + ansi  + "\n\n" + summary_ansi
        try:
            with open(DASHBOARD_TXT, "w") as f:  f.write(dash_plain)
            with open(DASHBOARD_ANSI, "w") as f: f.write(dash_ansi)
        except Exception:
            pass

        if is_tty:
            try: sys.stdout.write("\r" + ansi + " "); sys.stdout.flush()
            except Exception: pass

        if zips_done >= total_zips:
            if is_tty: sys.stdout.write("\n"); sys.stdout.flush()
            return

# -------------- VERIFY & REPAIR --------------
def verify_zip_against_extracted(zip_path: str, out_dir: str):
    """Return (ok_bool, problems_list). problems: ('missing'|'mismatch'|'zip_error', rel, expected, actual_or_msg)"""
    problems = []
    try:
        with zipfile.ZipFile(zip_path) as zf:
            for info in zf.infolist():
                if info.is_dir(): 
                    continue
                dest = os.path.join(out_dir, info.filename)
                if not os.path.exists(dest):
                    problems.append(("missing", info.filename, info.file_size, -1))
                else:
                    sz = os.path.getsize(dest)
                    if sz != info.file_size:
                        problems.append(("mismatch", info.filename, info.file_size, sz))
        return (len(problems) == 0, problems)
    except Exception as e:
        return (False, [("zip_error", os.path.basename(zip_path), -1, str(e))])

def repair_missing_files(zip_path: str, out_dir: str, problems):
    fixed = 0
    with zipfile.ZipFile(zip_path) as zf:
        for kind, rel, expected, actual in problems:
            if kind not in ("missing", "mismatch"):
                continue
            srcinfo = zf.getinfo(rel)
            dest = os.path.join(out_dir, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            part = dest + ".part"
            with zf.open(srcinfo) as src, open(part, "wb") as dst:
                for chunk in iter(lambda: src.read(CHUNK), b""):
                    if not chunk:
                        break
                    if stop_event.is_set() or paused():
                        return fixed
                    dst.write(chunk)
            os.replace(part, dest)
            fixed += 1
    return fixed

# -------------- CORE EXTRACTION --------------
def extract_zip(zpath, state):
    """Return True if fully processed (and verified), False if stopped/failed."""
    global bytes_done, files_done
    zname = os.path.basename(zpath)

    write_planned_list(zpath)

    try:
        with zipfile.ZipFile(zpath) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    os.makedirs(os.path.join(OUT, info.filename), exist_ok=True)
                    continue
                if stop_event.is_set():
                    return False
                dest = os.path.join(OUT, info.filename)
                os.makedirs(os.path.dirname(dest), exist_ok=True)

                if os.path.exists(dest) and os.path.getsize(dest) == info.file_size:
                    with lock:
                        bytes_done += info.file_size
                        files_done += 1
                        append_history(dest)
                    continue

                with lock: append_history(dest)

                part = dest + ".part"
                with zf.open(info) as src, open(part, "wb") as dst:
                    for chunk in iter(lambda: src.read(CHUNK), b""):
                        if not chunk: break
                        if stop_event.is_set() or paused(): return False
                        dst.write(chunk)
                os.replace(part, dest)

                with lock:
                    bytes_done += info.file_size
                    files_done += 1

        # move zip to processed
        target = os.path.join(PROCESSED, zname)
        try: os.replace(zpath, target)
        except OSError:
            try: shutil.move(zpath, target)
            except Exception: pass

        # verify and one repair pass if needed
        ok, problems = verify_zip_against_extracted(target, OUT)
        if not ok:
            repaired = repair_missing_files(target, OUT, problems)
            ok2, problems2 = verify_zip_against_extracted(target, OUT)
            if ok2:
                state["processed"][zname] = {"moved_to": target, "ts": int(time.time()), "verified": True, "repaired": repaired}
                save_state(state)
                return True
            else:
                state.setdefault("errors", {})[zname] = {"stage": "verify", "problems": problems2}
                state["processed"][zname] = {"moved_to": target, "ts": int(time.time()), "verified": False}
                save_state(state); log(f"VERIFY FAILED {zname}: {len(problems2)} problem(s)")
                return False
        else:
            state["processed"][zname] = {"moved_to": target, "ts": int(time.time()), "verified": True}
            save_state(state)
            return True

    except Exception as e:
        state.setdefault("errors", {})[zname] = str(e); save_state(state); log(f"ERROR {zname}: {e}")
        return False

# -------------- MAIN --------------
def main():
    ensure_dirs()
    acquire_lock()
    for s in (signal.SIGINT, signal.SIGTERM): signal.signal(s, handle_signal)

    state = load_state()
    todo = list_unprocessed_zips(state)
    total_bytes, total_files = scan_bytes_files(todo); save_state(state)

    intro = (f"Found {len(todo)} pending ZIP(s)  Processed {len(state['processed'])}  in {SRC}\n"
             f"Output: {OUT}\nProcessed ZIPs: {PROCESSED}\n"
             f"Pause: touch {PAUSE_PATH} | Resume: rm {PAUSE_PATH} | Stop: Ctrl+C / kill -TERM <pid>")
    print(intro); log(intro)

    # initial dashboard immediately
    cpu0_plain, cpu0_ansi = _fmt_cpu_line()
    plain0, ansi0 = make_status_line(0, len(todo), 0, total_files, 0, total_bytes, 0.0)
    summary_plain, summary_ansi = build_zip_summary_text(state)
    with open(DASHBOARD_TXT, "w") as f:  f.write(cpu0_plain + "\n" + plain0 + "\n\n" + summary_plain)
    with open(DASHBOARD_ANSI, "w") as f: f.write(cpu0_ansi  + "\n" + ansi0  + "\n\n" + summary_ansi)
    write_zip_summary_files(state)

    t = threading.Thread(target=printer, args=(len(todo), total_files, total_bytes, state), daemon=True); t.start()

    global zips_done
    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, max(1, len(todo)))) as ex:
        futs = []
        for z in todo:
            while paused() and not stop_event.is_set(): time.sleep(0.5)
            futs.append(ex.submit(extract_zip, z, state))
        for _ in as_completed(futs):
            with lock: zips_done += 1
            while paused() and not stop_event.is_set(): time.sleep(0.5)

    t.join(); release_lock()
    msg = "All done." if not stop_event.is_set() else "Stopped cleanly. Safe to resume later; already-completed files and moved ZIPs are preserved."
    print(msg); log(msg)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        stop_event.set()
        print("\nInterrupted — state saved. You can resume later."); log("Interrupted by user.")
        try: release_lock()
        except Exception: pass
        sys.exit(0)
