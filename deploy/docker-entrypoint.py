#!/usr/bin/env python3
"""Container entrypoint: fix data-volume ownership, drop root, exec the server.

Images up to v0.9.4 ran as root, so an existing ``panelcraft_data`` volume holds
root-owned files. When started as root this hands /data to the unprivileged
``panelcraft`` user (only if needed) and then drops privileges before exec'ing the
command. When the container is already started as a non-root user (``--user``,
Kubernetes ``runAsUser``), it execs the command directly.
"""

from __future__ import annotations

import os
import pwd
import sys

APP_USER = os.environ.get("PANELCRAFT_RUN_AS", "panelcraft")
DATA_DIR = os.environ.get("PANELCRAFT_DATA_DIR", "/data")


def _chown_tree(path: str, uid: int, gid: int) -> None:
    for root, dirs, files in os.walk(path):
        for name in dirs + files:
            try:
                os.lchown(os.path.join(root, name), uid, gid)
            except OSError:
                pass
    os.lchown(path, uid, gid)


def main() -> None:
    cmd = sys.argv[1:] or ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
    if os.geteuid() == 0:
        user = pwd.getpwnam(APP_USER)
        os.makedirs(DATA_DIR, exist_ok=True)
        st = os.stat(DATA_DIR)
        if (st.st_uid, st.st_gid) != (user.pw_uid, user.pw_gid):
            print(f"entrypoint: giving {DATA_DIR} to {APP_USER} ({user.pw_uid}:{user.pw_gid})", flush=True)
            _chown_tree(DATA_DIR, user.pw_uid, user.pw_gid)
        os.setgroups([])
        os.setgid(user.pw_gid)
        os.setuid(user.pw_uid)
        os.environ["HOME"] = user.pw_dir
        os.environ["USER"] = APP_USER
    os.execvp(cmd[0], cmd)


if __name__ == "__main__":
    main()
