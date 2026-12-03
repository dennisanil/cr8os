# CR8OS (CreightOS)

**Built to Cr8.** CR8OS is a free, open-source desktop operating system for IT engineers, scientists and AI developers. It works like Windows or macOS for everyday tasks and comes ready for technical work out of the box.

CR8OS is built on [Fedora Kinoite](https://fedoraproject.org/atomic-desktops/kinoite/) (KDE Plasma) through [Universal Blue](https://universal-blue.org/) and [bootc](https://github.com/bootc-dev/bootc). Each update is a complete system image, so if an update ever breaks something you reboot into the previous version.

> Status: **0.1 prototype.** Expect rough edges.

## What's in 0.1

| Area | Included |
| --- | --- |
| Desktop | KDE Plasma with the CR8OS look: own colour scheme (Cr8 Blue accent), centred floating dock, Papirus icons, Inter and JetBrains Mono fonts, CR8OS boot splash, login splash, wallpaper and Konsole theme |
| Developer tools | VS Code, Git, Git LFS, GitHub CLI, GCC, Make, CMake, Neovim, tmux |
| Python and science | Python 3 with pip and virtualenv |
| Containers | Podman, podman-compose, Distrobox |
| Monitoring | btop, htop, nvtop, fastfetch |
| Everyday apps | Firefox and the Flatpak app store (Discover) from the Kinoite base |
| `cr8` command | `cr8 info`, `cr8 status`, `cr8 update`, `cr8 rollback`, `cr8 devbox` |
| Dennis (assistant) | Chat window on **Meta+Space** and in the dock, installs apps for you, voice, local or cloud AI. Also `cr8 ask`, `cr8 chat`, `cr8 doctor` |

Coming next: one-click AI stacks, Lab Mode and project workspaces. See the [CR8OS Vision](https://claude.ai/artifact/YLBWw3kEeE59PLPkvdVJEF).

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

## Dennis, the CR8OS assistant

Dennis is the built-in AI assistant. Press **Meta+Space** anywhere (or click Dennis in the dock) to open the chat window; press it again to hide it.

- **Knows your PC.** Each chat starts from a snapshot of your CR8OS state (version, updates, disk, memory, failed services, recent errors).
- **Does things, with your OK.** Ask it to install an app and it finds it on Flathub and shows an **Install** button. For services with no Linux app (Claude, ChatGPT and so on) it can add the website to your launcher. Commands in answers have **Copy** and **Run in Konsole** buttons, and nothing runs without your click.
- **Voice.** Click the microphone to talk and the speaker to hear answers. Speech recognition (whisper.cpp) and the voice (Piper) run offline.
- **Local or cloud.** By default it runs on your PC through [Ollama](https://ollama.com), private and free. You can switch a chat to Claude (Anthropic) or OpenAI with your own API key; the window always shows which one is answering.
- **History.** Past chats are listed in the sidebar and stored in `~/.local/share/cr8/dennis/`.

```bash
cr8 ai setup                          # one time: starts the local AI engine and downloads qwen2.5:3b (~2 GB)
cr8 ai voice                          # one time: offline speech (~200 MB)
cr8 ai cloud                          # one time: Anthropic and OpenAI connectors; then add a key in Dennis → Settings
dennis                                # open the window (same as Meta+Space)
cr8 ask "why is my disk almost full?" # ask in the terminal
cr8 chat                              # chat in the terminal
cr8 doctor                            # health check (also: "CR8 Doctor" in the app menu)
cr8 ai model llama3.2:3b              # switch the local model
```

Cloud models need an **API key** from [console.anthropic.com](https://console.anthropic.com) or [platform.openai.com](https://platform.openai.com). API use is billed per request and is separate from a Claude Pro or ChatGPT Plus subscription. Keys are stored only on your PC (`~/.config/cr8/cloud-keys.json`, readable only by you).

The default local model runs on a 6-core CPU with 16 GB RAM. Larger models work on machines with more memory or a supported GPU.

## How the repo is organised

| Path | Purpose |
| --- | --- |
| `Containerfile` | The image recipe: base image plus the build script |
| `build_files/build.sh` | Installs packages and applies CR8OS branding |
| `system_files/` | Files copied into the OS as-is (logo, wallpaper, KDE defaults, `cr8`, the assistant) |
| `disk_config/` | Settings for the installer ISO and VM disk images |
| `.github/workflows/build.yml` | Builds and publishes the image to `ghcr.io/dennisanil/cr8os` on every push to `main` and daily |
| `.github/workflows/build-disk.yml` | Builds the installer ISO and a VM disk on demand |
| `Justfile` | Local build commands (`just build`, `just build-iso`, `just run-vm`) |

## Maintainer setup (one time)

1. **Make the image public:** after the first successful build, open your GitHub profile → **Packages → cr8os → Package settings → Change visibility → Public**. The installer ISO downloads the image from there.
2. **Optional, image signing:** run `COSIGN_PASSWORD="" cosign generate-key-pair`, commit only `cosign.pub`, and add the contents of `cosign.key` as a repository secret named `SIGNING_SECRET`. Builds skip signing until the secret exists. Never commit `cosign.key`.

## Credits and licence

Built from the [Universal Blue image template](https://github.com/ublue-os/image-template). Licensed under the [Apache License 2.0](LICENSE).
