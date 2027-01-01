"""Image normalization: EXIF orientation, color space, resize, and metadata policy."""

from __future__ import annotations

import io
import sys
from dataclasses import dataclass

from PIL import Image, ImageCms, ImageOps

from format_photo.config.models import ColorSpace, ImageConfig, MetadataPolicy
from format_photo.core.decoders import DecodedImage

_EXIF_ORIENTATION_TAG = 274
_EXIF_GPS_IFD_TAG = 34853
_NON_IDENTITY_ORIENTATIONS: frozenset[int] = frozenset({2, 3, 4, 5, 6, 7, 8})
_PNG_COMPATIBLE_MODES: frozenset[str] = frozenset({"RGB", "RGBA", "L", "LA"})
_INTERMEDIATE_MODES: frozenset[str] = _PNG_COMPATIBLE_MODES | frozenset({"CMYK"})


@dataclass(frozen=True)
class NormalizedImage:
    """Normalized PNG-ready image plus filtered EXIF and ICC metadata bytes."""

    image: Image.Image
    exif_bytes: bytes | None
    icc_profile: bytes | None


def _load_exif(exif_bytes: bytes | None) -> Image.Exif | None:
    if not exif_bytes:
        return None
    try:
        exif = Image.Exif()
        exif.load(exif_bytes)
        return exif
    except (OSError, ValueError, TypeError):
        return None


def _get_exif_orientation(img: Image.Image, exif_bytes: bytes | None) -> int | None:
    exif = _load_exif(exif_bytes)
    if exif is not None:
        raw_val = exif.get(_EXIF_ORIENTATION_TAG)
        if isinstance(raw_val, int):
            return raw_val
    try:
        raw_val = img.getexif().get(_EXIF_ORIENTATION_TAG)
    except (OSError, ValueError, TypeError):
        return None
    return raw_val if isinstance(raw_val, int) else None


def _convert_to_srgb(
    img: Image.Image,
    icc_profile: bytes,
) -> tuple[Image.Image, bytes | None]:
    try:
        src_profile = ImageCms.ImageCmsProfile(io.BytesIO(icc_profile))
        srgb_profile = ImageCms.createProfile("sRGB")
        srgb_bytes = ImageCms.ImageCmsProfile(srgb_profile).tobytes()

        if img.mode == "RGBA":
            alpha = img.getchannel("A")
            converted = ImageCms.profileToProfile(
                img.convert("RGB"),
                src_profile,
                srgb_profile,
                outputMode="RGB",
            )
            if converted is None:
                return img, None
            converted.putalpha(alpha)
            return converted, srgb_bytes

        if img.mode == "LA":
            alpha = img.getchannel("A")
            converted = ImageCms.profileToProfile(
                img.getchannel("L"),
                src_profile,
                srgb_profile,
                outputMode="RGB",
            )
            if converted is None:
                return img, None
            converted.putalpha(alpha)
            return converted, srgb_bytes

        converted = ImageCms.profileToProfile(
            img,
            src_profile,
            srgb_profile,
            outputMode="RGB",
        )
        if converted is None:
            return img, None
        return converted, srgb_bytes
    except (ImageCms.PyCMSError, OSError, ValueError):
        return img, None


def _normalize_mode_and_color(
    img: Image.Image,
    icc_profile: bytes | None,
    color_space: ColorSpace,
) -> tuple[Image.Image, bytes | None]:
    if img.mode == "P":
        img = img.convert("RGBA" if "transparency" in img.info else "RGB")
    elif img.mode == "1":
        img = img.convert("L")
    elif img.mode not in _INTERMEDIATE_MODES:
        img = img.convert("RGBA" if "A" in img.mode else "RGB")

    icc_out: bytes | None = None
    if color_space is ColorSpace.SRGB:
        if icc_profile:
            img, icc_out = _convert_to_srgb(img, icc_profile)
    else:
        icc_out = icc_profile

    if img.mode == "CMYK":
        img = img.convert("RGB")
        # A CMYK ICC profile is invalid once pixels have been converted to RGB.
        if color_space is ColorSpace.PRESERVE:
            icc_out = None

    if img.mode not in _PNG_COMPATIBLE_MODES:
        img = img.convert("RGBA" if "A" in img.mode else "RGB")

    return img, icc_out


def _apply_resize(img: Image.Image, config: ImageConfig) -> Image.Image:
    resize_cfg = config.resize
    if not resize_cfg.enabled:
        return img

    max_w = resize_cfg.max_width
    max_h = resize_cfg.max_height

    if resize_cfg.preserve_aspect_ratio:
        box_w = max_w if max_w is not None else sys.maxsize
        box_h = max_h if max_h is not None else sys.maxsize
        if img.width > box_w or img.height > box_h:
            resized = img.copy()
            resized.thumbnail((box_w, box_h), Image.Resampling.LANCZOS)
            return resized
        return img

    target_w = max_w if max_w is not None else img.width
    target_h = max_h if max_h is not None else img.height
    return img.resize((target_w, target_h), Image.Resampling.LANCZOS)


def _apply_metadata_policy(
    exif_bytes: bytes | None,
    policy: MetadataPolicy,
    *,
    transposed: bool,
) -> bytes | None:
    if policy is MetadataPolicy.STRIP_ALL:
        return None

    if policy is MetadataPolicy.STRIP_GPS:
        exif = _load_exif(exif_bytes)
        if exif is None:
            return None
        if _EXIF_GPS_IFD_TAG in exif:
            del exif[_EXIF_GPS_IFD_TAG]
        if transposed and _EXIF_ORIENTATION_TAG in exif:
            exif[_EXIF_ORIENTATION_TAG] = 1
        if len(exif) == 0:
            return None
        try:
            serialized = exif.tobytes()
        except (OSError, ValueError, TypeError):
            return None
        return serialized or None

    if exif_bytes and transposed:
        exif = _load_exif(exif_bytes)
        if exif is None:
            return exif_bytes
        if _EXIF_ORIENTATION_TAG in exif:
            exif[_EXIF_ORIENTATION_TAG] = 1
        try:
            serialized = exif.tobytes()
        except (OSError, ValueError, TypeError):
            return exif_bytes
        return serialized or exif_bytes

    return exif_bytes


def normalize_image(decoded: DecodedImage, config: ImageConfig) -> NormalizedImage:
    """Normalize a decoded image according to ``config`` before PNG encoding."""
    img = decoded.image
    transposed = False

    if config.auto_orient_exif:
        if decoded.exif_bytes and "exif" not in img.info:
            img = img.copy()
            img.info["exif"] = decoded.exif_bytes
        orientation = _get_exif_orientation(img, decoded.exif_bytes)
        transposed_img = ImageOps.exif_transpose(img)
        if transposed_img is not None:
            img = transposed_img
        transposed = orientation in _NON_IDENTITY_ORIENTATIONS

    img, icc_out = _normalize_mode_and_color(img, decoded.icc_profile, config.color_space)
    img = _apply_resize(img, config)
    exif_out = _apply_metadata_policy(
        decoded.exif_bytes,
        config.metadata_policy,
        transposed=transposed,
    )
    needs_pop_icc = icc_out is None and "icc_profile" in img.info
    needs_pop_exif = exif_out is None and "exif" in img.info
    if needs_pop_icc or needs_pop_exif:
        if img is decoded.image:
            img = img.copy()
        if needs_pop_icc:
            img.info.pop("icc_profile", None)
        if needs_pop_exif:
            img.info.pop("exif", None)
    return NormalizedImage(image=img, exif_bytes=exif_out, icc_profile=icc_out)
