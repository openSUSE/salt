import contextlib
import getpass
import os
import stat

import pytest

import salt.utils.files
import salt.utils.verify
from tests.support.mock import patch


@pytest.mark.skip_on_windows(reason="Not applicable for Windows.")
def test_verify_env_race_condition():
    def _stat(path):
        """
        Helper function for mock_stat, we want to raise errors for specific paths, but not until we get into the proper path.
        Until then, just return plain os.stat_result
        """
        if path in ("/tmp/salt-dir/.file3", "/tmp/salt-dir/.dir3"):
            raise AssertionError("The .file3 and .dir3 paths should never be called!")

        if path in ("/tmp/salt-dir/file1", "/tmp/salt-dir/dir1"):
            raise FileNotFoundError(
                "[Errno 2] No such file or directory: this exception should not be visible"
            )

        # we need to return at least different st_uid in order to trigger chown for these paths
        if path in ("/tmp/salt-dir/file4", "/tmp/salt-dir/dir4"):
            return os.stat_result([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11])

        return os.stat_result([0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])

    def _chown(path, uid, gid):
        if path in ("/tmp/salt-dir/file4", "/tmp/salt-dir/dir4"):
            raise FileNotFoundError(
                "[Errno 2] No such file or directory: this exception should not be visible"
            )

        return

    with patch("os.chown", side_effect=_chown) as mock_chown, patch(
        "os.stat", side_effect=_stat
    ) as mock_stat, patch(
        "salt.utils.verify._get_pwnam", return_value=(None, None, 0, 0)
    ), patch(
        "os.getuid", return_value=0
    ), patch(
        "os.listdir", return_value=["subdir"]
    ), patch(
        "os.path.isdir", return_value=True
    ), patch(
        "salt.utils.path.os_walk",
        return_value=[
            (
                "/tmp/salt-dir",
                ["dir1", "dir2", ".dir3", "dir4"],
                ["file1", "file2", ".file3", "file4"],
            )
        ],
    ):

        # verify this runs without issues, even though FNFE is raised
        salt.utils.verify.verify_env(["/tmp/salt-dir"], "root", skip_extra=True)

        # and verify it got actually called with the valid paths
        mock_stat.assert_any_call("/tmp/salt-dir/file1")
        mock_stat.assert_any_call("/tmp/salt-dir/dir1")

        mock_stat.assert_any_call("/tmp/salt-dir/file4")
        mock_stat.assert_any_call("/tmp/salt-dir/dir4")

        mock_chown.assert_any_call("/tmp/salt-dir/file4", 0, 0)
        mock_chown.assert_any_call("/tmp/salt-dir/dir4", 0, 0)


# ---------------------------------------------------------------------------
# Tests for clean_path symlink-bypass fix (#CVE clean-path-symlink-bypass)
# ---------------------------------------------------------------------------


@pytest.mark.skip_on_windows(reason="Symlink tests require a POSIX filesystem.")
def test_clean_path_symlink_bypass_realpath_true(tmp_path):
    """
    Ensure that a symlink gadget inside the jail cannot escape the root when
    realpath=True (the default).

    Layout:
        jail/sub/dot  ->  .   (symlink pointing to the parent directory)

    An attacker-controlled normalised path  jail/sub/dot/dot/../../secret
    collapses to  jail/sub/secret  after normpath — looks safe.
    But the real OS resolution follows dot -> sub, then ../../ climbs out.
    With the fix, _realpath() is called on the *original* path, not the
    normpath'd one, so the escape is detected before the boundary check.
    """
    jail = tmp_path / "jail"
    sub = jail / "sub"
    sub.mkdir(parents=True)
    dot_link = sub / "dot"
    dot_link.symlink_to(".")  # dot -> sub/

    # Path that normpath folds to jail/sub/secret (inside jail) but the OS
    # actually resolves outside jail via the dot symlink.
    outside = tmp_path / "secret"
    outside.write_text("outside")

    escaped_path = str(sub / "dot" / "dot" / ".." / ".." / "secret")
    result = salt.utils.verify.clean_path(str(jail), escaped_path, subdir=True)
    assert result == "", "Symlink gadget must not escape the jail with realpath=True"


@pytest.mark.skip_on_windows(reason="Symlink tests require a POSIX filesystem.")
def test_clean_path_non_normalised_rejected_when_realpath_false(tmp_path):
    """
    When realpath=False, any path that is not already normalised must be
    rejected to prevent the normpath-before-check bypass.
    """
    jail = tmp_path / "jail"
    jail.mkdir()
    non_normal = str(jail / "sub" / ".." / "target")
    result = salt.utils.verify.clean_path(
        str(jail), non_normal, subdir=True, realpath=False
    )
    assert result == "", "Non-normalised path must be rejected when realpath=False"


def test_clean_path_legitimate_subpath_still_passes(tmp_path):
    """Regression: a normal path inside the root must still be accepted."""
    root = tmp_path / "root"
    child = root / "child" / "file.txt"
    child.parent.mkdir(parents=True)
    child.write_text("data")
    result = salt.utils.verify.clean_path(str(root), str(child), subdir=True)
    assert result == str(child)


def test_clean_path_traversal_rejected(tmp_path):
    """A plain ../escape path must be rejected."""
    root = tmp_path / "root"
    root.mkdir()
    escape = str(tmp_path / "escape")
    result = salt.utils.verify.clean_path(str(root), escape, subdir=True)
    assert result == ""


# Tests for token_dir 0o700 enforcement (#CVE token-dir-permissions)
# ---------------------------------------------------------------------------


@pytest.mark.skip_on_windows(reason="POSIX permission model only.")
def test_verify_env_creates_token_dir_with_0700(tmp_path):
    """
    When token_dir is passed to verify_env, the directory must be created
    and/or chmod'd to exactly 0o700 so that local users cannot list the
    directory and harvest eauth bearer tokens.
    """
    token_dir = tmp_path / "tokens"
    token_dir.mkdir(mode=0o755)  # start with world-readable (the old behaviour)

    salt.utils.verify.verify_env(
        [str(token_dir)],
        getpass.getuser(),
        skip_extra=True,
        token_dir=str(token_dir),
    )

    actual_mode = oct(stat.S_IMODE(os.stat(str(token_dir)).st_mode))
    assert actual_mode == oct(0o700), f"token_dir must be 0o700, got {actual_mode}"


@pytest.mark.skip_on_windows(reason="POSIX permission model only.")
def test_verify_env_does_not_chmod_unrelated_dir_to_0700(tmp_path):
    """
    verify_env must only enforce 0o700 on token_dir, not on every directory
    in the list.
    """
    cachedir = tmp_path / "cache"
    cachedir.mkdir(mode=0o755)
    token_dir = tmp_path / "tokens"
    token_dir.mkdir(mode=0o755)

    salt.utils.verify.verify_env(
        [str(cachedir), str(token_dir)],
        getpass.getuser(),
        skip_extra=True,
        token_dir=str(token_dir),
    )

    cache_mode = oct(stat.S_IMODE(os.stat(str(cachedir)).st_mode))
    assert cache_mode != oct(
        0o700
    ), f"cachedir should not be chmod'd to 0o700, got {cache_mode}"


@pytest.mark.skip_on_windows(reason="POSIX permission model only.")
def test_verify_env_without_token_dir_arg_leaves_dir_unchanged(tmp_path):
    """
    When token_dir is not passed (backwards-compatible default), no extra
    permission enforcement should occur.
    """
    d = tmp_path / "tokens"
    d.mkdir(mode=0o755)

    salt.utils.verify.verify_env(
        [str(d)],
        getpass.getuser(),
        skip_extra=True,
    )

    actual_mode = oct(stat.S_IMODE(os.stat(str(d)).st_mode))
    assert actual_mode != oct(
        0o700
    ), "Without token_dir arg, directory should not be forced to 0o700"


@pytest.mark.skip_on_windows(reason="POSIX permission model only.")
def test_verify_env_creates_token_dir_with_0700_from_creation(tmp_path):
    """
    A token_dir that does not yet exist must be created directly at 0o700,
    not created loose and chmod'd afterward.
    """
    token_dir = tmp_path / "tokens"

    salt.utils.verify.verify_env(
        [str(token_dir)],
        getpass.getuser(),
        skip_extra=True,
        token_dir=str(token_dir),
    )

    actual_mode = oct(stat.S_IMODE(os.stat(str(token_dir)).st_mode))
    assert actual_mode == oct(0o700), f"token_dir must be 0o700, got {actual_mode}"


@pytest.mark.skip_on_windows(reason="POSIX permission model only.")
def test_verify_env_creates_token_dir_using_tight_umask(tmp_path):
    """
    verify_env must create a non-existent token_dir under umask 0o077 (not
    the generic 0o022 used for other directories), so it is never
    transiently world- or group-readable between creation and the
    retroactive chmod. Asserting the final mode alone (as the tests above
    do) can't distinguish "created tight" from "created loose, then
    chmod'd" - this test inspects the umask actually used at creation.
    """
    token_dir = tmp_path / "tokens"
    other_dir = tmp_path / "cache"

    captured_umasks = []
    real_set_umask = salt.utils.files.set_umask

    @contextlib.contextmanager
    def _spy_set_umask(mask):
        captured_umasks.append(mask)
        with real_set_umask(mask):
            yield

    with patch("salt.utils.files.set_umask", side_effect=_spy_set_umask):
        salt.utils.verify.verify_env(
            [str(other_dir), str(token_dir)],
            getpass.getuser(),
            skip_extra=True,
            token_dir=str(token_dir),
        )

    assert captured_umasks == [0o022, 0o077], (
        "token_dir must be created under umask 0o077 while other "
        f"directories keep 0o022, got {captured_umasks}"
    )
