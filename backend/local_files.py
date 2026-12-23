"""Filesystem operations for the Linux desktop plugin and its source installer."""

import fcntl
import os
import secrets
import stat
from contextlib import contextmanager
from pathlib import Path


def ensure_directory(path: Path, *, private: bool = False) -> None:
    """Refuse redirected or externally writable paths before creating any children."""
    if not path.is_absolute() or ".." in path.parts:
        raise PermissionError(f"Expected an absolute directory: {path}")
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError:
            component.mkdir(mode=0o700, exist_ok=True)
            info = component.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.getuid()):
            raise PermissionError(f"Unsafe directory or symlink: {component}")
        if component == path and private and info.st_uid == os.getuid():
            if stat.S_IMODE(info.st_mode) != 0o700:
                os.chmod(component, 0o700, follow_symlinks=False)
        elif info.st_mode & 0o022 and not (info.st_mode & stat.S_ISVTX and component != path):
            raise PermissionError(f"Directory writable by other users: {component}")
    if info.st_uid != os.getuid():
        raise PermissionError(f"Directory not owned by you: {path}")


def owned_file(path: Path) -> os.stat_result | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
        raise PermissionError(f"Expected a regular file owned by you without other links: {path}")
    return info


@contextmanager
def configuration_lock(directory: Path):
    # The directory inode stays stable across atomic replacements of its children.
    ensure_directory(directory, private=True)
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def revision(path: Path):
    info = owned_file(path)
    if info is None:
        return None
    return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns, info.st_size


def atomic_replace(path: Path, data: bytes, mode: int = 0o600, *, expected=...) -> None:
    """Publish only a complete file, preserving the original on pre-rename failure."""
    ensure_directory(path.parent)
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    tmp = ".tip-" + secrets.token_hex(16)
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fchmod(stream.fileno(), mode)
                os.fsync(stream.fileno())
            current = revision(path)
            if expected is not ... and current != expected:
                raise RuntimeError(f"File changed during update. Retry after saving your edits: {path}")
            os.replace(tmp, path.name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try:
                os.unlink(tmp, dir_fd=directory)
            except FileNotFoundError:
                pass
    finally:
        os.close(directory)
