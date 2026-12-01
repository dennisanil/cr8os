# CR8OS (CreightOS) image recipe
#
# CR8OS is built as a bootc image on top of Universal Blue's Fedora Kinoite
# (KDE Plasma) image. Every update is a whole new image, so a broken update
# can be rolled back by rebooting into the previous one.

# Build-time context: scripts and files that are copied in, not shipped as-is
FROM scratch AS ctx
COPY build_files /
COPY system_files /system_files

# Base image: Fedora Kinoite (KDE Plasma) with Universal Blue's codecs and fixes
FROM ghcr.io/ublue-os/kinoite-main:latest

# All CR8OS changes live in build_files/build.sh
RUN --mount=type=bind,from=ctx,source=/,target=/ctx \
    --mount=type=cache,dst=/var/cache \
    --mount=type=cache,dst=/var/log \
    --mount=type=tmpfs,dst=/tmp \
    /ctx/build.sh

# Check the finished image is a valid bootc image
RUN bootc container lint
