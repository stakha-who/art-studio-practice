from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]


def check():
    started = datetime.now(timezone.utc)
    run_id = started.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    folder = ROOT / "check-runs" / run_id
    folder.mkdir(parents=True)
    results = {"started_utc": started.isoformat(), "stages": []}
    env = dict(os.environ, PYTHONUTF8="1")
    env.setdefault("STUDIO_JAVA_COMMAND", "java -Dfile.encoding=UTF-8 -jar java/target/art-studio-1.0.0.jar")
    python = [sys.executable, "-B"]
    discovery = python + ["-m", "unittest", "discover", "-s", "tests", "-v", "-p"]
    steps = [
        ("python", discovery + ["test_rules.py"]),
        ("java", [shutil.which("mvn") or "mvn", "-B", "-ntp", "-f", "java/pom.xml", "package"]),
        ("schema", python + ["python/studio.py", "init"]),
        ("sql", [shutil.which("psql") or "psql", "-X", "-w", "-v", "ON_ERROR_STOP=1",
                 "-f", "database/check_constraints.sql"]),
        ("parity", discovery + ["test_parity.py"]),
    ]
    print(folder, flush=True)
    for name, command in steps:
        start = monotonic()
        log = folder / (name + ".log")
        with log.open("wb") as output:
            try:
                process = subprocess.run(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                         stdout=output, stderr=subprocess.STDOUT, timeout=600)
                status = process.returncode
            except (OSError, subprocess.TimeoutExpired) as error:
                output.write(str(error).encode("utf-8"))
                status = 1
        elapsed = round(monotonic() - start, 3)
        results["stages"].append({"stage": name, "seconds": elapsed, "exit": status, "log": log.name})
        results["passed"] = status == 0 and len(results["stages"]) == len(steps)
        (folder / "summary.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        print(f"{name}: {elapsed:.3f}s, exit {status}", flush=True)
        if status:
            print(f"See {log}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    if not os.environ.get("PGDATABASE"):
        sys.exit("Set PGDATABASE to a dedicated test database")
    sys.exit(check())
