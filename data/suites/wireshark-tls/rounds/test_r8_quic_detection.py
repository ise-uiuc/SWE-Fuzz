"""QUIC heuristics without decode-as, including unrelated migrated traffic."""
import pytest
from test_r1_wire import *
from test_r1_quic import protected, initial_secret, DCID, CCID


@pytest.mark.parametrize('version,salt_version', [
    (0xfaceb014,0xfaceb014), (0xfaceb015,0xfaceb014),
    (0x51303530,0x51303530), (0x54303530,0x54303530), (0x54303531,0x54303531),
])
def test_quic_vendor_version_heuristic(run_cli, tmp_path, version, salt_version):
    cap = pcap(tmp_path/'heuristic.pcap', [packet(protected(b'\1'+b'\0'*20,
        version=version,secret=initial_secret(salt_version)),udp=True,dport=45678)])
    r = cli(run_cli, '-r', cap, '--enable-heuristic', 'quic', '-2', '-T', 'fields',
            '-e', 'quic.version', '-e', 'quic.packet_number')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [f'0x{version:08x}\t0']


def test_quic_grease_version_heuristic(run_cli, tmp_path):
    version = 0x1a2a3a4a
    wire = b'\xc0'+u32(version)+vec(DCID,1)+vec(CCID,1)+qvar(0)+qvar(21)+b'x'*21
    cap = pcap(tmp_path/'grease.pcap',[packet(wire,udp=True,dport=45678)])
    r = cli(run_cli, '-r', cap, '--enable-heuristic', 'quic', '-2', '-T', 'fields',
            '-e', 'quic.version', '-e', '_ws.col.Info')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [f'0x{version:08x}\tForcing Version Negotiation, DCID={DCID.hex()}, SCID={CCID.hex()}']


@pytest.mark.parametrize('size', [13, 18, 19, 32])
def test_short_header_heuristic_rejects_unmatched_migration(run_cli, tmp_path, size):
    cap = pcap(tmp_path/'migration.pcap', [packet(protected(b'\1'+b'\0'*20),udp=True,dport=45678),
        packet(b'\x40'+b'x'*(size-1),udp=True,dport=45679)])
    r = cli(run_cli, '-r', cap, '--enable-heuristic', 'quic', '-2', '-T', 'fields',
            '-e', 'frame.number', '-e', 'quic.connection.number', '-e', 'udp.length')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['1\t0\t'+str(len(protected(b'\1'+b'\0'*20))+8), f'2\t\t{size+8}']
