#!/bin/bash
# Builds CR8OS on top of the Kinoite base image.
# Runs once inside the container build; see Containerfile.

set -ouex pipefail

### 1. Copy CR8OS files (branding, configs, the cr8 command) into the image
cp -avf "/ctx/system_files"/. /

### 2. Developer, science and AI toolset
dnf5 install -y \
    git \
    git-lfs \
    gh \
    tmux \
    htop \
    btop \
    nvtop \
    fastfetch \
    distrobox \
    just \
    neovim \
    gcc \
    gcc-c++ \
    make \
    cmake \
    python3-devel \
    python3-pip \
    python3-virtualenv \
    podman-compose \
    papirus-icon-theme \
    rsms-inter-fonts \
    jetbrains-mono-fonts-all \
    plymouth-plugin-script \
    python3-pyside6 \
    whisper-cpp \
    espeak-ng

# Visual Studio Code from Microsoft's official repository
rpm --import https://packages.microsoft.com/keys/microsoft.asc
cat > /etc/yum.repos.d/vscode.repo <<'REPO'
[code]
name=Visual Studio Code
baseurl=https://packages.microsoft.com/yumrepos/vscode
enabled=1
gpgcheck=1
gpgkey=https://packages.microsoft.com/keys/microsoft.asc
REPO
dnf5 install -y code
# Leave the repo file in place but disabled; updates arrive with new CR8OS images
sed -i 's/^enabled=1/enabled=0/' /etc/yum.repos.d/vscode.repo

### 3. CR8OS identity in os-release (keeps ID=fedora so Fedora tools still work)
OS_RELEASE=/usr/lib/os-release
VERSION_ID_FEDORA="$(. "$OS_RELEASE" && echo "${VERSION_ID}")"
sed -i \
    -e 's/^NAME=.*/NAME="CR8OS"/' \
    -e "s/^PRETTY_NAME=.*/PRETTY_NAME=\"CR8OS 0.1 (Fedora ${VERSION_ID_FEDORA} base)\"/" \
    -e 's/^LOGO=.*/LOGO=cr8os-logo/' \
    -e 's|^HOME_URL=.*|HOME_URL="https://github.com/dennisanil/cr8os"|' \
    -e 's|^BUG_REPORT_URL=.*|BUG_REPORT_URL="https://github.com/dennisanil/cr8os/issues"|' \
    "$OS_RELEASE"
grep -q '^VARIANT=' "$OS_RELEASE" \
    && sed -i 's/^VARIANT=.*/VARIANT="CreightOS"/' "$OS_RELEASE" \
    || echo 'VARIANT="CreightOS"' >> "$OS_RELEASE"
grep -q '^VARIANT_ID=' "$OS_RELEASE" \
    && sed -i 's/^VARIANT_ID=.*/VARIANT_ID=cr8os/' "$OS_RELEASE" \
    || echo 'VARIANT_ID=cr8os' >> "$OS_RELEASE"
grep -q '^LOGO=' "$OS_RELEASE" || echo 'LOGO=cr8os-logo' >> "$OS_RELEASE"

### 4. Default wallpaper: point every installed Plasma look-and-feel at CR8OS
for defaults in /usr/share/plasma/look-and-feel/*/contents/defaults; do
    [ -f "$defaults" ] || continue
    if grep -q '^\[Wallpaper\]' "$defaults"; then
        sed -i '/^\[Wallpaper\]/,/^\[/ s/^Image=.*/Image=CR8OS/' "$defaults"
    else
        printf '\n[Wallpaper]\nImage=CR8OS\n' >> "$defaults"
    fi
done

### 5. Boot splash: the CR8OS Plymouth theme, baked into the initramfs
plymouth-set-default-theme cr8os
KERNEL_VERSION="$(rpm -q --queryformat='%{EVR}.%{ARCH}' kernel-core | head -n 1)"
dracut --no-hostonly --kver "$KERNEL_VERSION" --reproducible --zstd -v --add ostree \
    -f "/usr/lib/modules/${KERNEL_VERSION}/initramfs.img"
chmod 0600 "/usr/lib/modules/${KERNEL_VERSION}/initramfs.img"

### 6. Login screen: CR8OS wallpaper on the SDDM Breeze theme (if SDDM is used)
if [ -d /usr/share/sddm/themes/breeze ]; then
    cat > /usr/share/sddm/themes/breeze/theme.conf.user <<'SDDM'
[General]
background=/usr/share/wallpapers/CR8OS/contents/images/3840x2160.svg
type=image
SDDM
fi

### 7. Services
systemctl enable podman.socket

### 8. Make the cr8 command executable
chmod 0755 /usr/bin/cr8 /usr/bin/dennis /usr/libexec/cr8/assistant.py /usr/libexec/cr8/dennis_app.py
