#!/usr/bin/env python3
import os, sys, json, zipfile, argparse, time, shutil

# Import configuration
try:
    import config
except ImportError:
    print("ERROR: Missing config.py. Please copy config.example.py to config.py and configure your paths.")
    sys.exit(1)

SRC = config.SRC
OUT  = config.OUT
PROC = config.PROCESSED
STATE = os.path.join(config.TOOLS_DIR, "takeout_state.json")
CHUNK = config.CHUNK

def verify_zip(zpath, out_dir):
    problems = []
    try:
        with zipfile.ZipFile(zpath) as zf:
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
        return (False, [("zip_error", os.path.basename(zpath), -1, str(e))])

def repair(zip_path, out_dir, problems):
    fixed = 0
    with zipfile.ZipFile(zip_path) as zf:
        for kind, rel, exp, got in problems:
            if kind not in ("missing", "mismatch"):
                continue
            info = zf.getinfo(rel)
            dest = os.path.join(out_dir, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            part = dest + ".part"
            with zf.open(info) as src, open(part, "wb") as dst:
                for chunk in iter(lambda: src.read(CHUNK), b""):
                    if not chunk: break
                    dst.write(chunk)
            os.replace(part, dest)
            fixed += 1
    return fixed

def main():
    ap = argparse.ArgumentParser(description="Verify extracted files match processed ZIP contents.")
    ap.add_argument("--repair", action="store_true", help="Attempt to repair missing/mismatched files by re-extracting just those members.")
    ap.add_argument("--zip", help="Verify a single zip by name (e.g., takeout-...-005.zip). If omitted, verify all processed zips.")
    args = ap.parse_args()

    state = {}
    if os.path.exists(STATE):
        try: state = json.load(open(STATE))
        except Exception: state = {}

    targets = []
    if args.zip:
        p = os.path.join(PROC, args.zip)
        if not os.path.exists(p):
            print(f"✗ not found: {p}")
            sys.exit(2)
        targets = [p]
    else:
        targets = sorted([os.path.join(PROC, f) for f in os.listdir(PROC) if f.endswith(".zip")])

    if not targets:
        print("No processed zips to verify.")
        return

    ok_all = True
    for zp in targets:
        name = os.path.basename(zp)
        ok, problems = verify_zip(zp, OUT)
        if ok:
            print(f"✔ {name} verified OK")
            # update state if present
            if state.get("processed") is not None:
                state.setdefault("processed", {}).setdefault(name, {})["verified"] = True
        else:
            ok_all = False
            print(f"✗ {name} has {len(problems)} problem(s)")
            for k, rel, exp, got in problems[:10]:
                if k == "zip_error":
                    print(f"   - {k}: {rel} ({got})")
                else:
                    print(f"   - {k}: {rel}  expected={exp} got={got}")
            if len(problems) > 10:
                print(f"   … and {len(problems)-10} more")

            if args.repair:
                fixed = repair(zp, OUT, problems)
                ok2, problems2 = verify_zip(zp, OUT)
                if ok2:
                    print(f"   → repaired {fixed} file(s); now OK")
                    if state.get("processed") is not None:
                        state.setdefault("processed", {}).setdefault(name, {})["verified"] = True
                else:
                    print(f"   → still failing ({len(problems2)} problem(s))")
                    state.setdefault("errors", {})[name] = {"stage": "verify_all", "problems": problems2}
                    state.setdefault("processed", {}).setdefault(name, {})["verified"] = False

    # persist state updates
    if state:
        tmp = STATE + ".tmp"
        with open(tmp, "w") as f: json.dump(state, f, indent=2, sort_keys=True)
        os.replace(tmp, STATE)

    if not ok_all:
        sys.exit(1)

if __name__ == "__main__":
    main()
