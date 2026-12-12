#!/bin/bash
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive
profile=$(cat /etc/wecom-repro-profile)
dpkg --add-architecture i386
apt-get update
common=(
    dbus-x11 openssh-server sudo curl locales x11-utils x11-xserver-utils xdotool xterm xtrace
    python3-gi python3-pil python3-dbus python3-numpy python3-pyqt6
    gcc-mingw-w64-x86-64 gcc-mingw-w64-i686
    libgl1 libegl1 libgl1-mesa-dri mesa-utils xwayland libvulkan1 libxkbregistry0 libpulse0 libasound2-plugins
    libglib2.0-bin xdg-utils xdg-desktop-portal file fonts-dejavu fonts-noto-cjk
    pipewire gstreamer1.0-pipewire gstreamer1.0-plugins-good
)
if [[ $profile == gnome46 ]]; then
    desktop=(gnome-shell gnome-session gdm3 xserver-xorg gnome-terminal)
else
    desktop=(plasma-desktop plasma-workspace kwin-wayland sddm kscreen konsole)
fi
apt-get install -y --no-install-recommends "${common[@]}" "${desktop[@]}"
sed -i -e 's/^# *en_US.UTF-8 UTF-8/en_US.UTF-8 UTF-8/' \
    -e 's/^# *zh_CN.UTF-8 UTF-8/zh_CN.UTF-8 UTF-8/' /etc/locale.gen
locale-gen
update-locale LANG=en_US.UTF-8
mkdir -p /home/repro/qa /home/repro/.config /var/lib/AccountsService/users
touch /home/repro/qa/.wecom-frame-qa
if [[ $profile == gnome46 ]]; then
    cat >/etc/gdm3/custom.conf <<'EOF'
[daemon]
WaylandEnable=false
AutomaticLoginEnable=true
AutomaticLogin=repro
EOF
    cat >/var/lib/AccountsService/users/repro <<'EOF'
[User]
XSession=gnome-xorg
SystemAccount=false
EOF
else
    mkdir -p /etc/sddm.conf.d /home/repro/.config
    sed -i '/^KWIN_SCREENSHOT_NO_PERMISSION_CHECKS=/d' /etc/environment
    printf 'KWIN_SCREENSHOT_NO_PERMISSION_CHECKS=1\n' >>/etc/environment
    cat >/etc/sddm.conf.d/wecom-repro.conf <<'EOF'
[Autologin]
User=repro
Session=plasma.desktop
Relogin=true
[General]
DisplayServer=x11
EOF
    cat >/home/repro/.config/kscreenlockerrc <<'EOF'
[Daemon]
Autolock=false
LockOnResume=false
EOF
fi
chown -R repro:repro /home/repro/qa /home/repro/.config
systemctl set-default graphical.target
dpkg-query -W > /home/repro/qa/packages.txt
touch /home/repro/qa/setup-complete
systemctl restart display-manager
