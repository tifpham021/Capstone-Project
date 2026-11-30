"""Conservative digital cropping for Pi camera frames."""

from math import ceil, floor

CROP_MODES = ("black", "metal")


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


def black_tray_bounds(frame):
    """Estimate the tray color from the visible border and bound all foreground."""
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

    # Samples come from the same capture, so black level and color cast are
    # specific to this camera and exposure. The median tolerates sparse dirt.
    strip = max(2, round(min(w, h) * 0.04))
    border = np.concatenate(
        [
            preview[:strip].reshape(-1, 3),
            preview[-strip:].reshape(-1, 3),
            preview[strip:-strip, :strip].reshape(-1, 3),
            preview[strip:-strip, -strip:].reshape(-1, 3),
        ]
    ).astype(np.int16)
    background = np.rint(np.median(border, axis=0)).astype(np.int16)
    border_delta = np.abs(border - background).max(axis=1)
    noise = float(np.percentile(border_delta, 95))
    if background.max() > 72 or noise > 18:
        # A bright or uneven border is poor evidence for a black tray.
        return None

    delta = np.abs(preview.astype(np.int16) - background).max(axis=2)
    weak_threshold = max(3, noise + 2)
    strong_threshold = max(8, noise + 6)
    mask = np.uint8(delta >= weak_threshold)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    areas = stats[:, cv2.CC_STAT_AREA]
    strong = np.bincount(labels[delta >= strong_threshold], minlength=len(stats))
    # Require one well-supported object, but preserve other plausible pieces
    # even if they are dimmer than the main object.
    if not np.any(strong[1:] >= max(12, w * h // 1000)):
        return None
    components = stats[1:][areas[1:] >= 6]
    x, y, bw, bh = components[:, :4].T
    left, top = int(x.min()), int(y.min())
    right, bottom = int((x + bw).max()), int((y + bh).max())
    if left == 0 or top == 0 or right >= w or bottom >= h:
        return None
    pad = max(12, ceil(max(right - left, bottom - top) * 0.25))
    box = (
        max(0, floor((left - pad) * width / w)),
        max(0, floor((top - pad) * height / h)),
        min(width, ceil((right + pad) * width / w)),
        min(height, ceil((bottom + pad) * height / h)),
    )
    if min(box[2] - box[0], box[3] - box[1]) < 64 or box == (0, 0, width, height):
        return None
    return box


def adaptive_crop(frame, *, mode="black"):
    """Keep native pixels and use the full frame when no safe crop is found."""
    if mode not in CROP_MODES:
        raise ValueError(f"Unknown camera crop mode: {mode}")
    bounds = black_tray_bounds(frame) if mode == "black" else object_bounds(frame)
    if bounds is None:
        return frame
    x0, y0, x1, y1 = bounds
    return frame[y0:y1, x0:x1].copy()
