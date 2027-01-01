"""Unit tests for the core PNG conversion engine."""

from __future__ import annotations

import io
import os
import struct
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pillow_heif
import pytest
import rawpy
from PIL import Image, ImageCms
from PIL.ExifTags import IFD

from format_photo.config.models import (
    CollisionPolicy,
    ColorSpace,
    ImageConfig,
    MetadataPolicy,
    ResizeConfig,
)
from format_photo.core import (
    ImageCategory,
    ImageDecodeError,
    PngImageConverter,
    decode_image,
    ensure_heif_registered,
    normalize_image,
    scan_folder,
    sniff_image_category,
)
from format_photo.queue.contracts import EventKind, ProgressEvent, ProgressEventBus

_EXIF_MAKE_TAG = 271
_EXIF_ORIENTATION_TAG = 274
_EXIF_GPS_IFD_TAG = 34853


def _build_exif_bytes(
    *,
    orientation: int | None = None,
    make: str | None = None,
    include_gps: bool = False,
) -> bytes:
    exif = Image.Exif()
    if orientation is not None:
        exif[_EXIF_ORIENTATION_TAG] = orientation
    if make is not None:
        exif[_EXIF_MAKE_TAG] = make
    if include_gps:
        gps_ifd = exif.get_ifd(IFD.GPSInfo)
        gps_ifd[1] = "S"
        gps_ifd[2] = (23.0, 33.0, 0.0)
        exif[_EXIF_GPS_IFD_TAG] = gps_ifd
    return exif.tobytes()


def _create_rgb_image(
    size: tuple[int, int] = (20, 10),
    color: tuple[int, int, int] = (12, 120, 220),
) -> Image.Image:
    return Image.new("RGB", size, color=color)


def _create_srgb_icc_bytes() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


class TestScanFolder:
    def test_non_recursive_sorted_and_ignores_non_images(self, tmp_path: Path) -> None:
        (tmp_path / "B_photo.JPG").write_bytes(b"img")
        (tmp_path / "a_photo.png").write_bytes(b"img")
        (tmp_path / "notes.txt").write_text("ignore me", encoding="utf-8")
        (tmp_path / "fake_dir.jpg").mkdir()
        nested = tmp_path / "nested"
        nested.mkdir()
        (nested / "deep.heic").write_bytes(b"img")

        items = scan_folder(tmp_path, recursive=False)
        assert [item.path.name for item in items] == ["a_photo.png", "B_photo.JPG"]
        assert [item.extension for item in items] == [".png", ".jpg"]
        assert [item.category for item in items] == [
            ImageCategory.STANDARD,
            ImageCategory.STANDARD,
        ]
        assert all(item.size_bytes == 3 for item in items)

    def test_recursive_finds_nested_images(self, tmp_path: Path) -> None:
        (tmp_path / "top.jpg").write_bytes(b"1234")
        sub = tmp_path / "sub" / "inner"
        sub.mkdir(parents=True)
        (sub / "raw.ARW").write_bytes(b"12345")
        (sub / "phone.HEIC").write_bytes(b"123456")
        (sub / "readme.md").write_text("skip", encoding="utf-8")

        items = scan_folder(tmp_path, recursive=True)
        assert [item.path.name for item in items] == ["phone.HEIC", "raw.ARW", "top.jpg"]
        assert [item.category for item in items] == [
            ImageCategory.HEIF,
            ImageCategory.RAW,
            ImageCategory.STANDARD,
        ]

    def test_emits_scan_events_with_utc_timestamps(self, tmp_path: Path) -> None:
        (tmp_path / "one.jpg").write_bytes(b"a")
        (tmp_path / "two.png").write_bytes(b"b")
        events: list[ProgressEvent] = []
        bus = ProgressEventBus()
        bus.subscribe(events.append)

        results = scan_folder(tmp_path, event_bus=bus)
        assert len(results) == 2
        assert [e.kind for e in events] == [
            EventKind.FOLDER_SCAN_STARTED,
            EventKind.FOLDER_SCAN_PROGRESS,
            EventKind.FOLDER_SCAN_PROGRESS,
            EventKind.FOLDER_SCAN_COMPLETED,
        ]
        assert events[0].total == 2
        assert events[1].current == 1
        assert events[1].total == 2
        assert events[1].path == tmp_path / "one.jpg"
        assert events[2].current == 2
        assert events[2].total == 2
        assert events[2].path == tmp_path / "two.png"
        assert events[3].current == 2
        assert events[3].total == 2
        assert all(e.timestamp.tzinfo is not None for e in events)

    def test_missing_directory_and_file_path_errors(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            scan_folder(tmp_path / "does_not_exist")

        file_path = tmp_path / "single.png"
        file_path.write_bytes(b"x")
        with pytest.raises(NotADirectoryError):
            scan_folder(file_path)

    def test_skips_unreadable_entries_on_oserror(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        good = tmp_path / "good.png"
        bad = tmp_path / "bad.png"
        good.write_bytes(b"ok")
        bad.write_bytes(b"boom")

        original_stat = Path.stat

        def flaky_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
            if self == bad:
                raise OSError("unreadable")
            return original_stat(self, follow_symlinks=follow_symlinks)

        monkeypatch.setattr(Path, "stat", flaky_stat)
        items = scan_folder(tmp_path)
        assert [item.path for item in items] == [good]

    def test_recursive_skips_unreadable_subdir_via_os_walk(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        good_dir = tmp_path / "good"
        good_dir.mkdir()
        good_file = good_dir / "ok.png"
        good_file.write_bytes(b"ok")

        def fake_walk(
            top: str | os.PathLike[str],
            *,
            onerror: Callable[[OSError], object] | None = None,
            followlinks: bool = False,
        ) -> Iterator[tuple[str, list[str], list[str]]]:
            if onerror is not None:
                onerror(PermissionError("denied subdir"))
            yield (str(good_dir), [], ["ok.png"])

        monkeypatch.setattr(os, "walk", fake_walk)
        items = scan_folder(tmp_path, recursive=True)
        assert [item.path for item in items] == [good_file]


class TestFormatConversions:
    @pytest.mark.parametrize("ext,fmt", [(".webp", "WEBP"), (".tif", "TIFF"), (".bmp", "BMP")])
    def test_standard_formats_convert_to_lossless_png(
        self,
        tmp_path: Path,
        ext: str,
        fmt: str,
    ) -> None:
        src = tmp_path / f"sample{ext}"
        dest_dir = tmp_path / "out"
        img = _create_rgb_image((16, 12), (40, 150, 200))
        save_opts: dict[str, object] = {"format": fmt}
        if fmt == "WEBP":
            save_opts["lossless"] = True
        img.save(src, **save_opts)

        result = PngImageConverter().convert(src, dest_dir, ImageConfig())
        assert result.succeeded is True
        assert result.skipped is False
        assert result.destination == dest_dir / "sample.png"
        assert result.width == 16
        assert result.height == 12
        assert result.output_bytes > 0

        with Image.open(result.destination) as out:
            assert out.format == "PNG"
            assert out.size == (16, 12)
            assert out.tobytes() == img.tobytes()

    def test_jpeg_and_png_and_avif_convert(self, tmp_path: Path) -> None:
        dest_dir = tmp_path / "out"
        converter = PngImageConverter()

        jpeg = tmp_path / "photo.jpg"
        _create_rgb_image((20, 10), (200, 30, 30)).save(
            jpeg,
            format="JPEG",
            exif=_build_exif_bytes(orientation=6, make="TestCam", include_gps=True),
        )
        png = tmp_path / "graphic.png"
        _create_rgb_image((14, 14), (10, 200, 20)).save(png, format="PNG")
        avif = tmp_path / "modern.avif"
        _create_rgb_image((18, 12), (30, 30, 210)).save(avif, format="AVIF")

        for src in (jpeg, png, avif):
            result = converter.convert(src, dest_dir, ImageConfig())
            assert result.succeeded is True
            assert result.destination is not None
            with Image.open(result.destination) as out:
                assert out.format == "PNG"

    def test_gif_extracts_frame_zero(self, tmp_path: Path) -> None:
        src = tmp_path / "anim.gif"
        dest_dir = tmp_path / "out"
        frame0 = Image.new("RGB", (10, 10), color=(255, 0, 0))
        frame1 = Image.new("RGB", (10, 10), color=(0, 0, 255))
        frame0.save(
            src,
            format="GIF",
            save_all=True,
            append_images=[frame1],
            duration=100,
            loop=0,
        )

        result = PngImageConverter().convert(src, dest_dir, ImageConfig())
        assert result.succeeded is True
        assert result.destination is not None
        with Image.open(result.destination) as out:
            assert out.format == "PNG"
            pixel = out.convert("RGB").getpixel((5, 5))
            assert pixel == (255, 0, 0)

    def test_real_heic_converts_to_png(self, tmp_path: Path) -> None:
        ensure_heif_registered()
        src = tmp_path / "iphone.heic"
        dest_dir = tmp_path / "out"
        img = _create_rgb_image((24, 16), (80, 180, 90))
        heif_file = pillow_heif.from_pillow(img)
        heif_file.save(src, quality=90)

        result = PngImageConverter().convert(src, dest_dir, ImageConfig())
        assert result.succeeded is True
        assert result.destination == dest_dir / "iphone.png"
        assert result.width == 24
        assert result.height == 16
        with Image.open(result.destination) as out:
            assert out.format == "PNG"
            assert out.size == (24, 16)

    def test_mocked_rawpy_decode_closes_context_and_preserves_pixels(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        src = tmp_path / "shot.arw"
        src.write_bytes(b"fake-raw")
        dest_dir = tmp_path / "out"
        rgb = np.zeros((8, 12, 3), dtype=np.uint8)
        rgb[:, :, 0] = 17
        rgb[:, :, 1] = 144
        rgb[:, :, 2] = 231

        raw_handle = MagicMock()
        raw_handle.postprocess.return_value = rgb
        ctx = MagicMock()
        ctx.__enter__.return_value = raw_handle
        ctx.__exit__.return_value = False

        imread_mock = MagicMock(return_value=ctx)
        monkeypatch.setattr(rawpy, "imread", imread_mock)

        result = PngImageConverter().convert(src, dest_dir, ImageConfig())
        assert result.succeeded is True
        assert result.destination == dest_dir / "shot.png"
        imread_mock.assert_called_once_with(str(src))
        ctx.__enter__.assert_called_once()
        ctx.__exit__.assert_called_once()
        raw_handle.postprocess.assert_called_once_with(
            use_camera_wb=True,
            no_auto_bright=False,
            output_bps=8,
            output_color=rawpy.ColorSpace.sRGB,
        )
        with Image.open(result.destination) as out:
            assert out.format == "PNG"
            assert out.mode == "RGB"
            assert out.size == (12, 8)
            assert np.array_equal(np.asarray(out), rgb)


class TestNormalizationAndMetadata:
    def test_exif_transpose_flips_dimensions_and_resets_orientation(self, tmp_path: Path) -> None:
        src = tmp_path / "rotated.jpg"
        dest_dir = tmp_path / "out"
        _create_rgb_image((20, 10)).save(
            src,
            format="JPEG",
            exif=_build_exif_bytes(orientation=6, make="TestCam", include_gps=True),
        )

        result = PngImageConverter().convert(
            src,
            dest_dir,
            ImageConfig(auto_orient_exif=True, metadata_policy=MetadataPolicy.KEEP),
        )
        assert result.succeeded is True
        assert result.width == 10
        assert result.height == 20
        assert result.destination is not None
        with Image.open(result.destination) as out:
            assert out.size == (10, 20)
            exif = out.getexif()
            assert exif.get(_EXIF_ORIENTATION_TAG) == 1
            assert exif.get(_EXIF_MAKE_TAG) == "TestCam"

    def test_auto_orient_disabled_keeps_original_dimensions(self, tmp_path: Path) -> None:
        src = tmp_path / "rotated.jpg"
        dest_dir = tmp_path / "out"
        _create_rgb_image((20, 10)).save(
            src,
            format="JPEG",
            exif=_build_exif_bytes(orientation=6, make="TestCam"),
        )

        result = PngImageConverter().convert(
            src,
            dest_dir,
            ImageConfig(auto_orient_exif=False, metadata_policy=MetadataPolicy.KEEP),
        )
        assert result.succeeded is True
        assert result.width == 20
        assert result.height == 10

    def test_metadata_strip_gps_removes_gps_and_preserves_make(self, tmp_path: Path) -> None:
        src = tmp_path / "gps.jpg"
        dest_dir = tmp_path / "out"
        _create_rgb_image((20, 10)).save(
            src,
            format="JPEG",
            exif=_build_exif_bytes(orientation=6, make="TestCam", include_gps=True),
        )

        result = PngImageConverter().convert(
            src,
            dest_dir,
            ImageConfig(metadata_policy=MetadataPolicy.STRIP_GPS),
        )
        assert result.succeeded is True
        assert result.destination is not None
        with Image.open(result.destination) as out:
            exif = out.getexif()
            assert exif.get(_EXIF_MAKE_TAG) == "TestCam"
            assert exif.get(_EXIF_ORIENTATION_TAG) == 1
            assert _EXIF_GPS_IFD_TAG not in exif
            assert exif.get_ifd(IFD.GPSInfo) == {}

    def test_metadata_strip_all_removes_exif(self, tmp_path: Path) -> None:
        src = tmp_path / "clean.jpg"
        dest_dir = tmp_path / "out"
        _create_rgb_image((20, 10)).save(
            src,
            format="JPEG",
            exif=_build_exif_bytes(orientation=6, make="TestCam", include_gps=True),
        )

        result = PngImageConverter().convert(
            src,
            dest_dir,
            ImageConfig(metadata_policy=MetadataPolicy.STRIP_ALL),
        )
        assert result.succeeded is True
        assert result.destination is not None
        with Image.open(result.destination) as out:
            assert "exif" not in out.info
            assert len(out.getexif()) == 0

    def test_icc_to_srgb_preserves_rgba_alpha_and_converts_cmyk(self, tmp_path: Path) -> None:
        icc_bytes = _create_srgb_icc_bytes()

        rgba_path = tmp_path / "alpha.png"
        rgba = Image.new("RGBA", (8, 8), color=(100, 150, 200, 77))
        rgba.save(rgba_path, format="PNG", icc_profile=icc_bytes)
        decoded_rgba = decode_image(rgba_path)
        norm_rgba = normalize_image(decoded_rgba, ImageConfig(color_space=ColorSpace.SRGB))
        assert norm_rgba.image.mode == "RGBA"
        assert norm_rgba.image.getchannel("A").getpixel((0, 0)) == 77
        assert norm_rgba.icc_profile is not None
        parsed_profile = ImageCms.ImageCmsProfile(io.BytesIO(norm_rgba.icc_profile))
        assert ImageCms.getProfileDescription(parsed_profile)

        cmyk_path = tmp_path / "print.tif"
        cmyk = Image.new("CMYK", (8, 8), color=(0, 200, 200, 0))
        cmyk.save(cmyk_path, format="TIFF")
        result = PngImageConverter().convert(
            cmyk_path,
            tmp_path / "out",
            ImageConfig(color_space=ColorSpace.SRGB),
        )
        assert result.succeeded is True
        assert result.destination is not None
        with Image.open(result.destination) as out:
            assert out.mode == "RGB"

    def test_cmyk_preserve_drops_incompatible_icc_when_converting_to_rgb(
        self,
        tmp_path: Path,
    ) -> None:
        cmyk_path = tmp_path / "cmyk_icc.tif"
        cmyk = Image.new("CMYK", (6, 6), color=(10, 20, 30, 40))
        cmyk.save(cmyk_path, format="TIFF", icc_profile=b"fake-cmyk-icc")

        decoded = decode_image(cmyk_path)
        norm = normalize_image(decoded, ImageConfig(color_space=ColorSpace.PRESERVE))
        assert norm.image.mode == "RGB"
        assert norm.icc_profile is None

        result = PngImageConverter().convert(
            cmyk_path,
            tmp_path / "out",
            ImageConfig(color_space=ColorSpace.PRESERVE),
        )
        assert result.succeeded is True
        assert result.destination is not None
        with Image.open(result.destination) as saved:
            assert saved.mode == "RGB"
            assert "icc_profile" not in saved.info

    def test_corrupt_and_mismatched_icc_are_not_leaked_into_png(self, tmp_path: Path) -> None:
        dest_dir = tmp_path / "out"
        converter = PngImageConverter()

        corrupt_icc_src = tmp_path / "corrupt_icc.png"
        _create_rgb_image((8, 8), (20, 40, 60)).save(
            corrupt_icc_src,
            format="PNG",
            icc_profile=b"not-a-valid-icc-profile",
        )
        r_corrupt = converter.convert(
            corrupt_icc_src,
            dest_dir,
            ImageConfig(color_space=ColorSpace.SRGB),
        )
        assert r_corrupt.succeeded is True
        assert r_corrupt.destination is not None
        with Image.open(r_corrupt.destination) as saved:
            assert "icc_profile" not in saved.info

        srgb_icc = _create_srgb_icc_bytes()
        for mode in ("L", "LA"):
            gray_src = tmp_path / f"mismatch_{mode}.png"
            color: int | tuple[int, int] = 128 if mode == "L" else (128, 200)
            Image.new(mode, (8, 8), color=color).save(
                gray_src,
                format="PNG",
                icc_profile=srgb_icc,
            )
            r_gray = converter.convert(
                gray_src,
                dest_dir,
                ImageConfig(color_space=ColorSpace.SRGB),
            )
            assert r_gray.succeeded is True
            assert r_gray.destination is not None
            with Image.open(r_gray.destination) as saved:
                assert saved.mode == mode
                assert "icc_profile" not in saved.info

    def test_resize_proportional_no_upscale_and_exact(self, tmp_path: Path) -> None:
        large = tmp_path / "large.png"
        _create_rgb_image((200, 100)).save(large, format="PNG")
        small = tmp_path / "small.png"
        _create_rgb_image((40, 20)).save(small, format="PNG")
        dest = tmp_path / "out"
        converter = PngImageConverter()

        down = converter.convert(
            large,
            dest,
            ImageConfig(
                resize=ResizeConfig(
                    enabled=True,
                    max_width=100,
                    max_height=100,
                    preserve_aspect_ratio=True,
                )
            ),
        )
        assert down.succeeded is True
        assert (down.width, down.height) == (100, 50)

        no_up = converter.convert(
            small,
            dest,
            ImageConfig(
                resize=ResizeConfig(
                    enabled=True,
                    max_width=100,
                    max_height=100,
                    preserve_aspect_ratio=True,
                )
            ),
        )
        assert no_up.succeeded is True
        assert (no_up.width, no_up.height) == (40, 20)

        exact = converter.convert(
            large,
            dest,
            ImageConfig(
                collision_policy=CollisionPolicy.OVERWRITE,
                resize=ResizeConfig(
                    enabled=True,
                    max_width=50,
                    max_height=80,
                    preserve_aspect_ratio=False,
                ),
            ),
        )
        assert exact.succeeded is True
        assert (exact.width, exact.height) == (50, 80)

    def test_lossless_pixel_equality_across_compress_levels(self, tmp_path: Path) -> None:
        src = tmp_path / "source.bmp"
        arr = np.arange(16 * 16 * 3, dtype=np.uint8).reshape((16, 16, 3))
        Image.fromarray(arr, mode="RGB").save(src, format="BMP")

        out0 = tmp_path / "out0"
        out9 = tmp_path / "out9"
        converter = PngImageConverter()
        r0 = converter.convert(src, out0, ImageConfig(compress_level=0, optimize_png=False))
        r9 = converter.convert(src, out9, ImageConfig(compress_level=9, optimize_png=True))
        assert r0.succeeded and r9.succeeded
        assert r0.destination is not None and r9.destination is not None
        with Image.open(r0.destination) as img0, Image.open(r9.destination) as img9:
            assert img0.mode == img9.mode == "RGB"
            assert img0.size == img9.size == (16, 16)
            assert img0.tobytes() == img9.tobytes() == arr.tobytes()


class TestCollisionSafetyAndErrors:
    def test_rename_policy_appends_counter(self, tmp_path: Path) -> None:
        src = tmp_path / "dup.bmp"
        _create_rgb_image((10, 10)).save(src, format="BMP")
        dest_dir = tmp_path / "out"
        converter = PngImageConverter()
        cfg = ImageConfig(collision_policy=CollisionPolicy.RENAME)

        r1 = converter.convert(src, dest_dir, cfg)
        r2 = converter.convert(src, dest_dir, cfg)
        r3 = converter.convert(src, dest_dir, cfg)
        assert [r1.destination, r2.destination, r3.destination] == [
            dest_dir / "dup.png",
            dest_dir / "dup (1).png",
            dest_dir / "dup (2).png",
        ]

    def test_skip_policy_leaves_existing_file_untouched(self, tmp_path: Path) -> None:
        src = tmp_path / "same.bmp"
        _create_rgb_image((10, 10)).save(src, format="BMP")
        dest_dir = tmp_path / "out"
        dest_dir.mkdir()
        existing = dest_dir / "same.png"
        sentinel = b"existing-output-sentinel"
        existing.write_bytes(sentinel)

        result = PngImageConverter().convert(
            src,
            dest_dir,
            ImageConfig(collision_policy=CollisionPolicy.SKIP),
        )
        assert result.succeeded is True
        assert result.skipped is True
        assert result.destination == existing
        assert result.output_bytes == len(sentinel)
        assert existing.read_bytes() == sentinel

    def test_overwrite_replaces_other_file_but_refuses_source_png(self, tmp_path: Path) -> None:
        src_bmp = tmp_path / "other.bmp"
        _create_rgb_image((10, 10), (1, 2, 3)).save(src_bmp, format="BMP")
        dest_dir = tmp_path / "out"
        dest_dir.mkdir()
        existing = dest_dir / "other.png"
        existing.write_bytes(b"old-data")

        over = PngImageConverter().convert(
            src_bmp,
            dest_dir,
            ImageConfig(collision_policy=CollisionPolicy.OVERWRITE),
        )
        assert over.succeeded is True
        assert over.skipped is False
        assert existing.read_bytes() != b"old-data"

        src_png = tmp_path / "precious.png"
        _create_rgb_image((12, 12), (250, 10, 10)).save(src_png, format="PNG")
        original_bytes = src_png.read_bytes()

        refused = PngImageConverter().convert(
            src_png,
            tmp_path,
            ImageConfig(collision_policy=CollisionPolicy.OVERWRITE),
        )
        assert refused.succeeded is False
        assert refused.skipped is False
        assert refused.error_code == "source_equals_destination"
        assert src_png.read_bytes() == original_bytes

    def test_rename_in_same_dir_never_overwrites_source_png(self, tmp_path: Path) -> None:
        src_png = tmp_path / "original.png"
        _create_rgb_image((10, 10), (11, 22, 33)).save(src_png, format="PNG")
        original_bytes = src_png.read_bytes()

        result = PngImageConverter().convert(
            src_png,
            tmp_path,
            ImageConfig(collision_policy=CollisionPolicy.RENAME),
        )
        assert result.succeeded is True
        assert result.destination == tmp_path / "original (1).png"
        assert src_png.read_bytes() == original_bytes

    def test_overwrite_refuses_hardlink_to_source_png(self, tmp_path: Path) -> None:
        src_dir = tmp_path / "src"
        dest_dir = tmp_path / "dest"
        src_dir.mkdir()
        dest_dir.mkdir()
        src_png = src_dir / "photo.png"
        _create_rgb_image((10, 10), (9, 88, 177)).save(src_png, format="PNG")
        original_bytes = src_png.read_bytes()
        hardlink = dest_dir / "photo.png"
        os.link(src_png, hardlink)

        refused = PngImageConverter().convert(
            src_png,
            dest_dir,
            ImageConfig(collision_policy=CollisionPolicy.OVERWRITE),
        )
        assert refused.succeeded is False
        assert refused.error_code == "source_equals_destination"
        assert src_png.read_bytes() == original_bytes

    def test_symlink_loop_runtime_error_maps_to_io_error(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        src = tmp_path / "loop.png"
        _create_rgb_image((6, 6)).save(src, format="PNG")

        def loop_resolve(self: Path, strict: bool = False) -> Path:
            raise RuntimeError(f"Symlink loop from {self}")

        monkeypatch.setattr(Path, "resolve", loop_resolve)
        result = PngImageConverter().convert(src, tmp_path / "out", ImageConfig())
        assert result.succeeded is False
        assert result.error_code == "io_error"

    def test_long_stem_uses_short_temp_prefix(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        captured_prefixes: list[str | None] = []
        real_named_temp = tempfile.NamedTemporaryFile

        def spy_named_temp(*args: object, **kwargs: object) -> object:
            prefix = kwargs.get("prefix")
            captured_prefixes.append(prefix if isinstance(prefix, str) or prefix is None else None)
            return real_named_temp(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(tempfile, "NamedTemporaryFile", spy_named_temp)
        long_stem = "a" * (240 if os.name != "nt" else 60)
        src = tmp_path / f"{long_stem}.bmp"
        _create_rgb_image((8, 8)).save(src, format="BMP")
        dest_dir = tmp_path / "out"

        result = PngImageConverter().convert(src, dest_dir, ImageConfig())
        assert result.succeeded is True
        assert result.destination == dest_dir / f"{long_stem}.png"
        assert result.output_bytes > 0
        assert captured_prefixes == [".fp-"]
        assert list(dest_dir.glob("*.tmp")) == []

    def test_target_override_writes_reserved_path_and_protects_source(self, tmp_path: Path) -> None:
        src = tmp_path / "photo.png"
        _create_rgb_image((10, 10), (12, 34, 56)).save(src, format="PNG")
        original_bytes = src.read_bytes()
        dest_dir = tmp_path / "out"
        reserved = dest_dir / "photo (1).png"
        converter = PngImageConverter()

        ok = converter.convert(src, dest_dir, ImageConfig(), target_override=reserved)
        assert ok.succeeded is True
        assert ok.skipped is False
        assert ok.destination == reserved
        assert reserved.is_file()

        blocked = converter.convert(
            src,
            tmp_path,
            ImageConfig(collision_policy=CollisionPolicy.OVERWRITE),
            target_override=src,
        )
        assert blocked.succeeded is False
        assert blocked.error_code == "source_equals_destination"
        assert src.read_bytes() == original_bytes

        skipped = converter.convert(
            src,
            tmp_path,
            ImageConfig(collision_policy=CollisionPolicy.SKIP),
            target_override=src,
        )
        assert skipped.succeeded is True
        assert skipped.skipped is True
        assert src.read_bytes() == original_bytes

    def test_corrupt_missing_and_unsupported_errors(self, tmp_path: Path) -> None:
        dest_dir = tmp_path / "out"
        converter = PngImageConverter()

        corrupt = tmp_path / "broken.jpg"
        corrupt.write_bytes(b"not-a-jpeg")
        r_corrupt = converter.convert(corrupt, dest_dir, ImageConfig())
        assert r_corrupt.succeeded is False
        assert r_corrupt.error_code == "decode_error"

        missing = tmp_path / "missing.png"
        r_missing = converter.convert(missing, dest_dir, ImageConfig())
        assert r_missing.succeeded is False
        assert r_missing.error_code == "file_not_found"

        unsupported = tmp_path / "notes.txt"
        unsupported.write_text("hello", encoding="utf-8")
        r_unsupported = converter.convert(unsupported, dest_dir, ImageConfig())
        assert r_unsupported.succeeded is False
        assert r_unsupported.error_code == "unsupported_format"

        with pytest.raises(ImageDecodeError) as exc_info:
            decode_image(unsupported)
        assert exc_info.value.error_code == "unsupported_format"

    @pytest.mark.parametrize(
        "exc",
        [
            Image.DecompressionBombError("too big"),
            SyntaxError("bad header"),
            EOFError("truncated"),
            struct.error("unpack failed"),
        ],
    )
    def test_decoder_wraps_extra_codec_errors(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        exc: Exception,
    ) -> None:
        src = tmp_path / "bad.jpg"
        src.write_bytes(b"data")

        def fail_open(*_args: object, **_kwargs: object) -> Image.Image:
            raise exc

        monkeypatch.setattr(Image, "open", fail_open)
        with pytest.raises(ImageDecodeError) as exc_info:
            decode_image(src)
        assert exc_info.value.error_code == "decode_error"

    def test_replace_failure_leaves_zero_tmp_files(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        src = tmp_path / "input.bmp"
        _create_rgb_image((10, 10)).save(src, format="BMP")
        dest_dir = tmp_path / "out"

        def boom_replace(
            src_path: str | os.PathLike[str], dst_path: str | os.PathLike[str]
        ) -> None:
            raise OSError("simulated replace failure")

        monkeypatch.setattr(os, "replace", boom_replace)

        result = PngImageConverter().convert(src, dest_dir, ImageConfig())
        assert result.succeeded is False
        assert result.error_code == "io_error"
        assert list(dest_dir.glob("*.tmp")) == []
        assert not (dest_dir / "input.png").exists()

    def test_misnamed_jpeg_with_cr2_extension_sniffs_and_converts(self, tmp_path: Path) -> None:
        misnamed = tmp_path / "IMG_7296.CR2"
        buf = io.BytesIO()
        _create_rgb_image((16, 12), (200, 100, 50)).save(buf, format="JPEG", quality=95)
        misnamed.write_bytes(buf.getvalue())
        original_bytes = misnamed.read_bytes()

        assert sniff_image_category(misnamed) is ImageCategory.STANDARD
        decoded = decode_image(misnamed)
        assert decoded.category is ImageCategory.STANDARD
        assert decoded.image.size == (16, 12)

        dest_dir = tmp_path / "out"
        result = PngImageConverter().convert(misnamed, dest_dir, ImageConfig())
        assert result.succeeded is True
        assert result.destination == dest_dir / "IMG_7296.png"
        assert misnamed.read_bytes() == original_bytes

    def test_raw_libraw_error_falls_back_to_pillow(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        src = tmp_path / "weird.dng"
        _create_rgb_image((10, 8), (10, 180, 90)).save(src, format="TIFF")

        def fail_raw(_path: str) -> object:
            raise rawpy.LibRawFileUnsupportedError("not a real raw")

        monkeypatch.setattr(rawpy, "imread", fail_raw)
        decoded = decode_image(src)
        assert decoded.category is ImageCategory.STANDARD
        assert decoded.image.size == (10, 8)
