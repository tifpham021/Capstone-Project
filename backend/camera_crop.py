"""Conservative digital cropping for Pi camera frames."""

import json
from math import ceil, floor

CROP_MODES = ("black", "metal")


def parse_tray_quads(value):
    """Parse optional per-camera normalized tray corners from a JSON object."""
    error = "RETURNSCAN_CAMERA_TRAY_QUADS must map camera IDs to four normalized [x, y] corners"
    try:
        quads = json.loads(value)
    except ValueError as exc:
        raise ValueError(error) from exc
    if not isinstance(quads, dict):
        raise ValueError(error)
    for camera_id, corners in quads.items():
        if not camera_id.isascii() or not camera_id.isdecimal():
            raise ValueError(error)
        if not isinstance(corners, list) or len(corners) != 4:
            raise ValueError(error)
        if any(
            not isinstance(point, list)
            or len(point) != 2
            or any(type(coord) not in (int, float) or not 0 <= coord <= 1 for coord in point)
            for point in corners
        ):
            raise ValueError(error)
        # A convex quadrilateral with corners in perimeter order has turns of one sign.
        edges = [(b[0] - a[0], b[1] - a[1]) for a, b in zip(corners, corners[1:] + corners[:1])]
        turns = [a[0] * b[1] - a[1] * b[0] for a, b in zip(edges, edges[1:] + edges[:1])]
        if not (all(turn > 0 for turn in turns) or all(turn < 0 for turn in turns)):
            raise ValueError(error)
    return {int(camera_id): corners for camera_id, corners in quads.items()}


def object_bounds(im):
    """Return a padded central-object box for the legacy metal table."""
    import cv2
    import numpy as np

    h, w = im.shape[:2]
    s = min(1.0, 320 / w)
    a = cv2.resize(im, (320, round(h * s)), interpolation=cv2.INTER_AREA)
    g = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(a, cv2.COLOR_BGR2HSV)
    H, W = g.shape
    components = []
    # Segment light and dark objects separately: joining both masks lets a
    # bright product connect to dark table scratches and become one huge blob.
    for pixels in (
        (g < 100) & (hsv[:, :, 1] < 140),
        (g > 195) & (hsv[:, :, 1] < 100),
    ):
        mask = np.uint8(pixels) * 255
        mask[: int(H * 0.30)] = 0
        mask[int(H * 0.97) :] = 0
        mask[:, : int(W * 0.14)] = 0
        mask[:, int(W * 0.86) :] = 0
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        _, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
        components.extend(zip(stats[1:], centroids[1:]))
    candidates = []
    for (x, y, bw, bh, area), (cx, cy) in components:
        if area < 20 or area > H * W * 0.22 or bw > W * 0.65 or bh > H * 0.55:
            continue
        # Thin scratches and disconnected shadows are poor product candidates.
        if area / (bw * bh) < 0.4:
            continue
        # Ignore incomplete table edges/glare before ranking so they cannot
        # hide a valid product elsewhere in the inspection region.
        if (
            x <= int(W * 0.14)
            or y <= int(H * 0.30)
            or x + bw >= int(W * 0.86)
            or y + bh >= int(H * 0.97)
        ):
            continue
        dist = ((cx / W - 0.5) / 0.35) ** 2 + ((cy / H - 0.65) / 0.4) ** 2
        score = area**0.4 * np.exp(-dist * 2)
        candidates.append((score, (x, y, bw, bh), area))
    if not candidates:
        return None
    score, (x, y, bw, bh), area = max(candidates)
    if score < 2.2:
        return None
    pad = max(12, round(max(bw, bh) * 0.3))
    x0 = max(0, x - pad)
    y0 = max(0, y - pad)
    x1 = min(W, x + bw + pad)
    y1 = min(H, y + bh + pad)
    box = tuple(round(v / s) for v in (x0, y0, x1, y1))
    # The verification decoder requires at least 64 pixels on each side.
    if box[2] - box[0] < 64 or box[3] - box[1] < 64:
        return None
    return box


def _black_tray_hull(preview):
    """Find a broad, approximately convex dark surround enclosing the center."""
    import cv2

    h, w = preview.shape[:2]
    dark = cv2.inRange(preview, (0, 0, 0), (72, 72, 72))
    contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        area = cv2.contourArea(contour)
        if area < w * h * 0.20:
            break
        hull = cv2.convexHull(contour)
        if (
            area >= 0.90 * cv2.contourArea(hull)
            and cv2.pointPolygonTest(hull, (w / 2, h / 2), False) >= 0
        ):
            return hull
    return None


def black_tray_bounds(frame, *, tray_quad=None):
    """Estimate the color of the tray itself and bound foreground inside it."""
    import cv2
    import numpy as np

    height, width = frame.shape[:2]
    if min(height, width) < 64:
        return None
    scale = min(1.0, 320 / max(height, width))
    w, h = round(width * scale), round(height * scale)
    if min(w, h) < 8:
        return None
    preview = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)

    if tray_quad is None:
        hull = _black_tray_hull(preview)
        if hull is None:
            return None
    else:
        hull = np.rint(np.asarray(tray_quad) * [w - 1, h - 1]).astype(np.int32)
    tray = np.zeros((h, w), np.uint8)
    cv2.fillConvexPoly(tray, hull, 1)

    # Exclude mixed pixels along the tray boundary. Foreground that reaches
    # the edge of the remaining search area still makes the crop unsafe.
    search_area = cv2.erode(
        tray, np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0
    )
    safe_interior = cv2.erode(
        search_area, np.ones((5, 5), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0
    )
    band_width = max(2, round(min(w, h) * 0.04))
    inside_band = cv2.erode(
        safe_interior,
        np.ones((2 * band_width + 1, 2 * band_width + 1), np.uint8),
        borderType=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    border = preview[(safe_interior > 0) & (inside_band == 0)].astype(np.int16)
    if len(border) < 20:
        return None
    background = np.rint(np.median(border, axis=0)).astype(np.int16)
    border_delta = np.abs(border - background).max(axis=1)
    noise = float(np.percentile(border_delta, 95))
    if background.max() > 72 or noise > 18:
        # A bright or uneven border is poor evidence for a black tray.
        return None

    delta = np.abs(preview.astype(np.int16) - background).max(axis=2)
    weak_threshold = max(3, noise + 2)
    strong_threshold = max(8, noise + 6)
    mask = np.uint8(delta >= weak_threshold) & search_area
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    mask &= search_area
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    areas = stats[:, cv2.CC_STAT_AREA]
    strong = np.bincount(labels[delta >= strong_threshold], minlength=len(stats))
    # Require one well-supported object, but preserve other plausible pieces
    # even if they are dimmer than the main object.
    if not np.any(strong[1:] >= max(12, w * h // 1000)):
        return None
    keep = areas >= 6
    keep[0] = False
    if np.any(keep[labels[(search_area > 0) & (safe_interior == 0)]]):
        return None
    components = stats[keep]
    x, y, bw, bh = components[:, :4].T
    left, top = int(x.min()), int(y.min())
    right, bottom = int((x + bw).max()), int((y + bh).max())
    tray_x, tray_y, tray_w, tray_h = cv2.boundingRect(hull)
    pad = max(12, ceil(max(right - left, bottom - top) * 0.25))
    box = (
        floor(max(tray_x, left - pad) * width / w),
        floor(max(tray_y, top - pad) * height / h),
        ceil(min(tray_x + tray_w, right + pad) * width / w),
        ceil(min(tray_y + tray_h, bottom + pad) * height / h),
    )
    if min(box[2] - box[0], box[3] - box[1]) < 64 or box == (0, 0, width, height):
        return None
    return box


def adaptive_crop(frame, *, mode="black", tray_quad=None):
    """Keep native pixels and use the full frame when no safe crop is found."""
    if mode not in CROP_MODES:
        raise ValueError(f"Unknown camera crop mode: {mode}")
    bounds = (
        black_tray_bounds(frame, tray_quad=tray_quad) if mode == "black" else object_bounds(frame)
    )
    if bounds is None:
        return frame
    x0, y0, x1, y1 = bounds
    return frame[y0:y1, x0:x1].copy()
