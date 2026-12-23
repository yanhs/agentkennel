"""What stays on the server after a guest is removed (23.12.2026, seen on a real machine).

`remove` left the guest's disk mounted and in /etc/fstab, and said "volumes kept". The next
guest with the same name was given that disk: a stranger got the old guest's files. Now remove
unmounts the disk and says where it is, and a name with somebody's files on it is given only
to the same person (their Telegram id), or on purpose (--reuse-files)."""
import json
import sys
from pathlib import Path

import pytest

GUESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GUESTS))
sys.path.insert(0, str(GUESTS / "tests"))
import disk  # noqa: E402
import guestctl as gc  # noqa: E402
import invites  # noqa: E402
import kept  # noqa: E402
from test_disk import FakeOps  # noqa: E402


class Ops(FakeOps):
    def create_image(self, path, gb):
        super().create_image(path, gb)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("an image")

    def umount(self, path):
        self.mounted.discard(str(path))
        self.done.append(("umount", str(path)))

    def fstab_remove(self, name):
        self.fstab = disk.fstab_without("\n".join(self.fstab), name).splitlines()


@pytest.fixture
def server(monkeypatch, tmp_path):
    ops, volumes = Ops(), []
    monkeypatch.setenv("GUESTS_DOMAIN", "example.test")
    monkeypatch.setattr(gc, "DATA", tmp_path)
    monkeypatch.setattr(gc, "REGISTRY", tmp_path / "sandboxes.json")
    monkeypatch.setattr(gc, "PUBLIC_ROOT", str(tmp_path / "public"))
    monkeypatch.setattr(disk, "DISKS", tmp_path / "disks")
    monkeypatch.setattr(disk, "RealOps", lambda: ops)
    monkeypatch.setattr(gc, "web_exists", lambda name: False)
    monkeypatch.setattr(gc, "_wait_running", lambda *a, **k: None)
    monkeypatch.setattr(gc.time, "sleep", lambda s: None)

    class R:
        returncode, stderr = 0, ""

        def __init__(self, out=""):
            self.stdout = out

    monkeypatch.setattr(gc, "_docker", lambda *a, **k: R("\n".join(volumes) if a[:2] == ("volume", "ls") else ""))
    monkeypatch.setattr(gc.subprocess, "run", lambda *a, **k: R())
    ops.volumes = volumes
    return ops


def add(name="anna", tg="111", *extra):
    return gc.main(["add", name, "--tg", tg, "--image", "img", *extra])


def test_remove_unmounts_the_disk_and_says_where_it_is(server, capsys):
    add()
    assert len(server.fstab) == 2 and len(server.mounted) == 2
    gc.main(["remove", "anna"])
    assert server.mounted == set() and server.fstab == []
    assert disk.image("anna").exists()                          # the files are the owner's to delete
    assert str(disk.image("anna")) in capsys.readouterr().out


def test_someone_else_does_not_get_the_old_disk(server):
    add()
    gc.main(["remove", "anna"])
    with pytest.raises(SystemExit) as e:
        add(tg="222")
    assert str(disk.image("anna")) in str(e.value) and "--reuse-files" in str(e.value)
    assert server.mounted == set()
    assert json.loads(gc.REGISTRY.read_text()) == {}


def test_the_same_person_comes_back_to_their_files(server):
    add()
    gc.main(["remove", "anna"])
    before = len([d for d in server.done if d[0] == "mkfs"])
    assert add() == 0
    assert len([d for d in server.done if d[0] == "mkfs"]) == before and len(server.mounted) == 2


def test_on_purpose(server):
    add()
    gc.main(["remove", "anna"])
    assert add("anna", "222", "--reuse-files") == 0


def test_old_docker_volumes_count_too(server):
    server.volumes += ["sbx-anna-work"]                         # removed before this was recorded
    with pytest.raises(SystemExit) as e:
        add("anna", "111", "--disk-gb", "0")
    assert "sbx-anna-work" in str(e.value)


def test_a_failed_add_leaves_no_disk_behind(server, monkeypatch):
    def broken(*a, **k):
        raise SystemExit("sbx-anna did not start")
    monkeypatch.setattr(gc, "_wait_running", broken)
    with pytest.raises(SystemExit):
        add()
    assert server.mounted == set() and server.fstab == [] and not disk.image("anna").exists()


def test_the_other_fstab_lines_stay():
    mine = "\n".join(disk.fstab_lines("anna", Path("/srv/public/a")))
    other = "\n".join(disk.fstab_lines("annabel", Path("/srv/public/b")))
    text = f"UUID=1 / ext4 defaults 0 1\n{disk.FSTAB_TAG}\n{mine}\n{disk.FSTAB_TAG}\n{other}\n"
    assert disk.fstab_without(text, "anna") == f"UUID=1 / ext4 defaults 0 1\n{disk.FSTAB_TAG}\n{other}\n"
    assert disk.fstab_without(text, "bob") == text


def test_an_invited_person_gets_another_name_when_that_one_has_files(tmp_path):
    kept.remember(tmp_path, "anna", {"telegram_id": 111})
    desk = invites.Desk(None, None, None, None, taken=lambda: set(),
                        someone_elses=lambda name, tid: kept.someone_elses(tmp_path, name, tid, lambda n: ["x"]))
    assert desk.choose_name({"username": "Anna"}, "222") == "g222"
    assert desk.choose_name({"username": "Anna"}, "111") == "anna"


def test_the_guest_is_not_told_again_when_the_owner_cannot_be(tmp_path):
    ops, told, up = FakeOps(), {"guest": 0, "owner": []}, [False]
    ops.used["anna"] = 17 * 1024 ** 3

    def owner(text):
        if not up[0]:
            raise RuntimeError("nowhere to send")
        told["owner"].append(text)

    def guest(tid, text):
        told["guest"] += 1

    def run():
        return disk.check({"anna": {"telegram_id": 1}}, tmp_path / "s.json", ops, owner, guest, mounted=lambda n: True)
    run()
    run()
    assert told == {"guest": 1, "owner": []}
    up[0] = True
    run()
    run()
    assert told["guest"] == 1 and len(told["owner"]) == 1          # said late, said once
