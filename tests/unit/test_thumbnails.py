"""Unit tests for lightweight thumbnail extraction and caching."""

from __future__ import annotations

import io
import os
import struct
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import SimpleNamespace
from typing import Any

import numpy as np
import pillow_heif
import pytest
import rawpy
from PIL import Image

from format_photo.queue.contracts import EventKind, ProgressEvent, ProgressEventBus
from format_photo.thumbnails import (
    THUMBNAIL_CACHE_ENV_VAR,
    ThumbnailResult,
    ThumbnailService,
    ThumbnailServiceProtocol,
    cache_path_for,
    clear_cache,
    compute_cache_key,
    default_cache_dir,
)
from format_photo.thumbnails import cache as cache_module


def _save_jpeg(
    path: Path, size: tuple[int, int] = (400, 300), color: tuple[int, int, int] = (80, 120, 200)
) -> Path:
    img = Image.new("RGB", size, color)
    img.save(path, format="JPEG", quality=92)
    return path


def _make_jpeg_bytes(size: tuple[int, int], color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


class _FakeRawContext:
    def __init__(
        self,
        *,
        thumb: Any = None,
        thumb_error: Exception | None = None,
        postprocess_array: np.ndarray[Any, Any] | None = None,
    ) -> None:
        self._thumb = thumb
        self._thumb_error = thumb_error
        self._postprocess_array = postprocess_array
        self.postprocess_calls: list[dict[str, Any]] = []

    def __enter__(self) -> _FakeRawContext:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool:
        return False

    def extract_thumb(self) -> Any:
        if self._thumb_error is not None:
            raise self._thumb_error
        return self._thumb

    def postprocess(self, **kwargs: Any) -> np.ndarray[Any, Any]:
        self.postprocess_calls.append(kwargs)
        assert self._postprocess_array is not None
        return self._postprocess_array


def test_default_cache_dir_env_override_and_whitespace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    custom_dir = tmp_path / "custom-thumbs"
    monkeypatch.setenv(THUMBNAIL_CACHE_ENV_VAR, str(custom_dir))
    assert default_cache_dir() == custom_dir

    monkeypatch.setenv(THUMBNAIL_CACHE_ENV_VAR, "   ")
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(cache_module, "Path", PurePosixPath)
    monkeypatch.setenv("XDG_CACHE_HOME", "/tmp/xdg")
    assert default_cache_dir() == PurePosixPath("/tmp/xdg/format-photo/thumbnails")


def test_default_cache_dir_platform_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeWindowsPath(PureWindowsPath):
        @classmethod
        def home(cls) -> _FakeWindowsPath:
            return cls(r"C:\Users\alice")

    class _FakePosixPath(PurePosixPath):
        @classmethod
        def home(cls) -> _FakePosixPath:
            return cls("/home/alice")

    monkeypatch.delenv(THUMBNAIL_CACHE_ENV_VAR, raising=False)

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(cache_module, "Path", _FakeWindowsPath)
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\alice\AppData\Local")
    win_result = default_cache_dir()
    assert win_result == _FakeWindowsPath(r"C:\Users\alice\AppData\Local\FormatPhoto\thumbnails")

    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    win_fallback = default_cache_dir()
    assert win_fallback == _FakeWindowsPath(r"C:\Users\alice\AppData\Local\FormatPhoto\thumbnails")

    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(cache_module, "Path", _FakePosixPath)
    monkeypatch.setenv("XDG_CACHE_HOME", "/tmp/custom-xdg-cache")
    posix_result = default_cache_dir()
    assert posix_result == _FakePosixPath("/tmp/custom-xdg-cache/format-photo/thumbnails")

    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    posix_fallback = default_cache_dir()
    assert posix_fallback == _FakePosixPath("/home/alice/.cache/format-photo/thumbnails")


def test_cache_key_and_path_sharding_and_validation(tmp_path: Path) -> None:
    src = tmp_path / "photo.jpg"
    k1 = compute_cache_key(src, 100, 1000, 256, "webp")
    k2 = compute_cache_key(src, 100, 1000, 256, "webp")
    assert k1 == k2
    assert len(k1) == 64

    assert compute_cache_key(src, 101, 1000, 256, "webp") != k1
    assert compute_cache_key(src, 100, 1001, 256, "webp") != k1
    assert compute_cache_key(src, 100, 1000, 128, "webp") != k1
    assert compute_cache_key(src, 100, 1000, 256, "jpeg") != k1
    assert compute_cache_key(tmp_path / "other.jpg", 100, 1000, 256, "webp") != k1

    assert cache_path_for(tmp_path, k1, "webp") == tmp_path / k1[:2] / f"{k1}.webp"
    assert cache_path_for(tmp_path, k1, "jpeg") == tmp_path / k1[:2] / f"{k1}.jpg"

    for bad_key in (
        "",
        "a",
        "a:b",
        "C:",
        "ab\n",
        "ab.",
        "CON",
        "nul",
        "com1",
        "../ab",
        "ab/cd",
        r"ab\cd",
        "..",
        "..ab",
        "ab\x00cd",
        "a" * 129,
    ):
        with pytest.raises(ValueError):
            cache_path_for(tmp_path, bad_key, "webp")

    with pytest.raises(ValueError):
        cache_path_for(tmp_path, k1, "png")  # type: ignore[arg-type]


def test_clear_cache_removes_only_thumbnails_and_empty_shards(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist"
    assert clear_cache(missing) == 0

    cache_dir = tmp_path / "cache"
    shard_clean = cache_dir / "ab"
    shard_mixed = cache_dir / "cd"
    shard_clean.mkdir(parents=True)
    shard_mixed.mkdir(parents=True)

    (shard_clean / "ab1.webp").write_bytes(b"w")
    (shard_clean / "ab2.jpg").write_bytes(b"j")
    (shard_mixed / "cd1.webp").write_bytes(b"w")
    unrelated = shard_mixed / "notes.txt"
    unrelated.write_text("keep me", encoding="utf-8")
    unrelated_png = shard_mixed / "not_a_thumb.png"
    unrelated_png.write_bytes(b"png")

    outside = tmp_path / "outside.webp"
    outside.write_bytes(b"external")
    symlink_path = cache_dir / "ef" / "ef1.webp"
    symlink_path.parent.mkdir(parents=True)
    symlink_created = False
    try:
        symlink_path.symlink_to(outside)
        symlink_created = True
    except OSError:
        symlink_path.parent.rmdir()

    removed = clear_cache(cache_dir)
    assert removed == 3
    assert not shard_clean.exists()
    assert shard_mixed.exists()
    assert unrelated.is_file()
    assert unrelated_png.is_file()
    assert outside.is_file()
    if symlink_created:
        assert symlink_path.is_symlink()


def test_clear_cache_refuses_symlink_root(tmp_path: Path) -> None:
    real_dir = tmp_path / "real-cache"
    shard = real_dir / "ab"
    shard.mkdir(parents=True)
    target = shard / "ab1.webp"
    target.write_bytes(b"keep-me")

    symlink_root = tmp_path / "link-cache"
    try:
        symlink_root.symlink_to(real_dir, target_is_directory=True)
    except OSError:
        pytest.skip("Symlinks not supported in this environment")

    assert clear_cache(symlink_root) == 0
    assert target.is_file()


def test_get_or_create_miss_hit_and_invalidation(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    service = ThumbnailService(cache_dir=cache_dir)
    protocol_check: ThumbnailServiceProtocol = service
    assert protocol_check is service
    assert service.cache_dir == cache_dir

    src = _save_jpeg(tmp_path / "sample.jpg", size=(600, 400))
    original_bytes = src.read_bytes()
    original_mtime = src.stat().st_mtime_ns

    for fmt, expected_suffix in (("webp", ".webp"), ("jpeg", ".jpg")):
        miss = service.get_or_create(src, size=200, fmt=fmt)  # type: ignore[arg-type]
        assert isinstance(miss, ThumbnailResult)
        assert miss.error_message is None
        assert miss.cache_hit is False
        assert miss.thumbnail_path is not None
        assert miss.thumbnail_path.suffix == expected_suffix
        assert miss.thumbnail_path.suffix != ".png"
        assert miss.width is not None and miss.height is not None
        assert max(miss.width, miss.height) <= 200
        with Image.open(miss.thumbnail_path) as out:
            assert out.size == (miss.width, miss.height)

        hit = service.get_or_create(src, size=200, fmt=fmt)  # type: ignore[arg-type]
        assert hit.cache_hit is True
        assert hit.thumbnail_path == miss.thumbnail_path
        assert hit.width == miss.width
        assert hit.height == miss.height

    assert src.read_bytes() == original_bytes
    assert src.stat().st_mtime_ns == original_mtime

    # Invalidate by changing mtime_ns.
    before = service.get_or_create(src, size=200, fmt="webp")
    assert before.cache_hit is True
    stat = src.stat()
    os.utime(src, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    after_mtime = service.get_or_create(src, size=200, fmt="webp")
    assert after_mtime.cache_hit is False
    assert after_mtime.thumbnail_path != before.thumbnail_path

    # Invalidate by changing size.
    _save_jpeg(src, size=(500, 500), color=(200, 40, 40))
    after_size = service.get_or_create(src, size=200, fmt="webp")
    assert after_size.cache_hit is False
    assert after_size.thumbnail_path != after_mtime.thumbnail_path


def test_get_or_create_missing_corrupt_and_unsupported(tmp_path: Path) -> None:
    service = ThumbnailService(cache_dir=tmp_path / "cache")

    missing = service.get_or_create(tmp_path / "missing.jpg")
    assert missing.thumbnail_path is None
    assert missing.cache_hit is False
    assert missing.error_message is not None

    unsupported = tmp_path / "notes.txt"
    unsupported.write_text("hello", encoding="utf-8")
    res_unsupported = service.get_or_create(unsupported)
    assert res_unsupported.thumbnail_path is None
    assert res_unsupported.error_message is not None

    corrupt = tmp_path / "broken.jpg"
    corrupt.write_bytes(b"definitely not a valid jpeg")
    res_corrupt = service.get_or_create(corrupt)
    assert res_corrupt.thumbnail_path is None
    assert res_corrupt.error_message is not None


def test_get_or_create_corrupt_cache_regenerates(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    service = ThumbnailService(cache_dir=cache_dir)
    src = _save_jpeg(tmp_path / "photo.jpg", size=(300, 200))

    first = service.get_or_create(src, size=128, fmt="webp")
    assert first.thumbnail_path is not None

    # Corrupt cached file with garbage bytes.
    first.thumbnail_path.write_bytes(b"corrupt")
    regen = service.get_or_create(src, size=128, fmt="webp")
    assert regen.cache_hit is False
    assert regen.thumbnail_path == first.thumbnail_path
    assert regen.error_message is None
    with Image.open(regen.thumbnail_path) as img:
        assert max(img.size) <= 128

    # Empty cached file also triggers regeneration.
    first.thumbnail_path.write_bytes(b"")
    regen_empty = service.get_or_create(src, size=128, fmt="webp")
    assert regen_empty.cache_hit is False
    assert regen_empty.error_message is None


def test_exif_orientation_transpose_respected(tmp_path: Path) -> None:
    src = tmp_path / "rotated.jpg"
    img = Image.new("RGB", (400, 200), (30, 140, 220))
    exif = Image.Exif()
    exif[0x0112] = 6  # Rotate 90 degrees clockwise
    img.save(src, format="JPEG", exif=exif.tobytes())

    service = ThumbnailService(cache_dir=tmp_path / "cache")
    result = service.get_or_create(src, size=200, fmt="webp")
    assert result.error_message is None
    assert result.width is not None and result.height is not None
    assert result.height > result.width
    assert result.height == 200
    assert result.width == 100


def test_rgba_cmyk_and_palette_modes(tmp_path: Path) -> None:
    service = ThumbnailService(cache_dir=tmp_path / "cache")

    rgba_src = tmp_path / "alpha.png"
    rgba = Image.new("RGBA", (200, 150), (0, 0, 0, 0))
    rgba.paste((255, 0, 0, 255), (50, 50, 150, 100))
    rgba.save(rgba_src, format="PNG")

    res_webp = service.get_or_create(rgba_src, size=128, fmt="webp")
    assert res_webp.thumbnail_path is not None
    with Image.open(res_webp.thumbnail_path) as out_webp:
        assert out_webp.mode == "RGBA"

    res_jpeg = service.get_or_create(rgba_src, size=128, fmt="jpeg")
    assert res_jpeg.thumbnail_path is not None
    with Image.open(res_jpeg.thumbnail_path) as out_jpeg:
        assert out_jpeg.mode == "RGB"
        r, g, b = out_jpeg.getpixel((0, 0))  # type: ignore[misc]
        assert max(abs(r - 32), abs(g - 32), abs(b - 32)) <= 6

    cmyk_src = tmp_path / "print.tif"
    Image.new("CMYK", (240, 180), (0, 255, 255, 0)).save(cmyk_src, format="TIFF")
    for fmt in ("webp", "jpeg"):
        res_cmyk = service.get_or_create(cmyk_src, size=128, fmt=fmt)  # type: ignore[arg-type]
        assert res_cmyk.error_message is None
        assert res_cmyk.thumbnail_path is not None
        with Image.open(res_cmyk.thumbnail_path) as out:
            assert out.mode == "RGB"

    palette_src = tmp_path / "indexed.png"
    pal = Image.new("P", (180, 120), 0)
    pal.putpalette([0, 0, 0, 0, 200, 0] + [0] * (254 * 3))
    pal.info["transparency"] = 0
    pal.save(palette_src, format="PNG", transparency=0)
    res_pal_webp = service.get_or_create(palette_src, size=128, fmt="webp")
    assert res_pal_webp.thumbnail_path is not None
    with Image.open(res_pal_webp.thumbnail_path) as out:
        assert out.mode == "RGBA"


def test_heic_thumbnail_generation(tmp_path: Path) -> None:
    heic_src = tmp_path / "iphone.heic"
    heif_file = pillow_heif.from_pillow(Image.new("RGB", (320, 240), (10, 180, 90)))
    heif_file.save(str(heic_src))

    service = ThumbnailService(cache_dir=tmp_path / "cache")
    for fmt, suffix in (("webp", ".webp"), ("jpeg", ".jpg")):
        result = service.get_or_create(heic_src, size=160, fmt=fmt)  # type: ignore[arg-type]
        assert result.error_message is None
        assert result.thumbnail_path is not None
        assert result.thumbnail_path.suffix == suffix
        assert result.width == 160
        assert result.height == 120


def test_raw_paths_monkeypatched(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    service = ThumbnailService(cache_dir=tmp_path / "cache")

    # 1. Embedded JPEG thumbnail
    raw_jpeg = tmp_path / "shot1.dng"
    raw_jpeg.write_bytes(b"fake-raw-jpeg")
    jpeg_thumb = SimpleNamespace(
        format=rawpy.ThumbFormat.JPEG,
        data=_make_jpeg_bytes((400, 200), (220, 100, 40)),
    )
    monkeypatch.setattr(rawpy, "imread", lambda _path: _FakeRawContext(thumb=jpeg_thumb))
    res_jpeg = service.get_or_create(raw_jpeg, size=200, fmt="webp")
    assert res_jpeg.error_message is None
    assert res_jpeg.thumbnail_path is not None
    assert res_jpeg.width == 200
    assert res_jpeg.height == 100

    # 2. Embedded BITMAP thumbnail
    raw_bmp = tmp_path / "shot2.cr2"
    raw_bmp.write_bytes(b"fake-raw-bmp")
    bmp_array = np.full((180, 360, 3), 120, dtype=np.uint8)
    bmp_thumb = SimpleNamespace(format=rawpy.ThumbFormat.BITMAP, data=bmp_array)
    monkeypatch.setattr(rawpy, "imread", lambda _path: _FakeRawContext(thumb=bmp_thumb))
    res_bmp = service.get_or_create(raw_bmp, size=180, fmt="jpeg")
    assert res_bmp.error_message is None
    assert res_bmp.thumbnail_path is not None
    assert res_bmp.width == 180
    assert res_bmp.height == 90

    # 3. Missing thumbnail fallback to postprocess(half_size=True)
    raw_no_thumb = tmp_path / "shot3.nef"
    raw_no_thumb.write_bytes(b"fake-raw-no-thumb")
    fallback_ctx = _FakeRawContext(
        thumb_error=rawpy.LibRawNoThumbnailError("no thumb"),
        postprocess_array=np.full((240, 320, 3), 90, dtype=np.uint8),
    )
    monkeypatch.setattr(rawpy, "imread", lambda _path: fallback_ctx)
    res_fallback = service.get_or_create(raw_no_thumb, size=160, fmt="webp")
    assert res_fallback.error_message is None
    assert res_fallback.thumbnail_path is not None
    assert res_fallback.width == 160
    assert res_fallback.height == 120
    assert fallback_ctx.postprocess_calls == [
        {"half_size": True, "use_camera_wb": True, "output_bps": 8}
    ]

    # 4. Unsupported thumbnail format also falls back to postprocess
    raw_unsupported = tmp_path / "shot4.arw"
    raw_unsupported.write_bytes(b"fake-raw-unsupported-thumb")
    unsup_ctx = _FakeRawContext(
        thumb_error=rawpy.LibRawUnsupportedThumbnailError("unsupported"),
        postprocess_array=np.full((150, 150, 3), 60, dtype=np.uint8),
    )
    monkeypatch.setattr(rawpy, "imread", lambda _path: unsup_ctx)
    res_unsup = service.get_or_create(raw_unsupported, size=100, fmt="webp")
    assert res_unsup.error_message is None
    assert unsup_ctx.postprocess_calls == [
        {"half_size": True, "use_camera_wb": True, "output_bps": 8}
    ]

    # 5. LibRawError returns clean failure result
    raw_err = tmp_path / "shot5.raf"
    raw_err.write_bytes(b"corrupt-raw")

    def _raise_libraw(_path: str) -> Any:
        raise rawpy.LibRawError("decode failed")

    monkeypatch.setattr(rawpy, "imread", _raise_libraw)
    res_err = service.get_or_create(raw_err, size=128, fmt="webp")
    assert res_err.thumbnail_path is None
    assert res_err.error_message == "decode failed"


def test_generate_batch_events_and_order_preservation(tmp_path: Path) -> None:
    service = ThumbnailService(cache_dir=tmp_path / "cache")
    bus = ProgressEventBus()
    events: list[ProgressEvent] = []
    bus.subscribe(events.append)

    # Empty batch
    assert service.generate_batch([], event_bus=bus) == []
    assert [(e.kind, e.current, e.total) for e in events] == [
        (EventKind.THUMBNAIL_BATCH_STARTED, 0, 0),
        (EventKind.THUMBNAIL_BATCH_COMPLETED, 0, 0),
    ]
    events.clear()

    valid_1 = _save_jpeg(tmp_path / "a.jpg", size=(300, 200))
    corrupt = tmp_path / "b.jpg"
    corrupt.write_bytes(b"corrupt-data")
    missing = tmp_path / "c.jpg"
    valid_2 = _save_jpeg(tmp_path / "d.jpg", size=(200, 300))

    sources = [valid_1, corrupt, missing, valid_2]
    results = service.generate_batch(sources, size=128, fmt="webp", event_bus=bus, max_workers=2)

    assert [r.source for r in results] == sources
    assert results[0].thumbnail_path is not None
    assert results[1].thumbnail_path is None
    assert results[2].thumbnail_path is None
    assert results[3].thumbnail_path is not None

    assert events[0].kind == EventKind.THUMBNAIL_BATCH_STARTED
    assert (events[0].current, events[0].total) == (0, 4)
    assert events[-1].kind == EventKind.THUMBNAIL_BATCH_COMPLETED
    assert (events[-1].current, events[-1].total) == (4, 4)

    middle = events[1:-1]
    assert [e.current for e in middle] == [1, 2, 3, 4]
    assert all(e.total == 4 for e in middle)
    assert sorted(e.kind for e in middle) == sorted(
        [
            EventKind.THUMBNAIL_READY,
            EventKind.THUMBNAIL_READY,
            EventKind.THUMBNAIL_FAILED,
            EventKind.THUMBNAIL_FAILED,
        ]
    )
    assert {e.path for e in middle} == set(sources)


def test_invalid_params_raise_value_error(tmp_path: Path) -> None:
    service = ThumbnailService(cache_dir=tmp_path / "cache")
    src = tmp_path / "x.jpg"

    for bad_size in (63, 1025, True):
        with pytest.raises(ValueError):
            service.get_or_create(src, size=bad_size, fmt="webp")
        with pytest.raises(ValueError):
            service.generate_batch([src], size=bad_size, fmt="webp")

    with pytest.raises(ValueError):
        service.get_or_create(src, size=256, fmt="png")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        service.generate_batch([src], size=256, fmt="png")  # type: ignore[arg-type]

    for bad_workers in (0, -1, True):
        with pytest.raises(ValueError):
            service.generate_batch([src], max_workers=bad_workers)


@pytest.mark.parametrize(
    "exc",
    [
        Image.DecompressionBombError("too big"),
        EOFError("truncated stream"),
        struct.error("bad header"),
        RuntimeError("decoder crash"),
        OSError("symlink loop"),
    ],
)
def test_get_or_create_catches_hardened_decode_and_stat_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    exc: Exception,
) -> None:
    src = _save_jpeg(tmp_path / "photo.jpg")
    service = ThumbnailService(cache_dir=tmp_path / "cache")

    if isinstance(exc, OSError):
        orig_is_file = Path.is_file

        def _fake_is_file(self: Path) -> bool:
            if self == src:
                raise exc
            return orig_is_file(self)

        monkeypatch.setattr(Path, "is_file", _fake_is_file)
    else:

        def _fake_open(_path: Any) -> Any:
            raise exc

        monkeypatch.setattr(Image, "open", _fake_open)

    result = service.get_or_create(src, size=128, fmt="webp")
    assert result.thumbnail_path is None
    assert result.cache_hit is False
    assert result.error_message == str(exc)


def test_misnamed_jpeg_cr2_thumbnail_and_batch_event_detail(tmp_path: Path) -> None:
    misnamed = tmp_path / "IMG_7296.CR2"
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (30, 140, 220)).save(buf, format="JPEG", quality=92)
    misnamed.write_bytes(buf.getvalue())

    bus = ProgressEventBus()
    events: list[ProgressEvent] = []
    bus.subscribe(events.append)

    service = ThumbnailService(cache_dir=tmp_path / "cache")
    results = service.generate_batch([misnamed], size=128, fmt="webp", event_bus=bus)
    assert len(results) == 1
    assert results[0].thumbnail_path is not None
    assert results[0].thumbnail_path.suffix == ".webp"

    ready_events = [e for e in events if e.kind is EventKind.THUMBNAIL_READY]
    assert len(ready_events) == 1
    assert ready_events[0].detail.get("thumbnail_path") == str(results[0].thumbnail_path)
