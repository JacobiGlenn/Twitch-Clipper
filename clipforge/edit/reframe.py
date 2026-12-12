"""9:16 filter graphs. The caller passes canvas size from config."""

from __future__ import annotations

from clipforge.core.config import AppConfig
from clipforge.core.models import FaceRect, LayoutPlan, MediaProbe


def choose_layout(
    probe: MediaProbe,
    facecam: FaceRect | None,
    config: AppConfig,
    override: str | None,
) -> LayoutPlan:
    """Pick a layout and record upscale warnings."""
    video = probe.video
    width = video.width if video else config.encode.width
    height = video.height if video else config.encode.height
    layout = override or (config.reframe.default_layout if facecam else "blur_fill")
    if layout not in {"stack", "blur_fill", "smart_pan", "face_focus"}:
        layout = "blur_fill"
    if layout in {"stack", "face_focus", "smart_pan"} and facecam is None and layout != "smart_pan":
        layout = "blur_fill"
    scale = config.encode.width / max(width, 1)
    low = height < config.reframe.low_source_height
    warnings: list[str] = []
    if scale > config.reframe.upscale_warn:
        warnings.append(
            f"Source width {width}px would be scaled by {scale:.2f}, above the {config.reframe.upscale_warn} warning."
        )
    if low:
        warnings.append(f"Source height {height}px is under {config.reframe.low_source_height}p.")
    pan_x = 0
    if video and layout in {"smart_pan", "face_focus"}:
        crop_w = max(2, int(round(height * config.encode.width / config.encode.height)))
        center = facecam.x + facecam.w // 2 if facecam else width // 2
        pan_x = int(max(0, min(width - crop_w, center - crop_w // 2)))
    return LayoutPlan(
        layout=layout,  # type: ignore[arg-type]
        facecam=facecam,
        pan_x=pan_x,
        upscale=scale,
        low_source_quality=low or scale > config.reframe.upscale_warn,
        warnings=warnings,
    )


def reframe_filter(plan: LayoutPlan, probe: MediaProbe, config: AppConfig, prefix: str, tag: str = "") -> str:
    """Filter chain from [vin{tag}] to [vout{tag}]. Labels are unique per tag."""
    width = config.encode.width
    height = config.encode.height
    video = probe.video
    src_w = video.width if video else width
    src_h = video.height if video else height
    vin = f"[vin{tag}]"
    vout = f"[vout{tag}]"
    base_l = f"[base{tag}]"
    prepared = f"{vin}{prefix},setsar=1{base_l}" if prefix else f"{vin}setsar=1{base_l}"
    if plan.layout == "stack" and plan.facecam is not None:
        top_h = int(height * config.reframe.stack_face_height_fraction)
        top_h -= top_h % 2
        bot_h = height - top_h
        face = plan.facecam
        return (
            f"{prepared};"
            f"{base_l}split[game{tag}][face{tag}];"
            f"[face{tag}]crop={face.w}:{face.h}:{face.x}:{face.y},scale={width}:{top_h}:flags=lanczos,setsar=1[top{tag}];"
            f"[game{tag}]scale={width}:{bot_h}:force_original_aspect_ratio=increase,crop={width}:{bot_h},setsar=1[bot{tag}];"
            f"[top{tag}][bot{tag}]vstack=inputs=2{vout}"
        )
    if plan.layout == "blur_fill":
        sigma = max(1, int(config.reframe.blur_sigma_px))
        return (
            f"{prepared};"
            f"{base_l}split[fg{tag}][bg{tag}];"
            f"[bg{tag}]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
            f"boxblur={sigma}:1,eq=brightness=-0.15[bgb{tag}];"
            f"[fg{tag}]scale={width}:-2:force_original_aspect_ratio=decrease,setsar=1[fgf{tag}];"
            f"[bgb{tag}][fgf{tag}]overlay=(W-w)/2:(H-h)/2{vout}"
        )
    crop_w = max(2, int(round(src_h * width / height)))
    crop_w -= crop_w % 2
    crop_w = min(crop_w, src_w - (src_w % 2))
    x = min(plan.pan_x, max(0, src_w - crop_w))
    return f"{vin}{prefix},setsar=1,crop={crop_w}:{src_h}:{x}:0,scale={width}:{height}:flags=lanczos,setsar=1{vout}"
