"""Resource and filesystem errors reached through normal Git commands."""
import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack


@pytest.mark.parametrize("version", ["2,junk", "2,17junk", "2,2147483648"])
def test_index_pack_rejects_invalid_offset_limit(tmp_path, version):
    r = Repo(tmp_path / "repo")
    p = r.run("index-pack", "--stdin", f"--index-version={version}")
    assert p.returncode == 128
    assert p.stderr == f"fatal: bad --index-version={version}\n".encode()


def test_index_pack_without_pack_name_reports_usage(tmp_path):
    r = Repo(tmp_path / "repo")
    p = r.run("index-pack")
    assert p.returncode == 129
    assert p.stdout == b""
    assert p.stderr.startswith(b"usage: git index-pack ")


def test_index_pack_environment_disables_default_reverse_index(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"index without the default reverse sidecar\n"
    raw = make_pack([blob_entry(value)])
    p = r.run("index-pack", "--stdin", "--strict", data=raw,
              env={"GIT_TEST_NO_WRITE_REV_INDEX": "1"})
    assert p.returncode == 0, p.stderr
    assert p.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    assert p.stderr == b""
    assert not list(r.packs.glob("*.rev"))
    oid = digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
    assert r.git("cat-file", "blob", oid) == value


def test_include_tag_with_no_selected_objects_writes_empty_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    assert r.git("pack-objects", "--stdout", "--include-tag") == make_pack([])


