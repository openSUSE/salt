import pytest

import salt.fileclient
from salt.exceptions import CommandExecutionError
from tests.support.mock import patch


class MockReqChannel:
    def factory(self, opts):
        return self

    def close(self):
        return True

    def send(self, load):
        return self


def test_fileclient_context_manager_closes(temp_salt_minion, temp_salt_master):
    """
    ensure fileclient channel closes
    when used with a context manager
    """
    opts = temp_salt_minion.config.copy()
    opts.update(
        {
            "id": "root",
            "transport": "zeromq",
            "auth_tries": 1,
            "auth_timeout": 5,
            "master_ip": "127.0.0.1",
            "master_port": temp_salt_master.config["ret_port"],
            "master_uri": "tcp://127.0.0.1:{}".format(
                temp_salt_master.config["ret_port"]
            ),
        }
    )
    master_uri = "tcp://{master_ip}:{master_port}".format(
        master_ip="localhost", master_port=opts["master_port"]
    )
    mock_reqchannel = MockReqChannel()
    patch_reqchannel = patch.object(
        salt.channel.client, "ReqChannel", return_value=mock_reqchannel
    )
    with patch_reqchannel:
        with salt.fileclient.get_file_client(opts) as client:
            client.master_opts()
            assert not client._closing

        assert client._closing
        assert client.channel.close.called


@pytest.mark.skip_on_windows(reason="POSIX symlinks only.")
def test_cache_loc_rejects_symlink_escape(tmp_path):
    """
    salt.utils.path.join()'s traversal guard only strips literal '..'
    sequences; it cannot detect a symlink placed inside the cache root that
    points outside of it. _cache_loc must reject that case via clean_path's
    realpath-based containment check instead.
    """
    cachedir = tmp_path / "cachedir"
    escape_target = tmp_path / "outside"
    escape_target.mkdir()
    base_dir = cachedir / "files" / "base"
    base_dir.mkdir(parents=True)
    (base_dir / "evil").symlink_to(escape_target, target_is_directory=True)

    client_opts_ = {"extension_modules": "", "cachedir": str(cachedir)}
    with pytest.raises(CommandExecutionError):
        with salt.fileclient.Client(client_opts_)._cache_loc("evil/pwn"):
            pass


def test_cache_loc_accepts_normal_path(tmp_path):
    """A normal path with no symlink involved is unaffected by the new check."""
    cachedir = tmp_path / "cachedir"
    client_opts_ = {"extension_modules": "", "cachedir": str(cachedir)}
    with salt.fileclient.Client(client_opts_)._cache_loc("testfile") as dest:
        assert dest == str(cachedir / "files" / "base" / "testfile")
