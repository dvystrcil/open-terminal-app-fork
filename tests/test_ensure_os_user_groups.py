"""ensure_os_user must refresh the server's supplementary groups for an
account that already exists (dvystrcil/open-terminal-docker#129).

After a container restart the server starts with only its primary group.
The account is already back in /etc/passwd (restored from the persistent
home volume), so getpwnam() succeeds. The server still needs the user's
group to read files under a ``drwxrws---`` home natively.
"""

import grp
import pwd
import subprocess

import pytest

from open_terminal.utils import user_isolation as ui

SERVER = pwd.struct_passwd(("user", "x", 1000, 1000, "", "/home/user", "/bin/bash"))
USER1 = pwd.struct_passwd(("user1", "x", 1001, 1001, "", "/home/user1", "/bin/bash"))


@pytest.fixture
def fake_os(monkeypatch):
    state = {
        "groups": [1000],
        "gr_mem": [],
        "setgroups": [],
        "commands": [],
        "grouplist": [1000, 1001],
    }

    monkeypatch.setattr(ui.os, "getuid", lambda: 1000)
    monkeypatch.setattr(ui.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(ui.os, "getgroups", lambda: list(state["groups"]))
    monkeypatch.setattr(ui.os, "setgroups", lambda gids: state["setgroups"].append(list(gids)))
    monkeypatch.setattr(ui.os, "getgrouplist", lambda name, gid: list(state["grouplist"]))
    monkeypatch.setattr(ui.pwd, "getpwnam", lambda name: {"user": SERVER, "user1": USER1}[name])
    monkeypatch.setattr(ui.pwd, "getpwuid", lambda uid: {1000: SERVER, 1001: USER1}[uid])
    monkeypatch.setattr(
        grp, "getgrgid",
        lambda gid: grp.struct_group(("user1", "x", 1001, list(state["gr_mem"]))),
    )

    def fake_run(cmd, **kwargs):
        state["commands"].append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(ui.subprocess, "run", fake_run)
    return state


def test_existing_user_refreshes_groups_after_restart(fake_os):
    assert ui.ensure_os_user("user1") == "/home/user1"

    assert ["sudo", "usermod", "-aG", "user1", "user"] in fake_os["commands"]
    assert fake_os["setgroups"] == [[1000, 1001]]


def test_existing_user_already_in_group_file_skips_usermod(fake_os):
    fake_os["gr_mem"] = ["user"]

    ui.ensure_os_user("user1")

    assert not any("usermod" in cmd for cmd in fake_os["commands"])
    assert fake_os["setgroups"] == [[1000, 1001]]


def test_existing_user_gid_already_held_is_a_no_op(fake_os):
    fake_os["groups"] = [1000, 1001]

    ui.ensure_os_user("user1")

    assert fake_os["commands"] == []
    assert fake_os["setgroups"] == []


def test_missing_cap_setgid_does_not_fail_the_request(fake_os, monkeypatch):
    def denied(gids):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(ui.os, "setgroups", denied)

    assert ui.ensure_os_user("user1") == "/home/user1"
