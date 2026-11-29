#!/usr/bin/env python3
"""Drive native pointer events through a custom title bar and rounded window region."""
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import threading
import time

from isolated import desktop
from screencast import recording

qa = Path(os.environ["WECOM_QA_ROOT"]).resolve()
wine = qa / "wine/bin/wine"
exe = qa / "frame-resize-input.exe"
subprocess.run(["x86_64-w64-mingw32-gcc", "-O2", "-Wall", "-Wextra", "-Werror",
                str(Path(__file__).with_name("frame-resize-input.c")), "-o", str(exe), "-lgdi32", "-luser32"],
               check=True)
report = {"host_desktop_used": False, "account_used": False, "cases": []}

with desktop(qa) as env:
    server = qa / "wine/bin/wineserver"
    env.update(WINEPREFIX=str(qa / "prefix"), WINESERVER=str(server), WINEDEBUG="-all",
               WINE_X11_OWNED_FRAME="1", WINE_X11_FRAME_ATTACHED_CLASSES="ResizeInputCaption",
               WINE_X11_FRAME_RESIZE_CLASSES="ResizeInputCaption",
               WINEDLLOVERRIDES="winewayland.drv=d;mscoree,mshtml,winemenubuilder=")
    with (qa / "fixture.log").open("w") as log, recording(qa, env, "resize-input", interactive=True) as capture:
        app = subprocess.Popen([wine, exe], env=env, text=True, stdout=subprocess.PIPE, stderr=log)
        lines = Queue()

        def read():
            for line in app.stdout:
                lines.put(json.loads(line))

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            ready = lines.get(timeout=15)
            assert ready["event"] == "ready", ready
            left, top, right, bottom = ready["rect"]
            cases = (("client", left + 120, top + 80, True, 1),
                     ("top-left", left + 2, top + 2, True, 13),
                     ("top-right", right - 3, top + 2, True, 14),
                     ("bottom-left", left + 2, bottom - 3, True, 16),
                     ("bottom-right", right - 3, bottom - 3, True, 17),
                     ("title-button", left + 120, top + 15, False, 1),
                     ("title-drag", left + 210, top + 15, False, 2))
            # First confirm a composed frame. The fixture's ready line only marks the Win32 map request.
            capture(qa / "ready.png")
            capture.pointer(180, 130)
            time.sleep(.08)
            capture.button(True)
            time.sleep(.08)
            capture.button(False)
            last_hook_press = ready["hook_presses"]
            for name, x, y, owner, hit in cases:
                capture.pointer(x, y)
                time.sleep(.08)  # Let the compositor route the pointer before clicking.
                capture.button(True)
                time.sleep(.08)
                capture.button(False)
                try:
                    result = lines.get(timeout=2)
                except Empty:
                    result = None
                passed = bool(result and result["event"] == "press" and
                              (result["owner"], result["hit"]) == (owner, hit) and
                              result["hook_flags"] == 0 and result["hook_presses"] > last_hook_press)
                if result:
                    last_hook_press = result["hook_presses"]
                report["cases"].append(dict(name=name, expected=[owner, hit], result=result, passed=passed))
        finally:
            subprocess.run([server, "-k"], env=env, check=True, timeout=10)
            app.wait(timeout=10)
            reader.join(timeout=5)
report["passed"] = len(report["cases"]) == 7 and all(case["passed"] for case in report["cases"])
(qa / "result.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report))
raise SystemExit(0 if report["passed"] else 1)
