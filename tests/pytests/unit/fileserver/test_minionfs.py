"""
Tests for minionfs path-traversal fixes.

Covers:
- Double-slash path escaping via os.path.join absolute-path behaviour
- Absolute pushed_file component rejection
- valid_id enforcement on minion names
"""

import os

import pytest

import salt.fileserver.minionfs as minionfs
import salt.utils.files
import salt.utils.verify
from tests.support.mock import patch


@pytest.fixture
def base_opts(tmp_path):
    cachedir = str(tmp_path / "cache")
    return {
        "cachedir": cachedir,
        "fileserver_backend": ["minionfs"],
        "minionfs_mountpoint": "",
        "minionfs_env": "base",
        "minionfs_whitelist": [],
        "minionfs_blacklist": [],
        "fileserver_followsymlinks": True,
        "file_ignore_regex": [],
        "file_ignore_glob": [],
        "pki_dir": str(tmp_path / "pki"),
    }


@pytest.fixture
def configure_loader_modules(base_opts):
    return {minionfs: {"__opts__": base_opts}}


@pytest.fixture(autouse=True)
def setup_minionfs(configure_loader_modules):
    with patch.dict(minionfs.__opts__, configure_loader_modules[minionfs]["__opts__"]):
        yield


def _exposed_minion(minion):
    """Helper: treat every minion as exposed."""
    return True


def _valid_id(opts, id_):
    return salt.utils.verify.valid_id(opts, id_)


# ---------------------------------------------------------------------------
# Path traversal / injection guards (CVE-2026-41868)
# ---------------------------------------------------------------------------


def test_double_slash_path_is_blocked(base_opts, tmp_path):
    """
    A path containing // must be rejected before find_file is reached
    (caught by the fileserver __init__ check), and if it somehow reaches
    minionfs, the absolute-path guard must stop it.

    Simulates: salt://minionfs/minion1//etc/passwd
    """
    # After mountpoint stripping the path becomes: minion1//etc/passwd
    # split(os.sep, 1) on POSIX gives minion='minion1', pushed_file='/etc/passwd'
    # pushed_file is absolute -> must be blocked.
    with patch.dict(minionfs.__opts__, base_opts), patch(
        "salt.fileserver.minionfs._is_exposed", return_value=True
    ), patch("salt.utils.verify.valid_id", return_value=True):
        fnd = minionfs.find_file(
            "minion1" + os.sep + os.sep + "etc" + os.sep + "passwd"
        )
    assert fnd["path"] == "", "Absolute pushed_file must be blocked"


def test_path_traversal_via_dotdot_blocked(base_opts, tmp_path):
    """
    A path with ../ must not escape the minion cache root.
    """
    # Create a sentinel file outside the cache
    outside = tmp_path / "secret.txt"
    outside.write_text("sensitive")

    with patch.dict(minionfs.__opts__, base_opts), patch(
        "salt.fileserver.minionfs._is_exposed", return_value=True
    ), patch("salt.utils.verify.valid_id", return_value=True):
        fnd = minionfs.find_file(
            "minion1" + os.sep + ".." + os.sep + ".." + os.sep + "secret.txt"
        )
    assert fnd["path"] == "", "../ traversal must be blocked"


def test_valid_minion_file_is_found(base_opts, tmp_path):
    """A legitimate file pushed by a minion must still be served."""
    minion_files_dir = os.path.join(
        base_opts["cachedir"], "minions", "minion1", "files"
    )
    os.makedirs(minion_files_dir, exist_ok=True)
    legit = os.path.join(minion_files_dir, "hello.txt")
    with salt.utils.files.fopen(legit, "w") as f:
        f.write("hello")

    with patch.dict(minionfs.__opts__, base_opts), patch(
        "salt.fileserver.minionfs._is_exposed", return_value=True
    ), patch("salt.utils.verify.valid_id", return_value=True), patch(
        "salt.fileserver.is_file_ignored", return_value=False
    ):
        fnd = minionfs.find_file("minion1" + os.sep + "hello.txt")
    assert fnd["path"] == legit


def test_invalid_minion_id_blocked(base_opts):
    """A minion ID containing path separators must be blocked by valid_id."""
    with patch.dict(minionfs.__opts__, base_opts), patch(
        "salt.fileserver.minionfs._is_exposed", return_value=True
    ):
        # valid_id rejects IDs with '/' in them
        fnd = minionfs.find_file("../evil" + os.sep + "passwd")
    assert fnd["path"] == ""

