#!/usr/bin/env python3
"""Phantom FS entry point.

Phase 1: mount an in-RAM filesystem.
Phase 2: ``--secure`` activates the anti-forensic guard.
Phase 5: ``--persistent`` restores the filesystem from encrypted carrier images
         on mount and persists it back on unmount.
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
    p.add_argument("--debug", action="store_true", help="FUSE debug logging")
    p.add_argument("--allow-other", action="store_true",
                   help="allow other users to access the mount")
    p.add_argument("--secure", action="store_true",
                   help="[Phase 2] enable anti-forensic memory protections")
    p.add_argument("--persistent", action="store_true",
                   help="[Phase 5] persist via encrypted steganographic carriers")
    p.add_argument("--carrier-dir", default="./carrier_pool",
                   help="[Phase 5] directory of carrier images")
    p.add_argument("--passphrase", default=None,
                   help="[Phase 3/5] passphrase for encryption + persistence")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    if not os.path.isdir(args.mountpoint):
        print(f"[phantom] mountpoint '{args.mountpoint}' is not a directory",
              file=sys.stderr)
        return 1

    from fuse import FUSE
    from phantom.memory_engine import MemoryEngine
    from phantom.fuse_ops import PhantomOperations
    from phantom.antiforensic import AntiForensicGuard

    if args.secure:
        guard = AntiForensicGuard(enabled=True, verbose=True)
        guard.harden()
        engine = MemoryEngine(guard=guard)
        guard.install_panic_handler(engine.wipe_all)
        print("[phantom] anti-forensic guard ENABLED "
              "(mlock, no core dumps, secure wipe, SIGUSR1 panic)")
        print(f"[phantom] emergency wipe:  kill -USR1 {os.getpid()}")
    else:
        engine = MemoryEngine()

    on_destroy = None
    if args.persistent:
        if not args.passphrase:
            print("[phantom] --persistent requires --passphrase", file=sys.stderr)
            return 1
        from phantom import persistence

        carrier_dir = args.carrier_dir
        os.makedirs(carrier_dir, exist_ok=True)

        restored_from = persistence.scan_and_restore(
            engine, carrier_dir, args.passphrase)
        if restored_from:
            print(f"[phantom] restored filesystem from {restored_from}")
        else:
            print("[phantom] no existing snapshot found - starting empty")

        target = persistence.pick_carrier(carrier_dir)
        if target is None:
            print(f"[phantom] no carrier image in {carrier_dir}; add a PNG "
                  "(e.g. python scripts/make_carrier.py) before persisting.",
                  file=sys.stderr)
            return 1

        def on_destroy():
            try:
                persistence.save_snapshot(engine, target, target, args.passphrase)
                print(f"\n[phantom] snapshot persisted to {target}")
            except Exception as exc:                 # noqa: BLE001
                print(f"[phantom] persist failed: {exc}", file=sys.stderr)

        print(f"[phantom] persistent mode: carrier={target}")

    print(f"[phantom] mounting at {args.mountpoint}"
          f"{' (secure)' if args.secure else ''}"
          f"{' (persistent)' if args.persistent else ''}")
    print("[phantom] unmount with:  fusermount -u " + args.mountpoint)
    FUSE(
        PhantomOperations(engine, on_destroy=on_destroy),
        args.mountpoint,
        foreground=True,
        allow_other=args.allow_other,
        debug=args.debug,
        nothreads=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
