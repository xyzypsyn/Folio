import shutil
import subprocess
import tempfile
import warnings
from pathlib import Path

from PIL import Image, ImageOps
try:
    from pillow_heif import register_heif_opener
except ImportError:  # Optional in the system Python package.
    register_heif_opener = None

from .frontmatter import SourceError
from .limits import MAX_IMAGE_IMPORT_BYTES, MAX_PROCESSED_IMAGE_BYTES
from .parser import IMAGE_EXTENSIONS

try:
    import rawpy
except ImportError:  # pragma: no cover - installed from the project dependencies
    rawpy = None


CONVERTIBLE_IMAGE_EXTENSIONS = {
    ".avif",
    ".bmp",
    ".tif",
    ".tiff",
    ".heic",
    ".heif",
    ".mpo",
    ".dng",
}
IMAGE_EXTENSIONS_BY_FORMAT = {
    ".avif": {"AVIF", "HEIF"},
    ".bmp": {"BMP"},
    ".gif": {"GIF"},
    ".heic": {"HEIF"},
    ".heif": {"HEIF"},
    ".mpo": {"MPO"},
    ".jpeg": {"JPEG", "MPO"},
    ".jpg": {"JPEG", "MPO"},
    ".png": {"PNG"},
    ".tif": {"TIFF"},
    ".tiff": {"TIFF"},
    ".webp": {"WEBP"},
}
PRIMARY_IMAGE_EXTENSIONS = {".mpo", ".heic", ".heif"}
SUPPORTED_UPLOAD_EXTENSIONS = IMAGE_EXTENSIONS | CONVERTIBLE_IMAGE_EXTENSIONS
if rawpy is None:
    SUPPORTED_UPLOAD_EXTENSIONS = SUPPORTED_UPLOAD_EXTENSIONS - {".dng"}

if register_heif_opener is not None:
    register_heif_opener()


MAX_WEB_IMAGE_DIMENSION = 2048


def normalize_image(source: Path, destination_dir: Path) -> Path:
    extension = source.suffix.lower()
    if extension == ".dng" and rawpy is None:
        raise SourceError(
            f"{source}: DNG conversion is unavailable in this installation; "
            "it requires rawpy"
        )
    if extension not in SUPPORTED_UPLOAD_EXTENSIONS:
        raise SourceError(f"{source}: unsupported image format '{extension}'")
    if source.stat().st_size > MAX_IMAGE_IMPORT_BYTES:
        raise SourceError(
            f"{source}: image exceeds the {MAX_IMAGE_IMPORT_BYTES}-byte import limit"
        )
    if extension in {".heic", ".heif", ".avif"} and register_heif_opener is None:
        return _convert_heif_with_tool(source, destination_dir)
    try:
        if extension == ".dng":
            if rawpy is None:
                raise SourceError(
                    f"{source}: DNG conversion is unavailable; reinstall Folio dependencies"
                )
            with rawpy.imread(str(source)) as raw_image:
                rgb = raw_image.postprocess(
                    use_camera_wb=True,
                    output_color=rawpy.ColorSpace.sRGB,
                    output_bps=8,
                )
            converted = Image.fromarray(rgb)
            return _save_webp(source, destination_dir, converted)

        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(source) as image:
                image_format = image.format
                image.verify()
            if image_format not in IMAGE_EXTENSIONS_BY_FORMAT[extension]:
                actual_format = image_format or "unknown format"
                expected_formats = ", ".join(sorted(IMAGE_EXTENSIONS_BY_FORMAT[extension]))
                raise SourceError(
                    f"{source}: file contents are {actual_format}, "
                    f"but the {extension} extension requires {expected_formats}"
                )

            is_mpo = image_format == "MPO"
            with Image.open(source) as image:
                multi_frame = getattr(image, "n_frames", 1) > 1 and not is_mpo
                if multi_frame:
                    if extension == ".gif" and source.stat().st_size <= MAX_PROCESSED_IMAGE_BYTES:
                        return source
                    if extension == ".gif":
                        raise SourceError(
                            f"{source}: animated GIF exceeds the "
                            f"{MAX_PROCESSED_IMAGE_BYTES}-byte processed-image limit"
                        )
                    raise SourceError(
                        f"{source}: multi-frame images are not supported for conversion"
                    )
                if is_mpo or extension in PRIMARY_IMAGE_EXTENSIONS:
                    image.seek(0)
                needs_orientation = image.getexif().get(274, 1) not in (None, 1)
                converted = ImageOps.exif_transpose(image).copy()
            if (
                extension in IMAGE_EXTENSIONS
                and extension not in {".jpg", ".jpeg", ".webp"}
                and not is_mpo
                and not needs_orientation
                and source.stat().st_size <= MAX_PROCESSED_IMAGE_BYTES
                and max(converted.size) <= MAX_WEB_IMAGE_DIMENSION
            ):
                return source
    except SourceError:
        raise
    except Exception as exc:
        raise SourceError(f"{source}: unable to read image: {exc}") from exc

    return _save_webp(source, destination_dir, converted)


def _convert_heif_with_tool(source: Path, destination_dir: Path) -> Path:
    converter = shutil.which("heif-convert")
    if converter is None:
        decoder_package = (
            "libheif-plugin-aomdec"
            if source.suffix.lower() == ".avif"
            else "libheif-plugin-libde265"
        )
        raise SourceError(
            f"{source}: {source.suffix[1:].upper()} support needs pillow-heif "
            "or Ubuntu's libheif-examples and "
            f"{decoder_package} packages"
        )
    with tempfile.TemporaryDirectory(prefix="folio-heif-") as temporary:
        png = Path(temporary) / "decoded.png"
        try:
            result = subprocess.run(
                [converter, str(source), str(png)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SourceError(
                f"{source}: HEIC/HEIF/AVIF conversion failed: {exc}"
            ) from exc
        if result.returncode or not png.is_file():
            detail = (result.stderr or result.stdout).strip()[-1000:]
            raise SourceError(
                f"{source}: HEIC/HEIF/AVIF conversion failed"
                + (f": {detail}" if detail else "")
            )
        try:
            if png.stat().st_size > MAX_IMAGE_IMPORT_BYTES * 2:
                raise SourceError(f"{source}: decoded image is too large")
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(png) as image:
                    image.verify()
                with Image.open(png) as image:
                    if image.format != "PNG":
                        raise SourceError(
                            f"{source}: HEIF/AVIF decoder did not return a PNG image"
                        )
                    converted = ImageOps.exif_transpose(image).copy()
        except SourceError:
            raise
        except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
            raise SourceError(
                f"{source}: unable to read decoded HEIC/HEIF/AVIF image: {exc}"
            ) from exc
    return _save_webp(source, destination_dir, converted)


def _save_webp(source: Path, destination_dir: Path, converted: Image.Image) -> Path:
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / f"{source.stem}.webp"
    if max(converted.size) > MAX_WEB_IMAGE_DIMENSION:
        converted.thumbnail(
            (MAX_WEB_IMAGE_DIMENSION, MAX_WEB_IMAGE_DIMENSION),
            Image.Resampling.LANCZOS,
        )
    has_alpha = "A" in converted.getbands() or "transparency" in converted.info
    converted = converted.convert("RGBA" if has_alpha else "RGB")
    for quality in (88, 80, 72, 64, 56, 48):
        converted.save(
            destination,
            format="WEBP",
            quality=quality,
            method=6,
            lossless=False,
        )
        if destination.stat().st_size <= MAX_PROCESSED_IMAGE_BYTES:
            return destination

    resized = converted
    while max(resized.size) > 1024:
        width = max(1, int(resized.width * 0.85))
        height = max(1, int(resized.height * 0.85))
        resized = resized.resize((width, height), Image.Resampling.LANCZOS)
        resized.save(
            destination,
            format="WEBP",
            quality=72,
            method=6,
            lossless=False,
        )
        if destination.stat().st_size <= MAX_PROCESSED_IMAGE_BYTES:
            return destination

    destination.unlink(missing_ok=True)
    raise SourceError(
        f"{source}: converted image exceeds the "
        f"{MAX_PROCESSED_IMAGE_BYTES}-byte processed-image limit"
    )
