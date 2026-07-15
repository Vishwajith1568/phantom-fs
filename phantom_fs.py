#!/usr/bin/env python3
"""Phantom FS entry point.

Phase 1: mount an in-RAM filesystem. Later phases wire in anti-forensic
hardening (--secure), encryption + steganographic persistence (--persistent),
so the CLI already reserves those flags even though they are inert for now.

Example
-------
    mkdir -p /tmp/phantom
    python3 phantom_fs.py /tmp/phantom
    echo hello > /tmp/phantom/test.txt
    cat /tmp/phantom/test.txt          # -> hello
    fusermount -u /tmp/phantom         # everything vanishes
"""

import argparse
import os
import sys


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        prog="phantom_fs",
        description="Phantom FS - an in-memory, anti-forensic FUSE filesystem.",
    )
    p.add_argument("mountpoint", help="directory to mount the filesystem on")
    p.add_argument("--foreground", "-f", action="store_true",
                   help="run in the foreground (do not daemonize)")
    p.add_argument("--debug", action="store_true",
                   help="enable FUSE debug logging")
    p.add_argument("--allow-other", action="store_true",
                   help="allow other users to access the mount")

    # Reserved for later phases (accepted but inert in Phase 1).
    p.add_argument("--secure", action="store_true",
                   help="[Phase 2] enable anti-forensic memory protections")
    p.add_argument("--persistent", action="store_true",
                   help="[Phase 5] persist via encrypted steganographic carriers")
    p.add_argument("--carrier-dir", default="./carrier_pool",
                   help="[Phase 5] directory of carrier images")
    p.add_argument("--passphrase", default=None,
                   help="[Phase 3] passphrase for encryption")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    if args.secure or args.persistent:
        print("[phantom] --secure/--persistent are not active until later "
              "phases; mounting a plain in-RAM filesystem.", file=sys.stderr)

    if not os.path.isdir(args.mountpoint):
        print(f"[phantom] mountpoint '{args.mountpoint}' is not a directory",
              file=sys.stderr)
        return 1

    # Imported here so `parse_args`/`main` stay importable without libfuse
    # (the test suite exercises the engine directly and never mounts).
    from fuse import FUSE
    from phantom.fuse_ops import PhantomOperations

    print(f"[phantom] mounting in-RAM filesystem at {args.mountpoint}")
    print("[phantom] unmount with:  fusermount -u " + args.mountpoint)
    FUSE(
        PhantomOperations(),
        args.mountpoint,
        foreground=True,          # keep the RAM store alive with the process
        allow_other=args.allow_other,
        debug=args.debug,
        nothreads=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
