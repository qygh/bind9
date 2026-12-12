<!--
SPDX-FileCopyrightText: 2026 BIND 9 WSL 1 fork contributors
SPDX-License-Identifier: MPL-2.0
-->
# Maintaining `dig` on WSL 1

## Start here

The `wsl1-dig` branch of [`qygh/bind9`](https://github.com/qygh/bind9) is based
on ISC's `v9.20.31` tag. The compatibility change is commit
[`efddc90`](https://github.com/qygh/bind9/commit/efddc90a5f5a4cb8bc98d5c1f6f4153ed3620d6c).
The build and system installation were verified on x86-64 Ubuntu 22.04 on
WSL 1. Use this branch when continuing work on the patch.

## Install from the GitHub release

The prebuilt archive targets x86-64 (`amd64`) Ubuntu 22.04 on WSL 1. Run
`dpkg --print-architecture` in Ubuntu to check the architecture. Download
the binary archive and `SHA256SUMS` from the
[v9.20.31-wsl1.1 release](https://github.com/qygh/bind9/releases/tag/v9.20.31-wsl1.1).
From an empty directory in Ubuntu, you can download, verify, and run it with
these commands.

```sh
release=v9.20.31-wsl1.1
archive=dig-wsl1-9.20.31-wsl1.1-ubuntu22.04-amd64.tar.xz
downloads="https://github.com/qygh/bind9/releases/download/$release"
curl -fLO "$downloads/$archive" &&
    curl -fLO "$downloads/SHA256SUMS" &&
    sha256sum --check --ignore-missing SHA256SUMS &&
    tar -xJf "$archive" &&
    ./dig-wsl1/dig +tcp g.co
```

Keep `dig` beside the included `lib/` directory. The archive uses Ubuntu's
`libc6`, `libuv1`, `libssl3`, `libnghttp2-14`, `libidn2-0`, and `libunistring2`
runtime packages. Install any missing runtime packages with `apt`.

For a per-user install, copy the extracted directory to a versioned location
and create a command named `dig-wsl1`. The following commands are for a first
install at those paths.

```sh
install_dir="$HOME/.local/lib/dig-wsl1/v9.20.31-wsl1.1"
mkdir -p "$HOME/.local/lib/dig-wsl1" "$HOME/.local/bin" &&
    mkdir "$install_dir" &&
    cp -a dig-wsl1/. "$install_dir/" &&
    ln -s "$install_dir/dig" "$HOME/.local/bin/dig-wsl1" &&
    "$HOME/.local/bin/dig-wsl1" +tcp g.co
```

If you want the replacement at `/usr/bin/dig`, use the extracted `dig-wsl1/`
as the staged directory in [Replace and restore Ubuntu's dig](#replace-and-restore-ubuntus-dig).
The archive also includes the loopback check. With `python3` installed, run
`python3 dig-wsl1/tests/check-wsl1-dig.py ./dig-wsl1/dig` after extraction.

## Check out the fork

```sh
git clone --branch wsl1-dig https://github.com/qygh/bind9.git
cd bind9
```

## Compatibility specification

Affected BIND builds abort while opening a TCP socket for `dig +tcp`.
WSL 1 can reject `TCP_USER_TIMEOUT` with `ENOPROTOOPT` even when the option is
declared in the Linux headers. The abort occurs before `connect()`, so changing
resolvers cannot address this failure. [Microsoft WSL issue #3873](https://github.com/microsoft/WSL/issues/3873)

In the affected Ubuntu BIND 9.18 build, the timeout call was active. In
upstream BIND 9.20.31, the helper had moved to `socket.c` while the timeout
macros remained in `netmgr.c`. The files compile separately, so the helper
compiled without the `setsockopt()` call. This fork moves those definitions
beside the [socket helper](../lib/isc/netmgr/socket.c) to restore the timeout
on platforms that support it.

- When the kernel accepts the option, BIND keeps the configured 120-second
  socket timeout. When the option is unavailable at runtime (`ENOPROTOOPT`),
  the socket setup proceeds with the kernel default and BIND's existing libuv
  connect timer. Other `setsockopt()` errors retain their existing handling.
- Forced TCP queries and retries after truncated UDP answers must both work.
  UDP queries must still work, and an unreachable TCP endpoint must produce
  the normal query failure.

## Build from the Git checkout

On Ubuntu 22.04, install `build-essential`, `autoconf`, `automake`, `libtool`,
`perl`, `pkg-config`, `libcap-dev`, `libuv1-dev`, `libssl-dev`, `liburcu-dev`,
`libnghttp2-dev`, and `libidn2-dev`. Install `patchelf` if you want the portable
layout described below. The following configure options match the tested
client build.

```sh
autoreconf -fi
./configure --prefix=/opt/dig-wsl1 --disable-geoip --without-lmdb \
    --without-libxml2 --with-libidn2
make -C lib -j4
make -C bin/dig -j4
bin/dig/dig -v
```

To build with ISC's generated `configure` instead, extract the matching
[release tarball](https://downloads.isc.org/isc/bind9/9.20.31/bind-9.20.31.tar.xz).
From the Git checkout, run `git format-patch -1 --stdout efddc90` and apply the
resulting patch to the extracted source with `git apply`. Run the same build
commands from the extracted directory, starting at `./configure`.

## Verify on WSL 1

In PowerShell, `wsl --list --verbose` should identify the test distro as
version `1`. In Ubuntu, run the loopback regression check against either the
build-tree executable or an installed copy. The check uses a synthetic DNS
answer and needs neither an Internet connection nor privileged ports.

```sh
python3 util/check-wsl1-dig.py bin/dig/dig
bin/dig/dig +tcp g.co
```

The public lookup should report `NOERROR` and `(TCP)` when the configured
resolver is reachable. To confirm the compatibility path on an affected
WSL 1 build, run this command locally with `strace` installed.

```sh
strace -f -e trace=setsockopt,connect bin/dig/dig -r +tcp g.co
```

Check that `connect()` follows `TCP_USER_TIMEOUT` returning `ENOPROTOOPT`.
Keep the trace local. Repeat the regression check against `/usr/bin/dig`
after a system installation. The release passed these checks on WSL 1. The
path where native Linux accepts the restored socket option remains untested.
When updating the upstream base, check both paths.

## Stage a standalone executable

The build-tree `bin/dig/dig` is a libtool launcher. For a relocatable install,
stage `bin/dig/.libs/dig` as `dig` beside a `lib/` directory containing the four
BIND shared libraries. Keep the SONAME filenames and set each library's
runpath to its own directory. The commands below assume the Ubuntu runtime
packages are installed, including `liburcu8`.

```sh
stage=$(mktemp -d)
mkdir -p "$stage/lib"
install -m 0755 bin/dig/.libs/dig "$stage/dig"
for name in isc dns isccfg ns; do
    library="lib${name}-9.20.31.so"
    install -m 0644 "lib/$name/.libs/$library" "$stage/lib/$library"
    patchelf --set-rpath '$ORIGIN' "$stage/lib/$library"
done
patchelf --set-rpath '$ORIGIN/lib' "$stage/dig"
ldd "$stage/dig"
python3 util/check-wsl1-dig.py "$stage/dig"
```

The executable uses the distro's glibc, libuv, OpenSSL, nghttp2, IDN2 and
Userspace RCU runtimes. A portable distribution can bundle the three
`liburcu*.so.8` files from Jammy's `liburcu8` alongside the BIND libraries.
Set their runpaths to `$ORIGIN`, preserve the corresponding source and
license notices, and verify a fresh extraction with `LD_LIBRARY_PATH` unset.

## Replace and restore Ubuntu's `dig`

Run the checks above before touching the system executable. The replacement
layout uses a root-owned `/usr/local/lib/dig-wsl1/` for the staged executable
and libraries. `/usr/bin/dig` is a symlink to the staged executable.

For a first install, check that `dpkg-query -S /usr/bin/dig` identifies
`bind9-dnsutils`, `dpkg-divert --list /usr/bin/dig` is empty, and
`/usr/bin/dig.distrib` and `/usr/local/lib/dig-wsl1/` are unused. Install the
staged `dig` and `lib/` files under `/usr/local/lib/dig-wsl1/` as root and
run the regression check against that path. Copy the original binary with
metadata to a versioned backup under `/usr/local/lib/dig-wsl1/backup/` and
confirm it matches with `cmp`. Then activate the package diversion and link.

```sh
sudo dpkg-divert --local --add --rename --divert /usr/bin/dig.distrib /usr/bin/dig &&
    sudo ln -s /usr/local/lib/dig-wsl1/dig /usr/bin/dig
```

The package manager updates `/usr/bin/dig.distrib` while the diversion is
active. The independent backup preserves the exact binary that was replaced.
For updates to the fork build, stage and verify the new executable and
libraries together before switching to them. Reuse the existing diversion.

To restore the current Ubuntu-packaged copy, first check that `/usr/bin/dig`
is the symlink created above. Then remove the symlink and undo the diversion.

```sh
sudo unlink /usr/bin/dig &&
    sudo dpkg-divert --local --rename --remove --divert /usr/bin/dig.distrib /usr/bin/dig
/usr/bin/dig -v
```

If the symlink was never created, undo the diversion directly after verifying
that `/usr/bin/dig` is absent. Leave the independent backup available.
