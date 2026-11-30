import numpy as np
import pytest

pytest.importorskip("cv2")  # OpenCV is in the dev container and on the Pi, not in the Windows venv

from agv_vision.camera_calib import SYNTH_POSES, BoardParams, Collector, camera_matrix, render_view

W, H = 1280, 720


def test_recovers_intrinsics_from_synthetic_views() -> None:
    board = BoardParams(min_views=8)
    k = camera_matrix(1000.0, 1000.0, 650.0, 350.0)
    col = Collector(board)
    with pytest.raises(ValueError):
        col.solve()
    added = 0
    for i in range(len(SYNTH_POSES)):
        ok, msg = col.add(render_view(i, W, H, k, board))
        added += ok
        assert ok, (i, msg)
    res = col.solve()
    assert res["views"] == added == len(SYNTH_POSES)
    assert res["fx"] == pytest.approx(1000.0, rel=0.01) and res["fy"] == pytest.approx(1000.0, rel=0.01)
    assert res["cx"] == pytest.approx(650.0, abs=8) and res["cy"] == pytest.approx(350.0, abs=8)
    assert res["rms_px"] < 0.5


def test_rejects_missing_board_and_repeated_pose() -> None:
    board = BoardParams()
    col = Collector(board)
    ok, msg = col.add(np.full((H, W, 3), 128, np.uint8))
    assert not ok and "no 9x6" in msg
    k = camera_matrix(1000.0, 1000.0, 640.0, 360.0)
    assert col.add(render_view(0, W, H, k, board))[0]
    ok, msg = col.add(render_view(0, W, H, k, board))
    assert not ok and "same pose" in msg
    col.reset()
    assert col.views == []
    with pytest.raises(ValueError):
        BoardParams(cols=6, rows=6)
