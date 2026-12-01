# CR8OS (CreightOS)

**Built to Cr8.** CR8OS is a free, open-source desktop operating system for IT engineers, scientists and AI developers. It works like Windows or macOS for everyday tasks and comes ready for technical work out of the box.

CR8OS is built on [Fedora Kinoite](https://fedoraproject.org/atomic-desktops/kinoite/) (KDE Plasma) through [Universal Blue](https://universal-blue.org/) and [bootc](https://github.com/bootc-dev/bootc). Each update is a complete system image, so if an update ever breaks something you reboot into the previous version.

> Status: **0.1 prototype.** Expect rough edges.

## What's in 0.1

| Area | Included |
| --- | --- |
| Desktop | KDE Plasma, dark theme, Cr8 Blue accent, CR8OS wallpaper and logo |
| Developer tools | VS Code, Git, Git LFS, GitHub CLI, GCC, Make, CMake, Neovim, tmux |
| Python and science | Python 3 with pip and virtualenv |
| Containers | Podman, podman-compose, Distrobox |
| Monitoring | btop, htop, nvtop, fastfetch |
| Everyday apps | Firefox and the Flatpak app store (Discover) from the Kinoite base |
| `cr8` command | `cr8 info`, `cr8 status`, `cr8 update`, `cr8 rollback`, `cr8 devbox` |

Coming next: the CR8 Assistant (a local AI that knows your system), one-click AI stacks, Lab Mode and project workspaces. See the [CR8OS Vision](https://claude.ai/artifact/YLBWw3kEeE59PLPkvdVJEF).

## Try it in a virtual machine

1. **Enable virtualization** in your PC's BIOS (on AMD boards this is called **SVM Mode**).
2. Install [VirtualBox](https://www.virtualbox.org/) (or use Hyper-V on Windows 11 Pro).
3. In this repo, open **Actions → Build disk images → Run workflow** (platform `amd64`). When it finishes, download the `anaconda-iso` artifact and unzip it.
4. Create a VM with **EFI enabled**, 4+ CPU cores, 8 GB RAM and a 64 GB disk, attach the ISO and install.

## Switch an existing Fedora Atomic system to CR8OS

```bash
sudo bootc switch ghcr.io/dennisanil/cr8os:latest
systemctl reboot
```

## Using the `cr8` command

```text
cr8 info       Show system information
cr8 status     Show the current, staged and rollback system images
cr8 update     Download the newest CR8OS image (applied on next reboot)
cr8 rollback   Go back to the previous image on next reboot
cr8 devbox     Create or enter a Fedora development container
```

## How the repo is organised

| Path | Purpose |
| --- | --- |
| `Containerfile` | The image recipe: base image plus the build script |
| `build_files/build.sh` | Installs packages and applies CR8OS branding |
| `system_files/` | Files copied into the OS as-is (logo, wallpaper, KDE defaults, `cr8`) |
| `disk_config/` | Settings for the installer ISO and VM disk images |
| `.github/workflows/build.yml` | Builds and publishes the image to `ghcr.io/dennisanil/cr8os` on every push to `main` and daily |
| `.github/workflows/build-disk.yml` | Builds the installer ISO and a VM disk on demand |
| `Justfile` | Local build commands (`just build`, `just build-iso`, `just run-vm`) |

## Maintainer setup (one time)

1. **Make the image public:** after the first successful build, open your GitHub profile → **Packages → cr8os → Package settings → Change visibility → Public**. The installer ISO downloads the image from there.
2. **Optional, image signing:** run `COSIGN_PASSWORD="" cosign generate-key-pair`, commit only `cosign.pub`, and add the contents of `cosign.key` as a repository secret named `SIGNING_SECRET`. Builds skip signing until the secret exists. Never commit `cosign.key`.

## Credits and licence

Built from the [Universal Blue image template](https://github.com/ublue-os/image-template). Licensed under the [Apache License 2.0](LICENSE).
