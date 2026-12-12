#!/usr/bin/env python3
"""Manage disposable local desktop VMs for WeCom frame reproduction."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

import yaml

REPO = Path(__file__).resolve().parents[2]
ROOT = REPO / '.local-build/desktop-repro'
PROFILES = {
    'gnome46': {
        'base': 'https://cloud-images.ubuntu.com/noble/current/',
        'image': 'noble-server-cloudimg-amd64.img',
        'checksum': 'SHA256SUMS', 'hash': 'sha256',
        'ssh': 22846, 'seed': 18846, 'vnc': 5919,
    },
    'plasma6': {
        'base': 'https://cloud.debian.org/images/cloud/trixie/latest/',
        'image': 'debian-13-generic-amd64.qcow2',
        'checksum': 'SHA512SUMS', 'hash': 'sha512',
        'ssh': 22863, 'seed': 18863, 'vnc': 5920,
    },
}


def run(argv, **kwargs):
    return subprocess.run(argv, check=True, **kwargs)


def alive(pidfile):
    if not pidfile.exists():
        return False
    pid = int(pidfile.read_text())
    try:
        os.kill(pid, 0)
        command = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        marker = 'wecom-' + pidfile.parent.name if pidfile.name == 'qemu.pid' else str(pidfile.parent / 'seed')
        return os.fsencode(marker) in command
    except (ProcessLookupError, FileNotFoundError):
        return False


def prepare(name, config, directory):
    directory.mkdir(parents=True, exist_ok=True)
    image = directory / config['image']
    checksum = directory / config['checksum']
    if not image.exists():
        partial = image.with_suffix(image.suffix + '.partial')
        run(['curl', '-fL', '--retry', '3', '-o', str(partial), config['base'] + config['image']])
        run(['curl', '-fsSL', '-o', str(checksum), config['base'] + config['checksum']])
        partial.rename(image)
    lines = [line for line in checksum.read_text().splitlines() if line.split()[-1].lstrip('*') == image.name]
    assert len(lines) == 1, 'Official checksum entry missing'
    digest = hashlib.new(config['hash'])
    with image.open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(data)
    assert digest.hexdigest() == lines[0].split()[0], 'Official image checksum mismatch'
    (directory / 'source.json').write_text(json.dumps(config | {'digest': digest.hexdigest()}, indent=2) + '\n')
    overlay = directory / 'desktop.qcow2'
    if not overlay.exists():
        run(['qemu-img', 'create', '-f', 'qcow2', '-F', 'qcow2', '-b', str(image), str(overlay), '28G'])
    key = directory / 'id_ed25519'
    if not key.exists():
        run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(key), '-C', 'wecom-isolated-repro'])
    seed = directory / 'seed'
    seed.mkdir(exist_ok=True)
    password_file = directory / 'console-password'
    if not password_file.exists():
        password_file.write_text(secrets.token_urlsafe(18) + '\n')
        password_file.chmod(0o600)
    hashed = subprocess.check_output(['openssl', 'passwd', '-6', '-stdin'], input=password_file.read_bytes()).decode()
    cloud = {
        'hostname': 'wecom-' + name,
        'manage_etc_hosts': True,
        'users': [{
            'name': 'repro', 'uid': 1000, 'shell': '/bin/bash', 'lock_passwd': False,
            'passwd': hashed.strip(), 'sudo': 'ALL=(ALL) NOPASSWD:ALL',
            'groups': ['sudo', 'video', 'render'], 'ssh_authorized_keys': [key.with_suffix('.pub').read_text().strip()],
        }],
        'ssh_pwauth': False,
        'write_files': [
            {'path': '/etc/wecom-repro-profile', 'content': name + '\n'},
            {'path': '/root/wecom-guest-setup.sh', 'permissions': '0700',
             'content': Path(__file__).with_name('guest-setup.sh').read_text()},
        ],
        'runcmd': [['bash', '-c', 'bash /root/wecom-guest-setup.sh > /var/log/wecom-env-setup.log 2>&1']],
    }
    (seed / 'user-data').write_text('#cloud-config\n' + yaml.safe_dump(cloud))
    (seed / 'meta-data').write_text(f'instance-id: wecom-{name}-1\nlocal-hostname: wecom-{name}\n')
    (seed / 'vendor-data').write_text('#cloud-config\n{}\n')
    network = {'version': 2, 'ethernets': {'ethernet': {'match': {'name': 'en*'}, 'dhcp4': True}}}
    (seed / 'network-config').write_text(yaml.safe_dump(network))
    print(f'{name}: prepared {overlay}')


def start(name, config, directory, render_node):
    if alive(directory / 'qemu.pid'):
        print(name + ': already running')
        return
    for port in (config['ssh'], config['seed'], config['vnc']):
        with socket.socket() as candidate:
            candidate.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            candidate.bind(('127.0.0.1', port))
    http_log = (directory / 'seed-http.log').open('ab')
    http = subprocess.Popen([sys.executable, '-m', 'http.server', str(config['seed']), '--bind', '127.0.0.1',
                             '--directory', str(directory / 'seed')], stdout=http_log, stderr=http_log,
                            start_new_session=True)
    (directory / 'http.pid').write_text(str(http.pid) + '\n')
    qmp = directory / 'qmp.sock'
    qmp.unlink(missing_ok=True)
    argv = [
        'qemu-system-x86_64', '-name', 'wecom-' + name, '-enable-kvm', '-machine', 'q35', '-cpu', 'host',
        '-smp', '2', '-m', '4096', '-drive', f'file={directory / "desktop.qcow2"},if=virtio,format=qcow2',
        '-device', ('virtio-vga-gl' if render_node else 'virtio-vga') + ',max_outputs=2',
        '-device', 'qemu-xhci', '-device', 'usb-tablet',
        '-device', 'virtio-rng-pci', '-netdev', f'user,id=net0,hostfwd=tcp:127.0.0.1:{config["ssh"]}-:22',
        '-device', 'virtio-net-pci,netdev=net0', '-display',
        f'egl-headless,rendernode={render_node}' if render_node else 'none',
        '-vnc', f'127.0.0.1:{config["vnc"] - 5900}',
        '-qmp', f'unix:{qmp},server=on,wait=off', '-serial', f'file:{directory / "serial.log"}',
        '-smbios', f'type=1,serial=ds=nocloud;s=http://10.0.2.2:{config["seed"]}/',
        '-daemonize', '-pidfile', str(directory / 'qemu.pid'),
    ]
    (directory / 'qemu-argv.json').write_text(json.dumps(argv, indent=2) + '\n')
    try:
        run(argv)
    except subprocess.CalledProcessError:
        http.terminate()
        raise
    print(f'{name}: SSH localhost:{config["ssh"]}, VNC localhost:{config["vnc"]}')


def ssh(config, directory, command):
    return subprocess.call([
        'ssh', '-i', str(directory / 'id_ed25519'), '-o', 'IdentitiesOnly=yes',
        '-o', 'StrictHostKeyChecking=accept-new', '-o', f'UserKnownHostsFile={directory / "known_hosts"}',
        '-o', 'ConnectTimeout=5', '-p', str(config['ssh']), 'repro@127.0.0.1', *command,
    ])


def qmp(directory, command, arguments=None):
    with socket.socket(socket.AF_UNIX) as channel:
        channel.connect(str(directory / 'qmp.sock'))
        stream = channel.makefile('rwb')
        stream.readline()
        for request in ({'execute': 'qmp_capabilities'},
                        {'execute': command, 'arguments': arguments or {}}):
            stream.write(json.dumps(request).encode() + b'\n')
            stream.flush()
            while True:
                reply = json.loads(stream.readline())
                if 'return' in reply or 'error' in reply:
                    break
        print(json.dumps(reply))


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--render-node', type=Path, help='Enable VirtIO 3D through this existing host render node')
parser.add_argument('action', choices=['prepare', 'start', 'ssh', 'copy', 'fetch', 'status', 'stop', 'capture', 'qmp'])
parser.add_argument('profile', choices=PROFILES)
parser.add_argument('command', nargs=argparse.REMAINDER)
args = parser.parse_args()
config = PROFILES[args.profile]
directory = ROOT / args.profile
if args.action == 'prepare':
    prepare(args.profile, config, directory)
elif args.action == 'start':
    start(args.profile, config, directory, args.render_node)
elif args.action == 'ssh':
    raise SystemExit(ssh(config, directory, args.command))
elif args.action == 'copy':
    run(['scp', '-i', str(directory / 'id_ed25519'), '-o', 'IdentitiesOnly=yes',
         '-o', 'StrictHostKeyChecking=accept-new', '-o', f'UserKnownHostsFile={directory / "known_hosts"}',
         '-P', str(config['ssh']), *args.command[:-1], 'repro@127.0.0.1:' + args.command[-1]])
elif args.action == 'fetch':
    run(['scp', '-i', str(directory / 'id_ed25519'), '-o', 'IdentitiesOnly=yes',
         '-o', 'StrictHostKeyChecking=accept-new', '-o', f'UserKnownHostsFile={directory / "known_hosts"}',
         '-P', str(config['ssh']), 'repro@127.0.0.1:' + args.command[0], args.command[1]])
elif args.action == 'status':
    print(json.dumps({'running': alive(directory / 'qemu.pid'), 'ports': config}, indent=2))
elif args.action == 'stop':
    if alive(directory / 'qemu.pid'):
        qmp(directory, 'system_powerdown')
    if alive(directory / 'http.pid'):
        os.kill(int((directory / 'http.pid').read_text()), 15)
elif args.action == 'capture':
    output = Path(args.command[0]).resolve()
    qmp(directory, 'screendump', {'filename': str(output)})
elif args.action == 'qmp':
    qmp(directory, args.command[0], json.loads(args.command[1]) if len(args.command) > 1 else None)
