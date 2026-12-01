# Live camera inspection backend

Pi camera scans and uploaded images run through the same local computer vision
pipeline. ALIKED and LightGlue establish the alignment, then frozen DINOv2
ViT-S/14 features feed a PatchCore-style comparison and difference overlay.

## Pi setup

```bash
git switch main
git pull --ff-only
python -m pip install -r backend/requirements.txt
RETURNSCAN_CAMERAS_ENABLED=1 RETURNSCAN_CAMERA_AUTO_SCAN=0 \
RETURNSCAN_ALIGNMENT_METHOD=features RETURNSCAN_CAMERA_LOCAL_BACKEND=auto \
python -m uvicorn backend.main:app --env-file backend/.env --host 127.0.0.1 --port 8000 --workers 1
```

Pi inspection images use an adaptive crop around the central product by default.
The detector is tuned to dark/white products on the current metal table. It adds
padding and preserves the full frame when no suitable object is found. Crops
retain native resolution. The cropped frame is the source for the comparison
and its evidence images. Stillness detection
continues to observe the full frame. Set `RETURNSCAN_CAMERA_ADAPTIVE_ZOOM=0` to
disable cropping, then restart the backend. This replaces the former fixed
`RETURNSCAN_CAMERA_ZOOM` setting, which is no longer used.

Camera setup remains `RETURNSCAN_CAMERAS_ENABLED=1`, `RETURNSCAN_CAMERA_IDS=0,1`
(or a single ID), `RETURNSCAN_CAMERA_PRODUCT_ID=<enrolled product ID>`, and
`RETURNSCAN_CAMERA_AUTO_SCAN=0` for button-only scans. Existing Picamera2 and
OpenCV capture requirements still apply. Unavailable cameras are skipped if
another can start. Order-based scans use the order's product instead of the
station-wide `RETURNSCAN_CAMERA_PRODUCT_ID`. That setting still applies to legacy
scans without an order.

The first comparison downloads model weights, unless you supply a prefilled
`RETURNSCAN_MODEL_CACHE`. Subsequent comparisons run on the station with cached
weights. Install `requirements.txt` on the backend machine. The Pi runs on CPU;
cold model loading and inference can take longer than on the laptop.

## Frontend on the same Pi

Start Vite in a second terminal on the Pi, from the repository root:

```bash
RETURNSCAN_API_PROXY_TARGET=http://127.0.0.1:8000 npm run dev -- --host 0.0.0.0 --port 5173 --strictPort
```

The existing Vite `/v1` proxy forwards both scan/poll requests and protected
result PNGs to the local backend. Keep `VITE_API_BASE_URL` empty to use that proxy.
If the Pi requires `RETURNSCAN_API_KEY`, configure the same value server-side
on the Vite host; do not expose either key as a `VITE_*` variable.

Open `http://localhost:5173` on the Pi, or `http://100.70.178.175:5173` from
another device that can reach the Pi. The browser uses the frontend's origin;
the Pi's Vite process forwards API requests to `127.0.0.1:8000`.

## Request flow and response

1. **Scan item** opens a modal. Enter **1** and submit with **Scan item** or Enter.
2. Submission uses `GET /v1/cameras/orders/1` to load the black iPhone 15, its reference count and **171 g** expected weight.
3. A valid order immediately posts `{"order_number":"1"}` to `/v1/cameras/scan`; the Pi captures fresh frames. There is no separate lookup/confirmation step. An unknown order stays in the modal with an error and does not capture.
4. The worker compares each view against `iphone-15` references and takes one simulated weight reading for the entire scan.
5. The frontend polls `/v1/cameras/scans/{scan_id}` and renders the reference/boxed return image, weight difference and combined check result. The review screen retains the same reading.

The backend automatically creates `orders.sqlite3` inside `RETURNSCAN_DATA_DIR`
(default `backend/.runtime`) with demo order **1**. The demo order store uses Python's SQLite library. If `iphone-15` is
already enrolled, its reference photos are preserved. Otherwise a bundled demo
reference is enrolled automatically; see [sample attribution](samples/README.md).
Replace that photo with your own verified reference using the enrollment routes
or `backend/enroll_iphone15.py`.

The **demo** sensor alternates between the expected weight ±5% on odd scans
and half the expected weight ±5% on even scans. For 171 g, those ranges are
**162.45–179.55 g** and approximately **81.22–89.78 g**, respectively.
The scan counter stays in backend memory and resets on startup. The weight
tolerance is ±5% of the expected weight, so even scans fail the weight check.
It demonstrates the comparison UI; it is not a real scale measurement. Weight is
sampled once per scan and stays fixed during polling. A visual mismatch or failed
weight check makes the combined result suspicious; missing or inconclusive visual
results require review. Passing weight never overrides a visual mismatch.

Completed jobs add `order`, `weight` and `decision` to the existing per-camera
response. `weight` contains expected/measured grams, signed differences, tolerance,
`within_tolerance` and `sensor_mode: "demo"`. The order is snapshotted when the job
is queued, so later database edits cannot change an in-progress scan. Calls without
a JSON body remain supported for existing camera clients, without an order/weight check.

Results include the visual decision, ALIKED/LightGlue or SIFT geometry, the
PatchCore-style anomaly score, and stage latency. The UI displays the enrolled
reference next to the aligned return with observed differences marked. Failed
alignment yields an inconclusive result with an informational score and no
localized difference boxes.

Available image URLs include `reference_image_url`, `annotated_image_url`,
`capture_image_url`, and `discrepancy_image_url` (a side-by-side comparison).
The URLs are served through the same authenticated proxy. See the
[CV reference](README-CV.md) for enrollment, uploads, batches, and tuning.

## Orders and return records

Main's records API is available alongside live capture. The desktop
(`?ui=desktop`) and browser touchscreen (`?ui=touch`) use `/v1/orders` and
`/v1/returns` to work with order items and store evidence and decisions.
The default records database is `returnscan.db` in the same data directory.
Set `RETURNSCAN_DATABASE_URL` to configure a different records database, and
run `python -m backend.seed --enroll` to add main's sample orders and products.

The Pi station (`?ui=pi`, the default) uses its existing separate demo store.
For compatibility, an older Pi client's `GET /v1/orders/{id}` can still return a
camera order if that ID has no record in the main database. New Pi clients use
`/v1/cameras/orders/{id}` directly.

## Alignment options

Set `RETURNSCAN_CAMERA_LOCAL_BACKEND=auto` to try ALIKED/LightGlue first and
fall back to SIFT when necessary. `aliked` requires ALIKED/LightGlue and `sift`
uses only SIFT. Upload clients use the equivalent `local_backend` field.
The default `RETURNSCAN_ALIGNMENT_METHOD=features` uses these feature matches.
Use `rectangle` only when you specifically want outline-only normalization.

## Checks

```bash
python -m pip install -r backend/requirements-dev.txt
python -m pytest backend/tests -q
npm run lint
npm run build
```

Camera tests use fake Picamera2 devices to cover one/two-camera capture and
missing-camera fallback. CV contract tests exercise alignment, fallback,
scoring, and image delivery with deterministic fixtures.
