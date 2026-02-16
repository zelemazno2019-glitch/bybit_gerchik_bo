# Python
# run_all.py (ПОЛНОСТЬЮ ЗАМЕНИ ЭТИМ КОДОМ)
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))


def start(name: str, script: str):
    # ВАЖНО:
    # 1) cwd=ROOT чтобы все относительные пути (marketdata.sqlite) были одинаковые
    # 2) -u + PYTHONUNBUFFERED чтобы логи/print шли сразу
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"

    return subprocess.Popen(
        [sys.executable, "-u", os.path.join(ROOT, script)],
        cwd=ROOT,
        env=env,
        stdout=sys.stdout,
        stderr=sys.stderr,
    )


def terminate_all(procs):
    for p in procs:
        if p.poll() is None:
            try:
                p.terminate()
            except Exception:
                pass


def main():
    from db import init_db

    init_db()
    # Анализ запускаем только если явно попросили флагом
    if "--analyze" in sys.argv:
        import analyze_signals_basic

        analyze_signals_basic.main()

    procs = []
    procs.append(("archiver", start("archiver", "candle_archiver.py")))
    time.sleep(5)

    procs.append(("wf", start("wf", "main.py")))
    time.sleep(3)

    procs.append(("tracker", start("tracker", "signal_tracker.py")))

    # мониторим: если любой упал -> печатаем код -> гасим остальных
    try:
        while True:
            for name, p in procs:
                rc = p.poll()
                if rc is not None:
                    print(
                        f"[run_all] process '{name}' exited with code {rc}", flush=True
                    )
                    terminate_all([pp for _, pp in procs])
                    return
            time.sleep(1)
    except KeyboardInterrupt:
        print("[run_all] Ctrl+C: terminating all...", flush=True)
        terminate_all([pp for _, pp in procs])


if __name__ == "__main__":
    main()
