import io
import os
import tempfile
import warnings
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from .frontmatter import SourceError

LOGO_SOURCE = Path("site-assets/logo.png")
MAX_LOGO_BYTES = 20 * 1024 * 1024


def save_logo(project_root: Path, source) -> None:
    data = source.read(MAX_LOGO_BYTES + 1)
    if len(data) > MAX_LOGO_BYTES:
        raise SourceError("Logo image must be 20 MiB or smaller")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                image.verify()
            with Image.open(io.BytesIO(data)) as image:
                frame = ImageOps.exif_transpose(image)
                frame.seek(0)
                logo = frame.convert("RGBA")
                logo.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise SourceError(f"Unable to read logo image: {exc}") from exc
    destination = project_root / LOGO_SOURCE
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".png", delete=False) as handle:
            temporary = Path(handle.name)
        logo.save(temporary, format="PNG", optimize=True)
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def render_logo_assets(project_root: Path, output_dir: Path) -> bool:
    source = project_root / LOGO_SOURCE
    if not source.is_file():
        return False
    with Image.open(source) as image:
        logo = image.convert("RGBA")
    display = logo.copy()
    display.thumbnail((512, 512), Image.Resampling.LANCZOS)
    display.save(output_dir / "logo.webp", format="WEBP", quality=88, method=6)
    square = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    fitted = logo.copy()
    fitted.thumbnail((480, 480), Image.Resampling.LANCZOS)
    square.alpha_composite(fitted, ((512 - fitted.width) // 2, (512 - fitted.height) // 2))
    square.resize((32, 32), Image.Resampling.LANCZOS).save(output_dir / "favicon.png")
    square.resize((180, 180), Image.Resampling.LANCZOS).save(output_dir / "apple-touch-icon.png")
    square.save(output_dir / "favicon.ico", format="ICO", sizes=[(16, 16), (32, 32), (48, 48)])
    return True
