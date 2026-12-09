import subprocess
import types

import pytest

import salt.client.ssh.shell as shell
from tests.support.mock import MagicMock, patch


@pytest.fixture
def keys(tmp_path):
    pub_key = tmp_path / "ssh" / "testkey.pub"
    priv_key = tmp_path / "ssh" / "testkey"
    return types.SimpleNamespace(pub_key=pub_key, priv_key=priv_key)


@pytest.mark.skip_on_windows(reason="Windows does not support salt-ssh")
@pytest.mark.skip_if_binaries_missing("ssh", "ssh-keygen", check_all=True)
def test_ssh_shell_key_gen(keys):
    """
    Test ssh key_gen
    """
    shell.gen_key(str(keys.priv_key))
    assert keys.priv_key.exists()
    assert keys.pub_key.exists()
    # verify there is not a passphrase set on key
    ret = subprocess.check_output(
        ["ssh-keygen", "-f", str(keys.priv_key), "-y"],
        timeout=30,
    )
    assert ret.decode().startswith("ssh-rsa")


@pytest.mark.skip_on_windows(reason="Windows does not support salt-ssh")
@pytest.mark.skip_if_binaries_missing("ssh", "ssh-keygen", check_all=True)
def test_ssh_shell_exec_cmd(caplog):
    """
    Test executing a command and ensuring the password
    is not in the stdout/stderr logs.
    """
    passwd = "12345"
    opts = {"_ssh_version": (4, 9)}
    host = ""
    _shell = shell.Shell(opts=opts, host=host)
    _shell.passwd = passwd
    with patch.object(_shell, "_split_cmd", return_value=["echo", passwd]):
        ret = _shell.exec_cmd("echo {}".format(passwd))
        assert not any([x for x in ret if passwd in str(x)])
        assert passwd not in caplog.text

    with patch.object(_shell, "_split_cmd", return_value=["ls", passwd]):
        ret = _shell.exec_cmd("ls {}".format(passwd))
        assert not any([x for x in ret if passwd in str(x)])
        assert passwd not in caplog.text


def test_ssh_using_user_with_backslash():
    _shell = shell.Shell(
        opts={"_ssh_version": (4, 9)},
        host="host.example.org",
        user="exampledomain\\user",
        passwd="password",
    )
    with patch.object(
        _shell, "_run_cmd", return_value=(None, None, None)
    ) as mock_run_cmd:
        cmd_string = _shell.exec_cmd("whoami")
        args, _ = mock_run_cmd.call_args
        assert " User='exampledomain\\user' " in args[0]


def test_ssh_shell_exec_cmd_detect_host_key_needs_accepted_message():
    """
    Ensure the check for host key authenticity in Shell._run_cmd using the
    shell.KEY_VALID_RE regex matches the last line in the message regarding
    host authenticity, i.e. '(yes/no)' and '(yes/no/[fingerprint])'
    """
    HOST_KEY_NOT_ACCEPTED_MESSAGE_WITH_YES_NO = """
        The authenticity of host 'bitbucket.org (104.192.141.1)' can't be established.
        ECDSA key fingerprint is SHA256:FC73VB6C4OQLSCrjEayhMp9UMxS97caD/Yyi2bhW/J0.
        ECDSA key fingerprint is MD5:dc:05:b9:ef:7e:67:f0:a5:16:2c:28:1a:b8:3a:86:2c.
        Are you sure you want to continue connecting (yes/no)?"""

    term = MagicMock()
    term.recv.side_effect = (
        (HOST_KEY_NOT_ACCEPTED_MESSAGE_WITH_YES_NO, ""),
        (None, None),
        (None, None),
    )
    shl = shell.Shell({}, "localhost")
    with patch("salt.utils.vt.Terminal", autospec=True, return_value=term):
        stdout, stderr, retcode = shl.exec_cmd("do something")

    assert (
        stdout
        == f"""The host key needs to be accepted, to auto accept run salt-ssh with the -i flag:
{HOST_KEY_NOT_ACCEPTED_MESSAGE_WITH_YES_NO}"""
    )
    assert stderr == ""
    assert retcode == 254

    HOST_KEY_NOT_ACCEPTED_MESSAGE_WITH_YES_NO_FINGERPRINT = """
        The authenticity of host '192.168.186.1 (192.168.186.1)' can't be established.
        ED25519 key fingerprint is SHA256:YoCAfKKwVzweLXJea3YXz2q7D/6g8VadfbUXgK/wIsh.
        This host key is known by the following other names/addresses:
            ~/.ssh/known_hosts:29: [hashed name]
        Are you sure you want to continue connecting (yes/no/[fingerprint])?"""

    term = MagicMock()
    term.recv.side_effect = (
        (HOST_KEY_NOT_ACCEPTED_MESSAGE_WITH_YES_NO_FINGERPRINT, ""),
        (None, None),
        (None, None),
    )
    shl = shell.Shell({}, "localhost")
    with patch("salt.utils.vt.Terminal", autospec=True, return_value=term):
        stdout, stderr, retcode = shl.exec_cmd("do something")

    assert (
        stdout
        == f"""The host key needs to be accepted, to auto accept run salt-ssh with the -i flag:
{HOST_KEY_NOT_ACCEPTED_MESSAGE_WITH_YES_NO_FINGERPRINT}"""
    )
    assert stderr == ""
    assert retcode == 254
