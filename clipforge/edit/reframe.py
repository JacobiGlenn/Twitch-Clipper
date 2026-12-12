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
    pan_fraction = config.editor.pan_default
    if video and layout in {"smart_pan", "face_focus"}:
        crop_w = max(2, int(round(height * config.encode.width / config.encode.height)))
        travel = max(1, width - crop_w)
        pan_fraction = pan_x / travel
    return LayoutPlan(
        layout=layout,  # type: ignore[arg-type]
        facecam=facecam,
        pan_x=pan_x,
        pan_fraction=pan_fraction,
        zoom=config.editor.zoom_default,
        upscale=scale,
        low_source_quality=low or scale > config.reframe.upscale_warn,
        warnings=warnings,
    )


def pan_pixels(plan: LayoutPlan, probe: MediaProbe, config: AppConfig) -> int:
    """Crop origin in source pixels from pan_fraction, falling back to pan_x."""
    video = probe.video
    src_w = video.width if video else config.encode.width
    src_h = video.height if video else config.encode.height
    crop_w = max(2, int(round(src_h * config.encode.width / config.encode.height)))
    crop_w -= crop_w % 2
    crop_w = min(crop_w, src_w - (src_w % 2))
    travel = max(0, src_w - crop_w)
    if travel == 0:
        return 0
    if abs(plan.pan_fraction - config.editor.pan_default) < 1e-6 and plan.pan_x:
        return min(plan.pan_x, travel)
    return int(round(max(0.0, min(1.0, plan.pan_fraction)) * travel))


def reframe_filter(plan: LayoutPlan, probe: MediaProbe, config: AppConfig, prefix: str, tag: str = "") -> str:
    """Filter chain from [vin{tag}] to [vout{tag}]. Labels are unique per tag."""
    width = config.encode.width
    height = config.encode.height
    video = probe.video
    src_w = video.width if video else width
    src_h = video.height if video else height
    vin = f"[vin{tag}]"
    vout = f"[vout{tag}]"
    composed = f"[comp{tag}]"
    zoom = plan.zoom if plan.zoom > 0 else config.editor.zoom_default
    zoomed = abs(zoom - config.editor.zoom_default) > 0.001
    out_label = composed if zoomed else vout
    base_l = f"[base{tag}]"
    prepared = f"{vin}{prefix},setsar=1{base_l}" if prefix else f"{vin}setsar=1{base_l}"
    layout = plan.layout
    if zoom < config.editor.zoom_default:
        layout = "blur_fill"
    if layout == "stack" and plan.facecam is not None:
        top_h = int(height * config.reframe.stack_face_height_fraction)
        top_h -= top_h % 2
        bot_h = height - top_h
        face = plan.facecam
        chain = (
            f"{prepared};"
            f"{base_l}split[game{tag}][face{tag}];"
            f"[face{tag}]crop={face.w}:{face.h}:{face.x}:{face.y},scale={width}:{top_h}:flags=lanczos,setsar=1[top{tag}];"
            f"[game{tag}]scale={width}:{bot_h}:force_original_aspect_ratio=increase,crop={width}:{bot_h},setsar=1[bot{tag}];"
            f"[top{tag}][bot{tag}]vstack=inputs=2{out_label}"
        )
    elif layout == "blur_fill":
        sigma = max(1, int(config.reframe.blur_sigma_px))
        fg_scale = zoom if zoom < config.editor.zoom_default else config.editor.zoom_default
        fg_w = max(2, int(round(width * fg_scale)))
        fg_w -= fg_w % 2
        pan = max(0.0, min(1.0, plan.pan_fraction))
        chain = (
            f"{prepared};"
            f"{base_l}split[fg{tag}][bg{tag}];"
            f"[bg{tag}]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
            f"boxblur={sigma}:1,eq=brightness=-0.15[bgb{tag}];"
            f"[fg{tag}]scale={fg_w}:-2:force_original_aspect_ratio=decrease,setsar=1[fgf{tag}];"
            f"[bgb{tag}][fgf{tag}]overlay=(W-w)*{pan:.4f}:(H-h)/2{out_label}"
        )
    else:
        crop_w = max(2, int(round(src_h * width / height)))
        crop_w -= crop_w % 2
        crop_w = min(crop_w, src_w - (src_w % 2))
        x = pan_pixels(plan, probe, config)
        chain = f"{vin}{prefix},setsar=1,crop={crop_w}:{src_h}:{x}:0,scale={width}:{height}:flags=lanczos,setsar=1{out_label}"
    if not zoomed:
        return chain
    if zoom < config.editor.zoom_default:
        return chain
    scaled_w = max(width, int(round(width * zoom)))
    scaled_h = max(height, int(round(height * zoom)))
    scaled_w -= scaled_w % 2
    scaled_h -= scaled_h % 2
    pan = max(0.0, min(1.0, plan.pan_fraction))
    crop_x = int(round((scaled_w - width) * pan))
    crop_y = max(0, (scaled_h - height) // 2)
    return (
        f"{chain};"
        f"{composed}scale={scaled_w}:{scaled_h}:flags=lanczos,crop={width}:{height}:{crop_x}:{crop_y},setsar=1{vout}"
    )
