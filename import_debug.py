# Python
# import_debug.py
import builtins
import faulthandler
import sys
import time

faulthandler.enable()

_real_import = builtins.__import__


def timed_import(name, globals=None, locals=None, fromlist=(), level=0):
    t0 = time.time()
    try:
        return _real_import(name, globals, locals, fromlist, level)
    finally:
        dt = time.time() - t0
        if dt > 0.2:
            sys.stdout.write(f"[IMPORT {dt:7.3f}s] {name} fromlist={fromlist}\n")
            sys.stdout.flush()


builtins.__import__ = timed_import


# Авто-дамп стека, если зависло надолго
# def dump_later(sec: int):
#   time.sleep(sec)
#  sys.stdout.write(f"\n[import_debug] HANG > {sec}s, dumping traceback...\n")
# sys.stdout.flush()
# faulthandler.dump_traceback(file=sys.stdout)


# import threading

# threading.Thread(target=dump_later, args=(10,), daemon=True).start()

if __name__ == "__main__":
    # ВАЖНО: меняй тут цель на нужный модуль
    target = sys.argv[1] if len(sys.argv) > 1 else "main"
    __import__(target)
    print("[import_debug] import finished OK")
