"""Exercise crop coverage and conservative fallback on synthetic tray scenes."""

import cv2
import numpy as np
import pytest
from backend.camera_crop import adaptive_crop, black_tray_bounds, object_bounds, parse_tray_quads


@pytest.mark.parametrize("value", [40, 230])
def test_central_product_coverage_with_padding(value):
    frame = np.full((960, 1280, 3), 150, dtype=np.uint8)
    frame[560:720, 500:780] = value
    x0, y0, x1, y1 = object_bounds(frame)
    assert 0 < x0 < 500 < 780 < x1 < 1280
    assert 0 < y0 < 560 < 720 < y1 < 960
    crop = adaptive_crop(frame, mode="metal")
    assert crop.shape == (y1 - y0, x1 - x0, 3)
    assert np.count_nonzero(crop[:, :, 0] == value) == 160 * 280


def test_empty_table_and_boundary_object_keep_full_frame():
    frame = np.full((960, 1280, 3), 150, dtype=np.uint8)
    assert adaptive_crop(frame, mode="metal") is frame
    frame[850:960, 500:780] = 40
    assert adaptive_crop(frame, mode="metal") is frame


def test_small_object_never_produces_undecodable_crop():
    frame = np.full((240, 320, 3), 150, dtype=np.uint8)
    frame[150:160, 155:165] = 230
    crop = adaptive_crop(frame, mode="metal")
    assert min(crop.shape[:2]) >= 64


def test_dim_bluish_earbud_is_not_discarded_as_table():
    frame = np.full((960, 1280, 3), 150, dtype=np.uint8)
    # A white earbud can appear dim and blue under the station lighting.
    frame[508:552, 588:632] = (235, 205, 180)
    bounds = object_bounds(frame)
    assert bounds is not None
    x0, y0, x1, y1 = bounds
    assert x0 < 588 < 632 < x1
    assert y0 < 508 < 552 < y1


def test_product_above_old_region_is_not_hidden_by_boundary_glare():
    frame = np.full((960, 1280, 3), 150, dtype=np.uint8)
    frame[384:444, 536:588] = 230
    # A large reflection extends beyond the bottom inspection boundary.
    frame[600:960, 700:1000] = 230
    x0, y0, x1, y1 = object_bounds(frame)
    assert x0 < 536 < 588 < x1
    assert y0 < 384 < 444 < y1
    assert x1 < 700


def test_bright_product_touching_dark_table_scratch_still_gets_cropped():
    frame = np.full((960, 1280, 3), 150, dtype=np.uint8)
    frame[404:464, 552:596] = 230
    # The scratch connects the product to the excluded left table edge.
    frame[424:432, 0:556] = 40
    bounds = object_bounds(frame)
    assert bounds is not None
    x0, y0, x1, y1 = bounds
    assert 0 < x0 < 552 < 596 < x1 < 1280
    assert y0 < 404 < 464 < y1


@pytest.mark.parametrize("item_color", [(65, 65, 65), (5, 5, 210), (36, 32, 30)])
def test_black_crop_preserves_native_pixels_for_off_center_products(item_color):
    frame = np.full((961, 1283, 3), (22, 19, 18), dtype=np.uint8)
    frame[80:245, 880:1110] = item_color
    x0, y0, x1, y1 = black_tray_bounds(frame)
    assert 0 < x0 < 880 and 1110 < x1 <= frame.shape[1]
    assert 0 < y0 < 80 and 245 < y1 < frame.shape[0]
    np.testing.assert_array_equal(adaptive_crop(frame), frame[y0:y1, x0:x1])


def test_black_crop_keeps_detached_piece_and_dim_outline():
    frame = np.full((960, 1280, 3), 18, dtype=np.uint8)
    frame[360:530, 300:560] = 24  # Dark body; the bright area is only part of it.
    frame[400:510, 400:530] = 105
    frame[600:620, 750:774] = 24  # Separate low-contrast piece.
    x0, y0, x1, y1 = black_tray_bounds(frame)
    assert 0 < x0 < 300 < 774 < x1 < frame.shape[1]
    assert 0 < y0 < 360 < 620 < y1 < frame.shape[0]


@pytest.mark.parametrize("scene", ["empty", "low contrast", "touching edge", "no apparent tray"])
def test_black_crop_keeps_full_frame_when_foreground_is_uncertain(scene):
    frame = np.full((960, 1280, 3), 18, dtype=np.uint8)
    if scene == "low contrast":
        frame[360:530, 300:560] = 20
    elif scene == "touching edge":
        frame[260:410, :120] = 105
        frame[480:650, 400:700] = 125
    elif scene == "no apparent tray":
        frame[:, :] = 125
        frame[460:560, 500:560] = 18
    assert adaptive_crop(frame) is frame


@pytest.mark.parametrize("outside", [(250, 250, 250), (0, 220, 110), (210, 1, 1)])
def test_black_crop_ignores_clutter_outside_tray(outside):
    frame = np.full((960, 1280, 3), outside, dtype=np.uint8)
    corners = np.array([[259, 181], [1001, 221], [1117, 813], [121, 849]], np.int32)
    cv2.fillConvexPoly(frame, corners, (18, 18, 18))
    frame[510:690, 370:555] = (83, 92, 108)
    frame[420:447, 630:646] = (70, 70, 70)
    frame[420:680, 30:100] = (0, 0, 255)
    x0, y0, x1, y1 = black_tray_bounds(frame)
    assert 125 < x0 < 370 < 646 < x1 < 1100
    assert 190 < y0 < 420 < 690 < y1 < 820


def test_configured_tray_quad_excludes_clutter_connected_by_dark_background():
    frame = np.full((960, 1280, 3), 18, dtype=np.uint8)
    frame[270:690, :155] = (0, 90, 230)
    frame[410:545, 510:670] = (83, 92, 108)
    quad = parse_tray_quads('{"1": [[0.16,0.18],[0.84,0.18],[0.84,0.86],[0.16,0.86]]}')[1]
    assert adaptive_crop(frame) is frame
    x0, y0, x1, y1 = black_tray_bounds(frame, tray_quad=quad)
    assert 155 < x0 < 510 < 670 < x1 < 1280
    assert 0 < y0 < 410 < 545 < y1 < 960


def test_configured_tray_quad_keeps_full_frame_for_object_crossing_edge():
    frame = np.full((960, 1280, 3), 18, dtype=np.uint8)
    frame[410:545, 125:365] = (150, 150, 150)
    quad = [[0.16, 0.18], [0.84, 0.18], [0.84, 0.86], [0.16, 0.86]]
    assert adaptive_crop(frame, tray_quad=quad) is frame
