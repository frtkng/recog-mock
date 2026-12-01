"""Image / video I/O, frame sampling and bounding-box rendering.

OpenCV + FFmpeg layer. Knows nothing about evaluation; the evaluation modules
know nothing about OpenCV.

Frames cross module boundaries as **RGB uint8 HxWx3** numpy arrays (OpenCV's
native BGR is converted at the edges), because that is what the HF image
processor expects.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterator, Sequence

import cv2
import numpy as np

from .alignment import StreamTiming
from .config import sha256_file
from .metrics import Box, Detection

logger = logging.getLogger(__name__)

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}

# Okabe-Ito palette entries: distinguishable under the common forms of colour
# vision deficiency, and still distinct in greyscale print.
COLOR_REAL_BGR = (178, 114, 0)    # #0072B2 blue
COLOR_GEN_BGR = (0, 159, 230)     # #E69F00 orange
COLOR_TEXT_BGR = (255, 255, 255)
COLOR_BAD_BGR = (60, 60, 213)     # red, for disagreement callouts


# --------------------------------------------------------------------------
# Probing
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class MediaInfo:
    path: str
    name: str
    kind: str  # "image" | "video"
    width: int
    height: int
    fps: float
    frame_count: int
    duration_sec: float
    fourcc: str
    size_bytes: int
    sha256: str

    def timing(self, label: str) -> StreamTiming:
        return StreamTiming(
            label=label,
            fps=self.fps,
            frame_count=self.frame_count,
            duration_sec=self.duration_sec,
            width=self.width,
            height=self.height,
        )

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def classify(path: str | Path) -> str:
    suffix = Path(path).suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return "image"
    if suffix in VIDEO_SUFFIXES:
        return "video"
    raise ValueError(
        f"unsupported file type {suffix!r}. Images: {sorted(IMAGE_SUFFIXES)}; "
        f"videos: {sorted(VIDEO_SUFFIXES)}"
    )


def _fourcc_to_str(value: float) -> str:
    code = int(value)
    if code <= 0:
        return ""
    return "".join(chr((code >> (8 * i)) & 0xFF) for i in range(4)).strip()


def probe(path: str | Path) -> MediaInfo:
    """Read dimensions / timing / content hash of an input file."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(str(p))
    kind = classify(p)
    size_bytes = p.stat().st_size
    digest = sha256_file(p)

    if kind == "image":
        image = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"could not decode image: {p.name}")
        height, width = image.shape[:2]
        return MediaInfo(
            path=str(p), name=p.name, kind="image", width=int(width), height=int(height),
            fps=0.0, frame_count=1, duration_sec=0.0, fourcc="",
            size_bytes=size_bytes, sha256=digest,
        )

    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        raise ValueError(f"could not open video: {p.name}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fourcc = _fourcc_to_str(cap.get(cv2.CAP_PROP_FOURCC))
    finally:
        cap.release()

    if not np.isfinite(fps) or fps <= 0:
        fps = 0.0
    duration = (frame_count / fps) if (fps > 0 and frame_count > 0) else 0.0
    return MediaInfo(
        path=str(p), name=p.name, kind="video", width=width, height=height,
        fps=fps, frame_count=frame_count, duration_sec=duration, fourcc=fourcc,
        size_bytes=size_bytes, sha256=digest,
    )


def read_image_rgb(path: str | Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"could not decode image: {path}")
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


# --------------------------------------------------------------------------
# Frame sampling
# --------------------------------------------------------------------------

def iter_frames_at(path: str | Path, indices: Sequence[int]) -> Iterator[np.ndarray | None]:
    """Yield the RGB frame at each requested index, in the given order.

    ``indices`` is expected to be non-decreasing (which is what an alignment
    plan produces); decoding is then a single sequential pass using
    ``grab()``/``retrieve()``, which is both faster and far more reliable across
    containers than per-frame ``CAP_PROP_POS_FRAMES`` seeking. A repeated index
    is served from cache, and a backwards jump falls back to a real seek.
    Yields ``None`` for an index the file turned out not to contain.
    """
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f"could not open video: {path}")
    try:
        current = -1
        cached_index: int | None = None
        cached_frame: np.ndarray | None = None

        for want in indices:
            if want < current:
                cap.set(cv2.CAP_PROP_POS_FRAMES, float(want))
                current = want - 1
                cached_index, cached_frame = None, None

            hit_eof = False
            while current < want:
                if not cap.grab():
                    hit_eof = True
                    break
                current += 1

            if hit_eof:
                yield None
                continue

            if cached_index != want:
                ok, bgr = cap.retrieve()
                if ok and bgr is not None:
                    cached_index = want
                    cached_frame = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                else:
                    cached_index, cached_frame = None, None

            yield cached_frame
    finally:
        cap.release()


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def _put_label(
    image: np.ndarray,
    text: str,
    origin: tuple[int, int],
    color_bgr: tuple[int, int, int],
    scale: float = 0.5,
) -> None:
    thickness = 1
    (tw, th), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)
    x, y = origin
    y = max(y, th + baseline + 2)
    cv2.rectangle(image, (x, y - th - baseline - 2), (x + tw + 6, y), color_bgr, -1)
    cv2.putText(
        image, text, (x + 3, y - baseline - 1),
        cv2.FONT_HERSHEY_SIMPLEX, scale, COLOR_TEXT_BGR, thickness, cv2.LINE_AA,
    )


def draw_detections(
    frame_rgb: np.ndarray,
    detections: Sequence[Detection],
    *,
    color_bgr: tuple[int, int, int] = COLOR_REAL_BGR,
    thickness: int = 2,
    show_score: bool = True,
    prefix: str = "person",
) -> np.ndarray:
    """Return a copy of the frame with boxes and confidences drawn on it."""
    bgr = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2BGR)
    for det in detections:
        x1, y1, x2, y2 = (int(round(v)) for v in det.box)
        cv2.rectangle(bgr, (x1, y1), (x2, y2), color_bgr, thickness)
        if show_score:
            _put_label(bgr, f"{prefix} {det.score:.2f}", (x1, y1), color_bgr)
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def scale_box(box: Box, from_size: tuple[int, int], to_size: tuple[int, int]) -> Box:
    """Rescale a box between two frame sizes, each given as ``(width, height)``."""
    fw, fh = from_size
    tw, th = to_size
    if fw <= 0 or fh <= 0:
        return box
    sx, sy = tw / fw, th / fh
    return (box[0] * sx, box[1] * sy, box[2] * sx, box[3] * sy)


def draw_counterpart(
    frame_rgb: np.ndarray,
    boxes: Sequence[Box],
    *,
    color_bgr: tuple[int, int, int],
    from_size: tuple[int, int] | None = None,
) -> np.ndarray:
    """Overlay the *other* stream's boxes thinly, so misalignment is visible."""
    bgr = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2BGR)
    height, width = bgr.shape[:2]
    for box in boxes:
        b = scale_box(box, from_size, (width, height)) if from_size else box
        x1, y1, x2, y2 = (int(round(v)) for v in b)
        cv2.rectangle(bgr, (x1, y1), (x2, y2), color_bgr, 1, cv2.LINE_AA)
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def add_banner(
    frame_rgb: np.ndarray,
    title: str,
    subtitle: str = "",
    *,
    height: int = 34,
    color_bgr: tuple[int, int, int] = (40, 40, 40),
) -> np.ndarray:
    """Stack a caption band above a frame."""
    h, w = frame_rgb.shape[:2]
    banner = np.full((height, w, 3), color_bgr, np.uint8)
    cv2.putText(
        banner, title, (8, int(height * 0.68)),
        cv2.FONT_HERSHEY_SIMPLEX, 0.6, COLOR_TEXT_BGR, 1, cv2.LINE_AA,
    )
    if subtitle:
        (tw, _), _ = cv2.getTextSize(title, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 1)
        cv2.putText(
            banner, subtitle, (8 + tw + 14, int(height * 0.68)),
            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (190, 190, 190), 1, cv2.LINE_AA,
        )
    return np.vstack([cv2.cvtColor(banner, cv2.COLOR_BGR2RGB), frame_rgb])


def side_by_side(
    left_rgb: np.ndarray,
    right_rgb: np.ndarray,
    *,
    gap: int = 6,
    gap_color: tuple[int, int, int] = (24, 24, 24),
) -> np.ndarray:
    """Join two frames horizontally, matching their heights."""
    lh, lw = left_rgb.shape[:2]
    rh, rw = right_rgb.shape[:2]
    target_h = max(lh, rh)
    if lh != target_h:
        left_rgb = cv2.resize(left_rgb, (max(1, int(round(lw * target_h / lh))), target_h))
    if rh != target_h:
        right_rgb = cv2.resize(right_rgb, (max(1, int(round(rw * target_h / rh))), target_h))
    divider = np.full((target_h, gap, 3), gap_color, np.uint8)
    return np.hstack([left_rgb, divider, right_rgb])


def placeholder_frame(width: int, height: int, text: str) -> np.ndarray:
    """A grey tile standing in for a frame that could not be decoded."""
    frame = np.full((max(1, height), max(1, width), 3), 30, np.uint8)
    cv2.putText(
        frame, text, (12, max(24, height // 2)),
        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1, cv2.LINE_AA,
    )
    return frame


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------

def has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def transcode_h264(src: str | Path, dst: str | Path) -> tuple[bool, str]:
    """Re-encode to browser-playable H.264 (yuv420p, faststart).

    OpenCV's bundled FFmpeg usually cannot *encode* H.264, so the first pass is
    written with mp4v and converted here. Returns ``(ok, message)``; when
    FFmpeg is absent the caller keeps the mp4v file and surfaces the warning.
    """
    if not has_ffmpeg():
        return False, (
            "FFmpeg not found: the MP4 is mp4v-encoded and may not play in the "
            "in-browser preview (it still downloads and opens in VLC/QuickTime). "
            "The Docker image ships FFmpeg, so this does not apply there."
        )
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", str(src),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
        "-movflags", "+faststart",
        str(dst),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, check=False)
    except Exception as exc:  # pragma: no cover - environment dependent
        return False, f"FFmpeg invocation failed: {exc!r}"
    if proc.returncode != 0 or not Path(dst).exists():
        return False, f"FFmpeg failed (exit {proc.returncode}): {proc.stderr.strip()[:400]}"
    return True, "re-encoded to H.264 (yuv420p, faststart)"


class AnnotatedVideoWriter:
    """Streaming MP4 writer: frames are encoded as they arrive, never buffered.

    Keeps memory flat regardless of clip length, which is what lets a long
    comparison run without holding every frame in RAM.
    """

    def __init__(self, out_path: str | Path, fps: float) -> None:
        self.out_path = Path(out_path)
        self.fps = max(1.0, float(fps)) if fps and fps > 0 else 1.0
        self._writer: Any = None
        self._size: tuple[int, int] | None = None
        self._tmpdir = Path(tempfile.mkdtemp(prefix="recog_vid_"))
        self._tmp = self._tmpdir / "raw.mp4"
        self.frames_written = 0
        self.messages: list[str] = []

    def write(self, frame_rgb: np.ndarray) -> None:
        bgr = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2BGR)
        height, width = bgr.shape[:2]
        if self._writer is None:
            self._size = (width, height)
            self._writer = cv2.VideoWriter(
                str(self._tmp), cv2.VideoWriter_fourcc(*"mp4v"), self.fps, self._size
            )
            if not self._writer.isOpened():
                raise RuntimeError(f"could not open a video writer for {self._tmp}")
        elif self._size != (width, height):
            # Frame geometry must stay constant for the whole stream.
            bgr = cv2.resize(bgr, self._size)
        self._writer.write(bgr)
        self.frames_written += 1

    def close(self) -> Path | None:
        """Finalise and return the playable MP4 (or None if nothing was written)."""
        if self._writer is not None:
            self._writer.release()
            self._writer = None
        try:
            if self.frames_written == 0:
                return None
            self.out_path.parent.mkdir(parents=True, exist_ok=True)
            ok, message = transcode_h264(self._tmp, self.out_path)
            self.messages.append(message)
            if not ok:
                shutil.copyfile(self._tmp, self.out_path)
            return self.out_path
        finally:
            self.cleanup()

    def cleanup(self) -> None:
        """Remove the intermediate mp4v file and its private temp directory."""
        if self._writer is not None:
            self._writer.release()
            self._writer = None
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def __enter__(self) -> "AnnotatedVideoWriter":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.cleanup()
