"""Less common tag, preferred-base, and pack URI selection inputs."""
import struct

from test_r1_pack_cli import Repo, make_pack, blob_entry


def test_pack_uri_requires_space_after_valid_object_hash(tmp_path):
    r = Repo(tmp_path / "repo")
    value = "1" * 40 + "!" + "2" * 40 + " https://example.invalid/pack"
    p = r.run("-c", "uploadpack.blobpackfileuri=" + value, "pack-objects", "--stdout")
    assert p.returncode == 128
    assert p.stdout == b""
    assert p.stderr == ("fatal: value of uploadpack.blobpackfileuri must be of the form "
                        f"'<object-hash> <pack-hash> <uri>' (got '{value}')\n").encode()


def test_include_tag_reports_malformed_tag_with_cached_peeled_target(tmp_path):
    r = Repo(tmp_path / "repo")
    target = r.blob(b"cached peeled object selected for packing\n")
    tag = r.text("hash-object", "--literally", "-t", "tag", "-w", "--stdin", data="invalid tag body\n")
    (r.path / ".git/packed-refs").write_text(
        f"# pack-refs with: peeled fully-peeled sorted\n{tag} refs/tags/broken\n^{target}\n")
    p = r.run("pack-objects", "--include-tag", "--stdout", data=target + "\n")
    assert p.returncode == 128
    assert p.stdout == b""
    assert p.stderr.endswith(f"fatal: unable to pack objects reachable from tag {tag}\n".encode())


def test_thin_pack_deduplicates_preferred_commits_sharing_a_tree(tmp_path):
    r = Repo(tmp_path / "repo")
    base = b"preferred base shared tree\n" * 100
    old = r.blob(base)
    tree = r.text("mktree", data=f"100644 blob {old}\tfile\n")
    edges = [r.text("commit-tree", tree, data=f"shared tree root {i}\n") for i in range(2)]
    new = r.blob(base + b"changed\n")
    p = r.run("pack-objects", "--stdout", "--window=10",
              data=f"-{edges[0]}\n-{edges[1]}\n{new} file\n")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert struct.unpack_from(">4sII", p.stdout) == (b"PACK", 2, 1)
    target = Repo(tmp_path / "target")
    assert target.blob(base) == old
    target.git("index-pack", "--stdin", "--fix-thin", "--strict", data=p.stdout)
    assert target.git("cat-file", "blob", new) == base + b"changed\n"
    report = target.text("verify-pack", "-v", next(target.packs.glob("*.pack")))
    assert "chain length = 1: 1 object" in report


def test_local_pack_selection_checks_alternates_after_midx_hit(tmp_path):
    base = Repo(tmp_path / "base")
    alternate_value = b"object packed only in the alternate\n"
    alternate_oid = base.blob(alternate_value)
    base.pack([alternate_oid], "--window=0")
    base.git("prune-packed")
    r = Repo(tmp_path / "repo")
    value = b"object packed in the local MIDX\n"
    oid = r.blob(value)
    r.pack([oid], "--window=0")
    r.git("multi-pack-index", "write")
    r.git("prune-packed")
    (r.path / ".git/objects/info/alternates").write_text(str(base.path / ".git/objects") + "\n")
    p = r.run("pack-objects", "--local", "--stdout", "--window=0",
              data=f"{oid}\n{alternate_oid}\n")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert p.stdout == make_pack([blob_entry(value)])
