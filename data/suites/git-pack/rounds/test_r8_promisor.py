import pytest

from test_r1_pack_cli import Repo, digest, make_pack
from test_r5_object_validation import typed_entry


@pytest.mark.parametrize("kind", ["tree", "tag", "commit"])
def test_promisor_object_scan_parses_tags_and_malformed_objects(tmp_path, kind):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("config", "remote.origin.promisor", "true")
    r.git("config", "remote.origin.url", str(tmp_path / "absent-remote"))
    if kind == "tree":
        body = b"100644 short\0" + b"\x12" * 7
        type_number = 2
    elif kind == "commit":
        body = b"malformed commit without a tree\n"
        type_number = 1
    else:
        blob = r.blob(b"promised tagged blob\n")
        body = (f"object {blob}\ntype blob\ntag promised\n"
                "tagger Pack Tester <pack@example.com> 1700000000 +0000\n\nremote tag\n").encode()
        type_number = 4
    raw = make_pack([typed_entry(type_number, body)])
    checksum = raw[-20:].hex()
    assert r.git("index-pack", "--stdin", data=raw) == f"pack\t{checksum}\n".encode()
    (r.packs / f"pack-{checksum}.promisor").write_bytes(b"")
    p = r.run("fsck", "--connectivity-only", "--no-dangling")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"", (p.stdout, p.stderr)
    oid = digest(kind.encode() + b" " + str(len(body)).encode() + b"\0" + body).hex()
    if kind == "tree":
        assert p.stderr == b"error: too-short tree object\n"
    elif kind == "commit":
        assert f"error: bogus commit object {oid}\n".encode() in p.stderr
    else:
        assert p.stderr == b""
