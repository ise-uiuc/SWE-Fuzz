"""The decoder retries truncated SPS syntax using complete NAL bytes."""
from test_r1_h264_syntax import Bits, decode, flat_frame, header, nal, pcm, pps


def test_sps_missing_frame_and_vui_flags_uses_complete_nal_retry(run_cli, tmp_path):
    # Baseline SPS through pic_height_in_map_units_minus1; omit the final
    # flags and the stop bit. The complete payload is exactly four bytes.
    b = Bits().u(66, 8).u(0, 8).u(30, 8).ue(0)
    b.ue(0).ue(0).ue(0).ue(0).u(1).ue(0).ue(0)
    stream = nal(7, b.bytes(stop=False))+pps()
    # Missing frame_mbs_only_flag defaults to zero, so one map unit is
    # two macroblocks high. Decoding this picture confirms SPS acceptance.
    b = header(frame_only=False)
    stream += nal(5, pcm(pcm(b)).bytes())
    r = decode(run_cli, tmp_path, stream, flat_frame(16, 32), ("-loglevel", "debug"))
    assert "Overread SPS by 6 bits" in r.stderr
    assert "SPS decoding failure, trying again with the complete NAL" in r.stderr
    assert "1 frames decoded; 0 decode errors" in r.stderr
