#!/usr/bin/env python3
"""Check CF_HDROP export and drag imports through GTK in a private XWayland session."""
import argparse
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GdkX11', '3.0')
from gi.repository import Gio, GLib


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--runtime', required=True, type=Path)
parser.add_argument('--qa', required=True, type=Path)
parser.add_argument('--expect-unsupported', action='store_true',
                    help='Check the unpatched runtime as a negative control')
args = parser.parse_args()
runtime = args.runtime.resolve(strict=True)
qa = args.qa.resolve()
assert not qa.exists(), 'Use a new disposable QA directory'
qa.mkdir(parents=True)
(qa / '.wecom-frame-qa').touch()
(qa / 'wine').symlink_to(runtime, target_is_directory=True)
os.environ['WECOM_QA_ROOT'] = str(qa)
sys.path.insert(0, str(Path(__file__).resolve().parent / 'frame-composition'))
from isolated import desktop


def windows(path):
    return 'Z:' + str(path).replace('/', '\\')


def check_drag(architecture, fixture, name, payloads, expected):
    requests = []

    def provide(widget, data, info, timestamp):
        target = data.get_target()
        requests.append(target.name())
        data.set(target, 8, payloads[target.name()].encode())

    owner = Gtk.Invisible()
    owner.realize()
    owner.connect('selection-get', provide)
    selection = Gdk.Atom.intern('XdndSelection', False)
    targets = [Gdk.Atom.intern(key, False) for key in payloads]
    for atom in targets:
        Gtk.selection_add_target(owner, selection, atom, 0)
    assert Gtk.selection_owner_set(owner, selection, Gdk.CURRENT_TIME)
    with (qa / (architecture + '-' + name + '.log')).open('w') as log:
        proc = subprocess.Popen([str(runtime / 'bin/wine'), str(fixture), 'xdnd',
                                 windows(sources[0]), payloads['UTF8_STRING']],
                                env=env, stdout=subprocess.PIPE, stderr=log, text=True)
    try:
        assert select.select([proc.stdout], [], [], 10)[0], 'Drop target not ready'
        xid = int(proc.stdout.readline())
        dest = GdkX11.X11Window.foreign_new_for_display(Gdk.Display.get_default(), xid)
        protocol, target = dest.get_drag_protocol()
        assert protocol == Gdk.DragProtocol.XDND, (name, xid, protocol)
        drag = Gdk.drag_begin(owner.get_window(), targets)
        _, x, y = dest.get_origin()
        Gdk.drag_motion(drag, target, protocol, x + 80, y + 80,
                        Gdk.DragAction.COPY, Gdk.DragAction.COPY, Gdk.CURRENT_TIME)
        deadline = time.monotonic() + 8
        while proc.poll() is None:
            Gtk.main_iteration_do(False)
            assert time.monotonic() < deadline, 'Drop target timed out'
            time.sleep(0.005)
        result = proc.stdout.read().splitlines()
        report['cases'].append(dict(architecture=architecture, case=name, offered=list(payloads),
                                    requests=requests, received=result,
                                    passed=proc.returncode == 0 and result == [expected]))
    finally:
        owner.destroy()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()


fixtures = {}
for architecture, compiler in (('32', 'i686-w64-mingw32-gcc'), ('64', 'x86_64-w64-mingw32-gcc')):
    fixture = qa / ('clipboard' + architecture + '.exe')
    subprocess.run([compiler, '-std=gnu11', '-municode', '-O2', '-Wall', '-Wextra', '-Werror',
                    str(Path(__file__).with_name('clipboard-files.c')), '-o', str(fixture),
                    '-luser32', '-lole32', '-luuid', '-lshell32'], check=True)
    fixtures[architecture] = fixture

directory = qa / 'sources/nested directory'
directory.mkdir(parents=True)
sources = []
for index, name in enumerate(('ascii.txt', '中文 文件.txt', 'hash#percent%plus+semicolon;.txt')):
    path = directory / name
    path.write_bytes(bytes([0, 255, index]) + name.encode())
    sources.append(path)
cases = [('ascii', 'unicode', sources[:1]), ('unicode', 'unicode', sources[1:2]),
         ('escaped', 'unicode', sources[2:]), ('multiple', 'unicode', sources),
         ('ansi', 'ansi', sources[:1]), ('text', 'text', ['剪贴板 text 123'])]
text = {'UTF8_STRING': '拖放 text 123'}
mixed = {'x-special/gnome-copied-files': 'copy\n' + sources[0].as_uri(), **text}
files = {**mixed, 'text/uri-list': sources[0].as_uri() + '\r\n'}
report = {'negative_control': args.expect_unsupported, 'host_desktop_used': False, 'cases': []}

with desktop(qa) as env:
    env.update(WINEPREFIX=str(qa / 'prefix'), WINESERVER=str(runtime / 'bin/wineserver'),
               WINEDEBUG='-all', GDK_BACKEND='x11')
    os.environ.update(env)
    from gi.repository import Gdk, GdkX11, Gtk
    Gtk.init([])
    assert Gdk.Display.get_default().get_name() == env['DISPLAY']
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    copied_files = Gdk.Atom.intern('x-special/gnome-copied-files', False)
    try:
        for architecture, fixture in fixtures.items():
            for name, mode, values in cases:
                output = qa / (architecture + '-' + name)
                output.mkdir()
                ready, done = output / 'ready', output / 'done'
                arguments = values if mode == 'text' else [windows(path) for path in values]
                with (output / 'wine.log').open('w') as log:
                    process = subprocess.Popen([str(runtime / 'bin/wine'), str(fixture), mode,
                                                windows(ready), windows(done), *arguments],
                                               env=env, stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 15
                    while not ready.exists():
                        assert process.poll() is None, (architecture, name, process.returncode)
                        assert time.monotonic() < deadline, (architecture, name, 'clipboard owner not ready')
                        time.sleep(0.05)
                    if mode == 'text':
                        assert clipboard.wait_for_text() == values[0]
                        assert not clipboard.wait_is_target_available(copied_files)
                        report['cases'].append({'architecture': architecture, 'case': name, 'passed': True})
                        continue
                    uris = clipboard.wait_for_uris()
                    assert uris and len(uris) == len(values), (architecture, name, uris)
                    if not args.expect_unsupported:
                        selection = clipboard.wait_for_contents(copied_files)
                        assert selection is not None, (architecture, name, 'no file manager selection')
                        payload = bytes(selection.get_data()).decode('utf-8')
                        assert payload == 'copy' + ''.join('\n' + uri for uri in uris), payload
                    for source, uri in zip(values, uris):
                        native = Gio.File.new_for_uri(uri)
                        target = output / source.name
                        try:
                            native.copy(Gio.File.new_for_path(str(target)), Gio.FileCopyFlags.NONE, None, None, None)
                        except GLib.Error as error:
                            assert args.expect_unsupported and error.matches(Gio.io_error_quark(),
                                                                            Gio.IOErrorEnum.NOT_SUPPORTED), error
                        else:
                            assert not args.expect_unsupported, 'Negative control unexpectedly copied a file'
                            assert Path(native.get_path()).resolve() == source
                            assert target.read_bytes() == source.read_bytes()
                    report['cases'].append({'architecture': architecture, 'case': name, 'uris': uris, 'passed': True})
                finally:
                    done.touch()
                    process.wait(timeout=5)
                    assert process.returncode == 0, (architecture, name, process.returncode)
            if not args.expect_unsupported:
                check_drag(architecture, fixture, 'xdnd-text', text, 'text')
                check_drag(architecture, fixture, 'xdnd-mixed', mixed, 'text')
                check_drag(architecture, fixture, 'xdnd-file', files, 'file')
    finally:
        for option in ('-k', '-w'):
            subprocess.run([str(runtime / 'bin/wineserver'), option], env=env, check=True, timeout=15)

report['passed'] = all(case['passed'] for case in report['cases'])
(qa / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
print(json.dumps(report, ensure_ascii=False, indent=2))
raise SystemExit(0 if report['passed'] else 1)
