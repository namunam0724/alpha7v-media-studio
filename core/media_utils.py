"""Media metadata extraction and thumbnail generation utilities (Sony Alpha 7V friendly)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from PIL import ExifTags, Image, ImageOps

try:
    import cv2  # type: ignore
except ImportError:
    cv2 = None

try:
    import rawpy  # type: ignore
except ImportError:
    rawpy = None

try:
    import pillow_heif  # type: ignore
    pillow_heif.register_heif_opener()
except ImportError:
    pass


PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".arw", ".hif", ".heif", ".png", ".tif", ".tiff"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mxf", ".mts", ".m2ts"}
ALL_MEDIA_EXTENSIONS = PHOTO_EXTENSIONS | VIDEO_EXTENSIONS

DEFAULT_THUMB_DIR = Path.home() / ".alpha7v_manager" / "thumbs"


def is_photo(path: Path) -> bool:
    return path.suffix.lower() in PHOTO_EXTENSIONS


def is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTENSIONS


def is_supported_media(path: Path) -> bool:
    return path.suffix.lower() in ALL_MEDIA_EXTENSIONS


def compute_fast_hash(file_path: Path, chunk_size: int = 65536) -> str:
    """Computes a fast partial SHA-256 hash (head + tail + size) for duplicate detection."""
    size = file_path.stat().st_size
    h = hashlib.sha256()
    h.update(str(size).encode("utf-8"))
    with open(file_path, "rb") as f:
        head = f.read(chunk_size)
        h.update(head)
        if size > chunk_size * 2:
            f.seek(max(0, size - chunk_size))
            h.update(f.read(chunk_size))
    return h.hexdigest()


def _parse_exif_datetime(raw_dt: Any) -> Optional[datetime]:
    if not raw_dt:
        return None
    text = str(raw_dt).strip().replace("\x00", "")
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    return None


def _format_exposure(val: Any) -> str:
    try:
        f = float(val)
        if f <= 0:
            return ""
        if f < 1.0:
            denom = round(1.0 / f)
            return f"1/{denom}s"
        return f"{f:.1f}s"
    except (TypeError, ValueError, ZeroDivisionError):
        return ""


def _format_aperture(val: Any) -> str:
    try:
        f = float(val)
        return f"f/{f:.1f}" if f > 0 else ""
    except (TypeError, ValueError):
        return ""


def _format_focal_length(val: Any) -> str:
    try:
        f = float(val)
        return f"{int(round(f))}mm" if f > 0 else ""
    except (TypeError, ValueError):
        return ""


def extract_embedded_jpeg_from_arw(arw_path: Path) -> Optional[bytes]:
    """Extracts the largest embedded JPEG preview from a Sony .ARW file without external RAW libs."""
    try:
        with open(arw_path, "rb") as f:
            data = f.read(15_000_000)
    except OSError:
        return None

    best_jpeg: Optional[bytes] = None
    pos = 0
    while True:
        start = data.find(b"\xff\xd8\xff", pos)
        if start == -1:
            break
        end = data.find(b"\xff\xd9", start + 3)
        if end == -1:
            break
        candidate = data[start : end + 2]
        if len(candidate) > 10_000:
            if best_jpeg is None or len(candidate) > len(best_jpeg):
                best_jpeg = candidate
        pos = end + 2
        if pos > 15_000_000:
            break
    return best_jpeg


def _find_sony_sidecar_xml(video_path: Path) -> Optional[Path]:
    """Finds Sony XAVC sidecar XML (e.g., C0001.MP4 -> C0001M01.XML)."""
    stem = video_path.stem
    candidates = [
        video_path.with_name(f"{stem}M01.XML"),
        video_path.with_name(f"{stem}M01.xml"),
        video_path.with_suffix(".XML"),
        video_path.with_suffix(".xml"),
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def _parse_sony_xml(xml_path: Path) -> dict[str, Any]:
    """Parses Sony XAVC sidecar XML for CreationDate, camera model, lens, and duration."""
    info: dict[str, Any] = {}
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
        for elem in root.iter():
            tag = elem.tag.split("}")[-1]
            if tag == "CreationDate" and "value" in elem.attrib:
                dt = _parse_exif_datetime(elem.attrib["value"])
                if dt:
                    info["shoot_dt"] = dt
            elif tag == "Device" and "modelName" in elem.attrib:
                info["camera_model"] = elem.attrib["modelName"]
            elif tag == "Lens" and "modelName" in elem.attrib:
                info["lens_model"] = elem.attrib["modelName"]
            elif tag == "VideoFrame" and "captureFps" in elem.attrib:
                info["fps"] = elem.attrib["captureFps"]
            elif tag == "Duration" and "value" in elem.attrib:
                try:
                    info["duration_frames"] = int(elem.attrib["value"])
                except ValueError:
                    pass
    except Exception:
        pass
    return info


def _probe_video_ffprobe(file_path: Path) -> dict[str, Any]:
    """Reads video resolution, duration, and creation_time via ffprobe CLI if installed."""
    info: dict[str, Any] = {}
    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(file_path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        data = json.loads(proc.stdout or "{}")
        fmt = data.get("format", {})
        if fmt.get("duration"):
            info["duration_sec"] = round(float(fmt["duration"]), 1)
        ct = fmt.get("tags", {}).get("creation_time")
        if ct:
            dt = _parse_exif_datetime(ct)
            if dt:
                info["shoot_dt"] = dt
        for stream in data.get("streams", []):
            if stream.get("codec_type") == "video":
                if stream.get("width"):
                    info["width"] = int(stream["width"])
                if stream.get("height"):
                    info["height"] = int(stream["height"])
                break
    except Exception:
        pass
    return info


def extract_metadata(file_path: Path) -> dict[str, Any]:
    """Extracts shooting date, camera/lens EXIF, dimensions, and duration."""
    stat = file_path.stat()
    mtime_dt = datetime.fromtimestamp(stat.st_mtime)
    ext = file_path.suffix.lower()
    media_type = "video" if ext in VIDEO_EXTENSIONS else "photo"

    meta: dict[str, Any] = {
        "file_path": str(file_path),
        "file_name": file_path.name,
        "file_ext": ext,
        "media_type": media_type,
        "file_size": stat.st_size,
        "shoot_dt": mtime_dt,
        "camera_model": "",
        "lens_model": "",
        "iso": "",
        "shutter_speed": "",
        "aperture": "",
        "focal_length": "",
        "width": 0,
        "height": 0,
        "duration_sec": 0.0,
    }

    if media_type == "photo":
        try:
            img_for_exif = None
            if ext == ".arw":
                jpeg_bytes = extract_embedded_jpeg_from_arw(file_path)
                if jpeg_bytes:
                    img_for_exif = Image.open(io.BytesIO(jpeg_bytes))
            if img_for_exif is None:
                img_for_exif = Image.open(file_path)

            with img_for_exif as img:
                meta["width"], meta["height"] = img.size
                exif = img.getexif()
                if exif:
                    tag_map = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
                    exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
                    if exif_ifd:
                        for k, v in exif_ifd.items():
                            tag_map[ExifTags.TAGS.get(k, k)] = v

                    dt = (
                        _parse_exif_datetime(tag_map.get("DateTimeOriginal"))
                        or _parse_exif_datetime(tag_map.get("DateTimeDigitized"))
                        or _parse_exif_datetime(tag_map.get("DateTime"))
                    )
                    if dt:
                        meta["shoot_dt"] = dt
                    if tag_map.get("Model"):
                        meta["camera_model"] = str(tag_map["Model"]).strip()
                    if tag_map.get("LensModel"):
                        meta["lens_model"] = str(tag_map["LensModel"]).strip()
                    if tag_map.get("ISOSpeedRatings"):
                        iso_val = tag_map["ISOSpeedRatings"]
                        if isinstance(iso_val, (tuple, list)):
                            iso_val = iso_val[0]
                        meta["iso"] = f"ISO {iso_val}"
                    if tag_map.get("ExposureTime"):
                        meta["shutter_speed"] = _format_exposure(tag_map["ExposureTime"])
                    if tag_map.get("FNumber"):
                        meta["aperture"] = _format_aperture(tag_map["FNumber"])
                    if tag_map.get("FocalLength"):
                        meta["focal_length"] = _format_focal_length(tag_map["FocalLength"])
        except Exception:
            pass
    else:
        xml_path = _find_sony_sidecar_xml(file_path)
        has_xml_dt = False
        if xml_path:
            xml_info = _parse_sony_xml(xml_path)
            if "shoot_dt" in xml_info:
                meta["shoot_dt"] = xml_info["shoot_dt"]
                has_xml_dt = True
            if "camera_model" in xml_info:
                meta["camera_model"] = xml_info["camera_model"]
            if "lens_model" in xml_info:
                meta["lens_model"] = xml_info["lens_model"]

        if cv2 is not None:
            try:
                cap = cv2.VideoCapture(str(file_path))
                if cap.isOpened():
                    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
                    frames = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                    meta["width"] = w
                    meta["height"] = h
                    if fps > 0 and frames > 0:
                        meta["duration_sec"] = round(frames / fps, 1)
                cap.release()
            except Exception:
                pass
        else:
            probe = _probe_video_ffprobe(file_path)
            if probe.get("width"):
                meta["width"] = probe["width"]
            if probe.get("height"):
                meta["height"] = probe["height"]
            if probe.get("duration_sec"):
                meta["duration_sec"] = probe["duration_sec"]
            if not has_xml_dt and probe.get("shoot_dt"):
                meta["shoot_dt"] = probe["shoot_dt"]

    shoot_dt: datetime = meta.pop("shoot_dt")
    meta["shoot_date"] = shoot_dt.strftime("%Y-%m-%d")
    meta["shoot_datetime"] = shoot_dt.strftime("%Y-%m-%d %H:%M:%S")
    return meta


def generate_thumbnail(
    file_path: Path,
    thumb_dir: Optional[Path] = None,
    max_size: tuple[int, int] = (420, 420),
) -> str:
    """Generates and caches a JPEG thumbnail, returning its file path."""
    target_dir = thumb_dir or DEFAULT_THUMB_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.md5(str(file_path).encode("utf-8")).hexdigest()
    out_path = target_dir / f"{key}.jpg"

    if out_path.exists():
        return str(out_path)

    ext = file_path.suffix.lower()
    try:
        if ext in PHOTO_EXTENSIONS:
            img: Optional[Image.Image] = None
            if ext == ".arw":
                jpeg_bytes = extract_embedded_jpeg_from_arw(file_path)
                if jpeg_bytes:
                    img = Image.open(io.BytesIO(jpeg_bytes))
                elif rawpy is not None:
                    with rawpy.imread(str(file_path)) as raw:
                        rgb = raw.postprocess(half_size=True, use_camera_wb=True)
                        img = Image.fromarray(rgb)
            if img is None:
                img = Image.open(file_path)

            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.thumbnail(max_size, Image.Resampling.LANCZOS)
            img.save(out_path, "JPEG", quality=85)
            return str(out_path)

        elif ext in VIDEO_EXTENSIONS:
            if cv2 is not None:
                cap = cv2.VideoCapture(str(file_path))
                if cap.isOpened():
                    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                    target_frame = min(30, max(0, total_frames // 10))
                    if target_frame > 0:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)
                    ok, frame = cap.read()
                    cap.release()
                    if ok and frame is not None:
                        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                        img = Image.fromarray(rgb)
                        img.thumbnail(max_size, Image.Resampling.LANCZOS)
                        img.save(out_path, "JPEG", quality=85)
                        return str(out_path)
                cap.release()

            # Lightweight ffmpeg CLI fallback (used in standalone binary builds)
            try:
                subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-ss",
                        "00:00:01",
                        "-i",
                        str(file_path),
                        "-vframes",
                        "1",
                        "-vf",
                        f"scale={max_size[0]}:-1",
                        str(out_path),
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                    check=True,
                )
                if out_path.exists():
                    return str(out_path)
            except Exception:
                pass
    except Exception:
        pass

    return ""


def load_preview_image(file_path: Path, max_dim: int = 2000) -> Optional[Image.Image]:
    """Loads a high-res PIL Image for Loupe view (supports JPG, HIF, ARW)."""
    ext = file_path.suffix.lower()
    try:
        if ext == ".arw":
            jpeg_bytes = extract_embedded_jpeg_from_arw(file_path)
            if jpeg_bytes:
                img = Image.open(io.BytesIO(jpeg_bytes))
                img = ImageOps.exif_transpose(img)
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                return img
            if rawpy is not None:
                with rawpy.imread(str(file_path)) as raw:
                    rgb = raw.postprocess(use_camera_wb=True)
                    img = Image.fromarray(rgb)
                    img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                    return img
        elif ext in PHOTO_EXTENSIONS:
            img = Image.open(file_path)
            img = ImageOps.exif_transpose(img)
            img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            return img
    except Exception:
        return None
    return None
