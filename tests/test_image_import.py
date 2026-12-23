import tempfile
import unittest
import subprocess
import random
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from src.frontmatter import SourceError
from src.image_import import normalize_image
from src.limits import MAX_DEPLOYED_FILE_BYTES, MAX_PROCESSED_IMAGE_BYTES


class ImageImportTests(unittest.TestCase):
    def test_asset_limit_matches_cloudflare_pages_25_mib(self) -> None:
        self.assertEqual(MAX_DEPLOYED_FILE_BYTES, 25 * 1024 * 1024)

    def test_processed_image_limit_is_five_mib(self) -> None:
        self.assertEqual(MAX_PROCESSED_IMAGE_BYTES, 5 * 1024 * 1024)

    def test_bmp_is_converted_to_webp(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "photo.bmp"
            Image.new("RGB", (4, 3), "navy").save(source)

            converted = normalize_image(source, root / "converted")

            self.assertEqual(converted.suffix, ".webp")
            with Image.open(converted) as image:
                self.assertEqual(image.format, "WEBP")
                self.assertEqual(image.size, (4, 3))

    def test_oversized_still_image_is_converted_within_output_limit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "photo.png"
            pixels = random.Random(41).randbytes(2200 * 1600 * 3)
            Image.frombytes("RGB", (2200, 1600), pixels).save(source, format="PNG")
            self.assertGreater(source.stat().st_size, MAX_PROCESSED_IMAGE_BYTES)

            converted = normalize_image(source, root / "converted")

            self.assertEqual(converted.suffix, ".webp")
            self.assertLessEqual(converted.stat().st_size, MAX_PROCESSED_IMAGE_BYTES)
            with Image.open(converted) as image:
                self.assertLessEqual(max(image.size), 2048)

    def test_rejects_mismatched_image_extension(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "photo.png"
            Image.new("RGB", (2, 2), "red").save(source, format="JPEG")

            with self.assertRaisesRegex(
                SourceError,
                r"file contents are JPEG, but the \.png extension requires PNG",
            ):
                normalize_image(source, root / "converted")

    def test_rejects_unreadable_oversized_image(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "large.png"
            with source.open("wb") as handle:
                handle.truncate(MAX_DEPLOYED_FILE_BYTES + 1)

            with self.assertRaisesRegex(
                SourceError,
                "unable to read image",
            ):
                normalize_image(source, root / "converted")

    def test_heic_uses_ubuntu_converter_when_python_binding_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "photo.heic"
            source.write_bytes(b"heic fixture passed to mocked converter")

            def convert(command, **_kwargs):
                Image.new("RGB", (5, 4), "blue").save(command[-1], format="PNG")
                return subprocess.CompletedProcess(command, 0, "", "")

            with (
                patch("src.image_import.register_heif_opener", None),
                patch("src.image_import.shutil.which", return_value="/usr/bin/heif-convert"),
                patch("src.image_import.subprocess.run", side_effect=convert) as run,
            ):
                converted = normalize_image(source, root / "converted")
            self.assertEqual(run.call_args.args[0][0], "/usr/bin/heif-convert")
            with Image.open(converted) as image:
                self.assertEqual(image.format, "WEBP")
                self.assertEqual(image.size, (5, 4))

    def test_avif_uses_ubuntu_converter_when_python_binding_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "photo.avif"
            source.write_bytes(b"AVIF fixture passed to mocked converter")

            def convert(command, **_kwargs):
                Image.new("RGB", (5, 4), "blue").save(command[-1], format="PNG")
                return subprocess.CompletedProcess(command, 0, "", "")

            with (
                patch("src.image_import.register_heif_opener", None),
                patch("src.image_import.shutil.which", return_value="/usr/bin/heif-convert"),
                patch("src.image_import.subprocess.run", side_effect=convert) as run,
            ):
                converted = normalize_image(source, root / "converted")
            self.assertEqual(run.call_args.args[0][0], "/usr/bin/heif-convert")
            self.assertEqual(run.call_args.args[0][1], str(source))
            with Image.open(converted) as image:
                self.assertEqual(image.format, "WEBP")
                self.assertEqual(image.size, (5, 4))

    def test_heic_reports_missing_decoder(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "photo.heic"
            source.write_bytes(b"fixture")
            with (
                patch("src.image_import.register_heif_opener", None),
                patch("src.image_import.shutil.which", return_value=None),
            ):
                with self.assertRaisesRegex(SourceError, "libheif-examples"):
                    normalize_image(source, source.parent / "converted")

    def test_avif_reports_its_missing_ubuntu_decoder_package(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "photo.avif"
            source.write_bytes(b"fixture")
            with (
                patch("src.image_import.register_heif_opener", None),
                patch("src.image_import.shutil.which", return_value=None),
            ):
                with self.assertRaisesRegex(SourceError, "libheif-plugin-aomdec"):
                    normalize_image(source, source.parent / "converted")

    def test_dng_without_rawpy_reports_that_package_capability_is_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "camera.dng"
            source.write_bytes(b"DNG fixture")
            with patch("src.image_import.rawpy", None):
                with self.assertRaisesRegex(SourceError, "DNG conversion is unavailable.*rawpy"):
                    normalize_image(source, source.parent / "converted")


if __name__ == "__main__":
    unittest.main()
