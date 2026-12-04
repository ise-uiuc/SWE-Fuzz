"""Unbuffered CLI output to a file descriptor that cannot grow."""
import fcntl
import os
import subprocess


def limited_output(run_cli, path, limit, *args):
    # A sealed anonymous file behaves like a full output file after `limit`
    # bytes. Restrict only stdout, leaving all other process files writable.
    fd = os.memfd_create("openssl-output", os.MFD_ALLOW_SEALING)
    try:
        os.ftruncate(fd, limit)
        # Linux UAPI: F_ADD_SEALS=1033, SEAL=1, SHRINK=2, GROW=4.
        fcntl.fcntl(fd, 1033, 1 | 2 | 4)
        result = subprocess.run(["stdbuf", "-o0", str(run_cli.binary), *map(str, args)],
                                stdin=subprocess.DEVNULL, stdout=fd, stderr=subprocess.PIPE,
                                restore_signals=False, timeout=30)
        os.lseek(fd, 0, os.SEEK_SET)
        path.write_bytes(os.read(fd, limit + 1))
        return result
    finally:
        os.close(fd)


def test_asn1parse_with_zero_output_file_limit(run_cli, tmp_path):
    der = tmp_path / "null.der"
    der.write_bytes(b"\x05\x00")
    result = run_cli("asn1parse", "-inform", "DER", "-in", str(der))
    assert result.exit_code == 0
    assert result.stdout == "    0:d=0  hl=2 l=   0 prim: NULL              \n"
    output = tmp_path / "limited.txt"
    failed = limited_output(run_cli, output, 0, "asn1parse", "-inform", "DER", "-in", der)
    assert (failed.returncode, failed.stderr, output.read_bytes()) == (1, b"", b"")
