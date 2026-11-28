"""e-Okul fotoğraf doğrulama, akıllı kırpma ve JPEG dönüştürme çekirdeği."""

from __future__ import annotations

import io
import os
import re
import sys
from dataclasses import dataclass
from typing import Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageOps

SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}

DEFAULT_WIDTH = 133
DEFAULT_HEIGHT = 171
DEFAULT_DPI = 300
DEFAULT_MIN_KB = 20
DEFAULT_MAX_KB = 150

CROP_AUTO_FACE = "auto_face"
CROP_TOP_CENTER = "top_center"
CROP_CENTER = "center"
CROP_PAD_WHITE = "pad_white"
CROP_STRETCH = "stretch"

NAME_KEEP = "keep"
NAME_SCHOOL_NO = "school_no"

_CASCADE_CACHE: Optional[cv2.CascadeClassifier] = None


@dataclass
class ConvertSettings:
    width: int = DEFAULT_WIDTH
    height: int = DEFAULT_HEIGHT
    dpi: int = DEFAULT_DPI
    min_kb: int = DEFAULT_MIN_KB
    max_kb: int = DEFAULT_MAX_KB
    crop_mode: str = CROP_AUTO_FACE
    naming_mode: str = NAME_KEEP
    preserve_subfolders: bool = True
    skip_blank_images: bool = False
    save_report: bool = True


@dataclass
class ImageInspection:
    path: str
    rel_folder: str
    filename: str
    file_size_bytes: int
    real_format: str
    is_fake_jpg: bool
    width: int
    height: int
    dpi: Tuple[int, int]
    mode: str
    is_blank: bool
    face_box: Optional[Tuple[int, int, int, int]]  # (x, y, w, h)
    error: Optional[str] = None


@dataclass
class ConversionResult:
    source_path: str
    target_path: Optional[str]
    target_filename: str
    jpeg_bytes: Optional[bytes]
    output_size_bytes: int
    width: int
    height: int
    dpi: int
    is_blank: bool
    face_detected: bool
    used_comment_padding: bool
    skipped: bool = False
    error: Optional[str] = None


def resource_path(relative_path: str) -> str:
    """Resolve resource path for both dev runs and PyInstaller onefile bundles."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    candidate = os.path.join(base, relative_path)
    if os.path.exists(candidate):
        return candidate
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), relative_path)


def get_face_cascade() -> Optional[cv2.CascadeClassifier]:
    """Load OpenCV frontal face Haar cascade safely even on non-ASCII Windows paths."""
    global _CASCADE_CACHE
    if _CASCADE_CACHE is not None:
        return _CASCADE_CACHE

    candidates = [
        resource_path(os.path.join("assets", "haarcascade_frontalface_default.xml")),
        resource_path("haarcascade_frontalface_default.xml"),
    ]
    if hasattr(cv2, "data") and hasattr(cv2.data, "haarcascades"):
        candidates.append(
            os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
        )

    for path in candidates:
        if path and os.path.isfile(path):
            clf = cv2.CascadeClassifier(path)
            if not clf.empty():
                _CASCADE_CACHE = clf
                return clf
            # Fallback for non-ASCII paths on Windows: load XML into memory
            try:
                with open(path, "r", encoding="utf-8") as f:
                    xml_data = f.read()
                fs = cv2.FileStorage(
                    xml_data, cv2.FILE_STORAGE_READ | cv2.FILE_STORAGE_MEMORY
                )
                if fs.isOpened():
                    clf2 = cv2.CascadeClassifier()
                    if clf2.read(fs.getFirstTopLevelNode()) and not clf2.empty():
                        fs.release()
                        _CASCADE_CACHE = clf2
                        return clf2
                    fs.release()
            except Exception:
                pass
    return None


def detect_magic_format(path: str) -> str:
    """Detect real binary image format from magic header bytes."""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError:
        return "BİLİNMİYOR"

    if head.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if head.startswith(b"BM"):
        return "BMP"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "WEBP"
    if head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
        return "GIF"
    if head.startswith(b"II*\x00") or head.startswith(b"MM\x00*"):
        return "TIFF"
    return "DİĞER"


def open_normalized_rgb(path: str) -> Tuple[Image.Image, Tuple[int, int], str]:
    """Open image, apply EXIF orientation, composite transparency on white, return RGB."""
    with Image.open(path) as im:
        orig_mode = im.mode
        raw_dpi = im.info.get("dpi", (96, 96))
        try:
            dpi = (int(round(raw_dpi[0])), int(round(raw_dpi[1])))
        except Exception:
            dpi = (96, 96)

        im = ImageOps.exif_transpose(im)

        if im.mode in ("RGBA", "LA") or (
            im.mode == "P" and "transparency" in im.info
        ):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            rgb = bg
        else:
            rgb = im.convert("RGB")
        rgb.load()
        return rgb, dpi, orig_mode


def detect_largest_face(rgb: Image.Image) -> Optional[Tuple[int, int, int, int]]:
    """Detect largest frontal face using OpenCV Haar Cascade."""
    cascade = get_face_cascade()
    if cascade is None:
        return None

    arr = np.array(rgb)
    h, w = arr.shape[:2]
    if w < 40 or h < 40:
        return None

    # Downscale huge images for fast, consistent detection
    scale = 1.0
    max_dim = max(w, h)
    if max_dim > 900:
        scale = 900.0 / max_dim
        work = cv2.resize(
            arr,
            (int(round(w * scale)), int(round(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = arr

    gray = cv2.cvtColor(work, cv2.COLOR_RGB2GRAY)
    min_side = min(work.shape[:2])
    min_face = max(24, int(min_side * 0.06))

    # 1) Try standard grayscale first (best for bright/white studio & wall backgrounds)
    faces = cascade.detectMultiScale(
        gray,
        scaleFactor=1.08,
        minNeighbors=5,
        minSize=(min_face, min_face),
    )
    # 2) Fallback: local CLAHE contrast enhancement (handles shadows/backlighting)
    if len(faces) == 0:
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        gray_clahe = clahe.apply(gray)
        faces = cascade.detectMultiScale(
            gray_clahe,
            scaleFactor=1.08,
            minNeighbors=4,
            minSize=(min_face, min_face),
        )
    # 3) Final fallback: relaxed threshold with histogram equalization
    if len(faces) == 0:
        gray_eq = cv2.equalizeHist(gray)
        faces = cascade.detectMultiScale(
            gray_eq,
            scaleFactor=1.1,
            minNeighbors=3,
            minSize=(max(24, int(min_side * 0.05)),) * 2,
        )
    if len(faces) == 0:
        return None

    # Pick largest face area
    fx, fy, fw, fh = max(faces, key=lambda b: int(b[2]) * int(b[3]))
    if scale != 1.0:
        fx = int(round(fx / scale))
        fy = int(round(fy / scale))
        fw = int(round(fw / scale))
        fh = int(round(fh / scale))
    return (int(fx), int(fy), int(fw), int(fh))


def is_blank_image(rgb: Image.Image) -> bool:
    """Return True if image is completely blank/uniform (e.g. pure white)."""
    arr = np.array(rgb)
    return bool(arr.std() < 5.0)


def inspect_image(path: str, root_folder: Optional[str] = None) -> ImageInspection:
    """Inspect an image file for format, dimensions, blankness, and face presence."""
    filename = os.path.basename(path)
    if root_folder:
        rel_dir = os.path.relpath(os.path.dirname(path), root_folder)
        rel_folder = "" if rel_dir == "." else rel_dir
    else:
        rel_folder = ""

    ext = os.path.splitext(filename)[1].lower()
    real_fmt = detect_magic_format(path)
    is_fake_jpg = ext in (".jpg", ".jpeg") and real_fmt != "JPEG"

    try:
        file_size = os.path.getsize(path)
        rgb, dpi, orig_mode = open_normalized_rgb(path)
        blank = is_blank_image(rgb)
        face = None if blank else detect_largest_face(rgb)
        return ImageInspection(
            path=path,
            rel_folder=rel_folder,
            filename=filename,
            file_size_bytes=file_size,
            real_format=real_fmt,
            is_fake_jpg=is_fake_jpg,
            width=rgb.width,
            height=rgb.height,
            dpi=dpi,
            mode=orig_mode,
            is_blank=blank,
            face_box=face,
        )
    except Exception as exc:
        return ImageInspection(
            path=path,
            rel_folder=rel_folder,
            filename=filename,
            file_size_bytes=os.path.getsize(path) if os.path.exists(path) else 0,
            real_format=real_fmt,
            is_fake_jpg=is_fake_jpg,
            width=0,
            height=0,
            dpi=(0, 0),
            mode="?",
            is_blank=False,
            face_box=None,
            error=str(exc),
        )


def _crop_to_aspect(
    rgb: Image.Image, target_w: int, target_h: int, vertical_anchor: float
) -> Image.Image:
    """Crop image to target aspect ratio. vertical_anchor: 0.0=top, 0.5=center."""
    src_w, src_h = rgb.size
    target_ratio = target_w / target_h
    src_ratio = src_w / src_h

    if abs(src_ratio - target_ratio) < 0.005:
        return rgb

    if src_ratio > target_ratio:
        new_w = int(round(src_h * target_ratio))
        left = (src_w - new_w) // 2
        return rgb.crop((left, 0, left + new_w, src_h))
    else:
        new_h = int(round(src_w / target_ratio))
        max_top = src_h - new_h
        top = int(round(max_top * vertical_anchor))
        top = max(0, min(max_top, top))
        return rgb.crop((0, top, src_w, top + new_h))


def _crop_face_passport(
    rgb: Image.Image,
    target_w: int,
    target_h: int,
    face_box: Optional[Tuple[int, int, int, int]],
) -> Image.Image:
    """Smart passport framing centered on detected face with head & shoulder margins."""
    src_w, src_h = rgb.size
    target_ratio = target_w / target_h
    src_ratio = src_w / src_h

    if face_box is None:
        return _crop_to_aspect(rgb, target_w, target_h, vertical_anchor=0.18)

    fx, fy, fw, fh = face_box

    # If the source image is ALREADY an accurately proportioned vesikalik/portrait
    # where the face already fills a standard passport fraction (>= 42% of width),
    # avoid zooming in unnecessarily and preserve the clean studio crop.
    if abs(src_ratio - target_ratio) <= 0.03 and (fw / src_w) >= 0.42:
        return rgb

    # Classic passport proportions:
    # - Face height is ~43% of total frame height
    # - Space above face box (hair + top margin) is ~42% of face height
    # - Face center aligned horizontally
    desired_h = fh / 0.43
    desired_w = desired_h * target_ratio

    # Clamp crop box to fit inside source dimensions while keeping exact aspect ratio
    if desired_w > src_w:
        desired_w = float(src_w)
        desired_h = desired_w / target_ratio
    if desired_h > src_h:
        desired_h = float(src_h)
        desired_w = desired_h * target_ratio

    crop_w = max(1, int(round(desired_w)))
    crop_h = max(1, int(round(desired_h)))

    face_cx = fx + fw / 2.0
    left = int(round(face_cx - crop_w / 2.0))
    top = int(round(fy - fh * 0.42))

    # Clamp within image bounds
    left = max(0, min(src_w - crop_w, left))
    top = max(0, min(src_h - crop_h, top))

    return rgb.crop((left, top, left + crop_w, top + crop_h))


def frame_image(
    rgb: Image.Image,
    settings: ConvertSettings,
    face_box: Optional[Tuple[int, int, int, int]] = None,
) -> Image.Image:
    """Apply selected framing/crop mode and resize to target dimensions."""
    tw, th = settings.width, settings.height
    mode = settings.crop_mode

    if mode == CROP_STRETCH:
        return rgb.resize((tw, th), Image.Resampling.LANCZOS)

    if mode == CROP_PAD_WHITE:
        contained = ImageOps.contain(rgb, (tw, th), method=Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (tw, th), (255, 255, 255))
        x = (tw - contained.width) // 2
        y = (th - contained.height) // 2
        canvas.paste(contained, (x, y))
        return canvas

    if mode == CROP_CENTER:
        cropped = _crop_to_aspect(rgb, tw, th, vertical_anchor=0.5)
    elif mode == CROP_TOP_CENTER:
        cropped = _crop_to_aspect(rgb, tw, th, vertical_anchor=0.16)
    else:  # CROP_AUTO_FACE
        cropped = _crop_face_passport(rgb, tw, th, face_box)

    if cropped.size == (tw, th):
        return cropped
    return cropped.resize((tw, th), Image.Resampling.LANCZOS)


def encode_eokul_jpeg(
    rgb: Image.Image, settings: ConvertSettings
) -> Tuple[bytes, bool]:
    """Encode RGB image as genuine baseline JPEG compliant with e-Okul KB & DPI rules."""
    min_bytes = settings.min_kb * 1024 + 512  # +0.5 KiB safety margin above min_kb
    max_bytes = settings.max_kb * 1024
    dpi_tuple = (settings.dpi, settings.dpi)

    buf = io.BytesIO()
    rgb.save(
        buf,
        format="JPEG",
        quality=100,
        subsampling=0,
        progressive=False,
        optimize=False,
        dpi=dpi_tuple,
    )
    data = buf.getvalue()

    # If file exceeds max_bytes, step down JPEG quality smoothly
    q = 99
    while len(data) > max_bytes and q >= 50:
        buf = io.BytesIO()
        rgb.save(
            buf,
            format="JPEG",
            quality=q,
            subsampling=0 if q >= 94 else 2,
            progressive=False,
            optimize=False,
            dpi=dpi_tuple,
        )
        data = buf.getvalue()
        q -= 1

    # If file is below min_bytes (e.g. blank white or ultra-flat image),
    # embed a standard ITU-T T.81 JPEG COM (0xFF 0xFE) comment segment.
    padded = False
    if len(data) < min_bytes and min_bytes <= max_bytes:
        padded = True
        deficit = min_bytes - len(data)
        prefix = f"e-Okul {settings.width}x{settings.height} {settings.dpi}DPI ".encode(
            "ascii"
        )
        pad_len = max(0, deficit - len(prefix) + 16)
        # Single JPEG COM marker holds up to 65,531 payload bytes
        pad_len = min(pad_len, 65000 - len(prefix))
        comment = prefix + (b" " * pad_len)
        buf = io.BytesIO()
        rgb.save(
            buf,
            format="JPEG",
            quality=100,
            subsampling=0,
            progressive=False,
            optimize=False,
            dpi=dpi_tuple,
            comment=comment,
        )
        data = buf.getvalue()

    return data, padded


def compute_target_filename(original_filename: str, naming_mode: str) -> str:
    """Determine output .jpg filename based on naming mode."""
    stem = os.path.splitext(original_filename)[0].strip()
    if naming_mode == NAME_SCHOOL_NO:
        m = re.match(r"^(\d+)\b", stem)
        if m:
            return f"{m.group(1)}.jpg"
    return f"{stem}.jpg"


def convert_single_image(
    source_path: str,
    settings: ConvertSettings,
    output_dir: Optional[str] = None,
    rel_folder: str = "",
    write_disk: bool = True,
    precomputed_face: Optional[Tuple[int, int, int, int]] = None,
    use_precomputed_face: bool = False,
) -> ConversionResult:
    """Convert one image in memory and optionally write it to output_dir."""
    orig_fn = os.path.basename(source_path)
    target_fn = compute_target_filename(orig_fn, settings.naming_mode)

    try:
        rgb, _, _ = open_normalized_rgb(source_path)
        blank = is_blank_image(rgb)
        if blank and settings.skip_blank_images and write_disk:
            return ConversionResult(
                source_path=source_path,
                target_path=None,
                target_filename=target_fn,
                jpeg_bytes=None,
                output_size_bytes=0,
                width=settings.width,
                height=settings.height,
                dpi=settings.dpi,
                is_blank=True,
                face_detected=False,
                used_comment_padding=False,
                skipped=True,
            )

        if blank:
            face_box = None
        elif use_precomputed_face:
            face_box = precomputed_face
        elif settings.crop_mode == CROP_AUTO_FACE:
            face_box = detect_largest_face(rgb)
        else:
            face_box = None

        framed = frame_image(rgb, settings, face_box)
        jpeg_bytes, padded = encode_eokul_jpeg(framed, settings)

        target_path = None
        if write_disk and output_dir:
            dest_folder = (
                os.path.join(output_dir, rel_folder)
                if (settings.preserve_subfolders and rel_folder)
                else output_dir
            )
            os.makedirs(dest_folder, exist_ok=True)
            candidate = os.path.join(dest_folder, target_fn)

            # Avoid silently overwriting colliding numbers when flattening folders
            if (
                not settings.preserve_subfolders
                and os.path.exists(candidate)
                and os.path.abspath(candidate) != os.path.abspath(source_path)
            ):
                base, ext = os.path.splitext(target_fn)
                safe_prefix = re.sub(r"[^\w\-]+", "_", rel_folder).strip("_")
                if safe_prefix:
                    candidate = os.path.join(dest_folder, f"{base}_{safe_prefix}{ext}")
                    target_fn = os.path.basename(candidate)
                idx = 2
                while os.path.exists(candidate):
                    candidate = os.path.join(dest_folder, f"{base}_{idx}{ext}")
                    target_fn = os.path.basename(candidate)
                    idx += 1

            with open(candidate, "wb") as f:
                f.write(jpeg_bytes)
            target_path = candidate

        return ConversionResult(
            source_path=source_path,
            target_path=target_path,
            target_filename=target_fn,
            jpeg_bytes=jpeg_bytes,
            output_size_bytes=len(jpeg_bytes),
            width=settings.width,
            height=settings.height,
            dpi=settings.dpi,
            is_blank=blank,
            face_detected=face_box is not None,
            used_comment_padding=padded,
        )
    except Exception as exc:
        return ConversionResult(
            source_path=source_path,
            target_path=None,
            target_filename=target_fn,
            jpeg_bytes=None,
            output_size_bytes=0,
            width=0,
            height=0,
            dpi=0,
            is_blank=False,
            face_detected=False,
            used_comment_padding=False,
            error=str(exc),
        )


def collect_image_files(
    paths: list[str], include_subfolders: bool = True
) -> list[Tuple[str, str]]:
    """Collect (file_path, rel_folder) tuples from dropped/selected files and folders."""
    collected: list[Tuple[str, str]] = []
    seen: set[str] = set()
    dir_inputs = [os.path.abspath(p) for p in paths if os.path.isdir(os.path.abspath(p))]
    multi_dir = len(dir_inputs) > 1

    for p in paths:
        norm = os.path.abspath(p)
        if os.path.isfile(norm):
            ext = os.path.splitext(norm)[1].lower()
            if ext in SUPPORTED_EXTENSIONS and norm not in seen:
                seen.add(norm)
                collected.append((norm, ""))
        elif os.path.isdir(norm):
            root_label = os.path.basename(norm) if multi_dir else ""
            if include_subfolders:
                for dirpath, dirnames, filenames in os.walk(norm):
                    # Skip our own output folder if user selects a parent folder containing it
                    dirnames[:] = sorted(
                        d for d in dirnames if d.lower() != "eokul_hazir"
                    )
                    rel = os.path.relpath(dirpath, norm)
                    if rel == ".":
                        rel = root_label
                    elif root_label:
                        rel = os.path.join(root_label, rel)
                    for fn in sorted(filenames):
                        ext = os.path.splitext(fn)[1].lower()
                        if ext in SUPPORTED_EXTENSIONS:
                            fp = os.path.abspath(os.path.join(dirpath, fn))
                            if fp not in seen:
                                seen.add(fp)
                                collected.append((fp, rel))
            else:
                for fn in sorted(os.listdir(norm)):
                    fp = os.path.abspath(os.path.join(norm, fn))
                    ext = os.path.splitext(fn)[1].lower()
                    if os.path.isfile(fp) and ext in SUPPORTED_EXTENSIONS and fp not in seen:
                        seen.add(fp)
                        collected.append((fp, root_label))

    return collected


def write_blank_report(
    output_dir: str,
    total: int,
    blanks: list[Tuple[str, str]],
    errors: list[Tuple[str, str, str]],
    skipped_blanks: bool,
) -> str:
    """Write a UTF-8-SIG Turkish report listing blank and failed images."""
    os.makedirs(output_dir, exist_ok=True)
    report_path = os.path.join(output_dir, "eOkul_Raporu.txt")
    lines = [
        "Elazığ Gazi MTAL — e-Okul Fotoğraf Küçültme ve Hazırlama Raporu",
        "Hazırlayan: MKAVAKLI-2026",
        "=" * 64,
        f"Toplam işlenen fotoğraf : {total}",
        f"Boş (bembeyaz) tespit   : {len(blanks)}",
        f"Hatalı dosya            : {len(errors)}",
        "",
    ]
    if blanks:
        note = (
            "Aşağıdaki fotoğraflar tamamen beyaz (boş) olduğu için ÇIKTIYA DAHİL EDİLMEDİ:"
            if skipped_blanks
            else "Aşağıdaki fotoğraflar tamamen beyaz (boş) olarak tespit edildi (dönüştürülerek eklendi):"
        )
        lines.append(note)
        for idx, (folder, fn) in enumerate(blanks, 1):
            prefix = f"{folder} | " if folder else ""
            lines.append(f"  {idx:2d}. {prefix}{fn}")
        lines.append("")
    else:
        lines.append("Boş (bembeyaz) fotoğraf tespit edilmedi.")
        lines.append("")

    if errors:
        lines.append("Hata oluşan dosyalar:")
        for idx, (folder, fn, err) in enumerate(errors, 1):
            prefix = f"{folder} | " if folder else ""
            lines.append(f"  {idx:2d}. {prefix}{fn} -> {err}")
        lines.append("")

    with open(report_path, "w", encoding="utf-8-sig") as f:
        f.write("\n".join(lines))
    return report_path
