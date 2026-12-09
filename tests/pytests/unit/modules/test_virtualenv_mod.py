"""
Tests for salt.modules.virtualenv_mod
"""

import pytest

import salt.modules.virtualenv_mod as virtualenv_mod
from salt.exceptions import SaltInvocationError
from tests.support.mock import MagicMock, patch


@pytest.fixture
def configure_loader_modules():
    base_virtualenv_mock = MagicMock()
    base_virtualenv_mock.__version__ = "1.9.1"
    return {
        virtualenv_mod: {
            "__opts__": {"venv_bin": "virtualenv"},
            "_install_script": MagicMock(
                return_value={
                    "retcode": 0,
                    "stdout": "Installed script!",
                    "stderr": "",
                }
            ),
            "sys.modules": {"virtualenv": base_virtualenv_mock},
        }
    }


# -----------------------------------------------------------------------
# Tests for get_distribution_path injection fix
# -----------------------------------------------------------------------


def test_get_distribution_path_rejects_injection_payload():
    """
    safe_py_code is bypassable; get_distribution_path must now reject
    distribution names that contain shell/Python meta-characters via an
    allowlist. A payload such as  ',exec('...'),'  must raise
    SaltInvocationError before any cmd.exec_code_all call is made.
    """
    mock_exec = MagicMock()
    with patch.dict(virtualenv_mod.__salt__, {"cmd.exec_code_all": mock_exec}):
        with pytest.raises(SaltInvocationError):
            virtualenv_mod.get_distribution_path(
                "/tmp/venv",
                "',getattr(__builtins__,'ex'+'ec')('print(1)'),'",
            )
    mock_exec.assert_not_called()


def test_get_distribution_path_rejects_semicolon():
    """Semicolons are not valid in PEP 508 names and must be rejected."""
    with pytest.raises(SaltInvocationError):
        virtualenv_mod.get_distribution_path("/tmp/venv", "foo;bar")


def test_get_distribution_path_accepts_valid_name():
    """A normal distribution name (PEP 508) must pass validation."""
    mock_exec = MagicMock(
        return_value={"retcode": 0, "stdout": "/tmp/venv/lib/python3/site-packages"}
    )
    with patch.dict(virtualenv_mod.__salt__, {"cmd.exec_code_all": mock_exec}), patch(
        "salt.modules.virtualenv_mod._verify_virtualenv",
        return_value="/tmp/venv/bin/python",
    ):
        result = virtualenv_mod.get_distribution_path("/tmp/venv", "my-package_1.0")
    assert result == "/tmp/venv/lib/python3/site-packages"


def test_get_distribution_path_rejects_empty_name():
    """An empty distribution name must be rejected."""
    with pytest.raises(SaltInvocationError):
        virtualenv_mod.get_distribution_path("/tmp/venv", "")


# -----------------------------------------------------------------------
# Tests for get_resource_path/get_resource_content injection fix
# -----------------------------------------------------------------------


@pytest.mark.parametrize("target", ["get_resource_path", "get_resource_content"])
def test_get_resource_rejects_injection_in_package(target):
    """
    package is interpolated directly into an exec'd code string; a payload
    using string concatenation/getattr tricks must be rejected by the
    allowlist rather than relying on the bypassable safe_py_code blocklist.
    """
    mock_exec = MagicMock()
    with patch.dict(virtualenv_mod.__salt__, {"cmd.exec_code_all": mock_exec}):
        with pytest.raises(SaltInvocationError):
            getattr(virtualenv_mod, target)(
                "/tmp/venv",
                package="',getattr(__builtins__,'ex'+'ec')('print(1)'),'",
                resource="resource.xml",
            )
    mock_exec.assert_not_called()


@pytest.mark.parametrize("target", ["get_resource_path", "get_resource_content"])
def test_get_resource_rejects_traversal_in_resource(target):
    """resource must not be able to escape via '../' path traversal."""
    mock_exec = MagicMock()
    with patch.dict(virtualenv_mod.__salt__, {"cmd.exec_code_all": mock_exec}):
        with pytest.raises(SaltInvocationError):
            getattr(virtualenv_mod, target)(
                "/tmp/venv", package="my_package", resource="../../etc/passwd"
            )
    mock_exec.assert_not_called()


@pytest.mark.parametrize("target", ["get_resource_path", "get_resource_content"])
def test_get_resource_rejects_quote_in_resource(target):
    """
    A resource value that could break out of the single-quoted string
    context embedded in the exec'd code must be rejected.
    """
    mock_exec = MagicMock()
    with patch.dict(virtualenv_mod.__salt__, {"cmd.exec_code_all": mock_exec}):
        with pytest.raises(SaltInvocationError):
            getattr(virtualenv_mod, target)(
                "/tmp/venv",
                package="my_package",
                resource="foo', __import__('os').system('id'), '",
            )
    mock_exec.assert_not_called()


def test_get_resource_path_accepts_valid_args():
    """A normal package/resource pair must pass validation and be used."""
    mock_exec = MagicMock(
        return_value={"retcode": 0, "stdout": "/tmp/venv/lib/my_package/resource.xml"}
    )
    with patch.dict(virtualenv_mod.__salt__, {"cmd.exec_code_all": mock_exec}), patch(
        "salt.modules.virtualenv_mod._verify_virtualenv",
        return_value="/tmp/venv/bin/python",
    ):
        result = virtualenv_mod.get_resource_path(
            "/tmp/venv", package="my_package", resource="data/resource.xml"
        )
    assert result == "/tmp/venv/lib/my_package/resource.xml"
