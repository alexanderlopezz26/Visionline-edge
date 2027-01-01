"""Extensible camera acquisition adapters, image quality verification, and guided station commissioning.

Explicitly enforces engineering honesty:
- Directory replay / recorded image adapters are reproducibly verified from local files.
- USB/UVC webcams are never promoted as universal industrial camera compatibility.
- RTSP and GigE Vision / GenICam adapters validate URIs and SDK availability, and require
  physical hardware + SDK commissioning before being marked verified.
"""
from __future__ import annotations

import importlib.util
import io
import ipaddress
import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
from django.conf import settings
from PIL import Image

from .dataset import IMAGE_SUFFIXES
from .models import InspectionRecipe, PlantProfile
from .vision import InvalidImage, capture_telemetry, decode, digest, image_bytes

_VALID_RESOLUTION = re.compile(r"^\d{2,5}x\d{2,5}$")


@dataclass(frozen=True)
class CameraCapabilities:
    supports_exposure: bool
    supports_gain: bool
    supports_focus: bool
    supports_hardware_trigger: bool
    industrial_grade: bool
    sdk_requirement: str


def assess_image_quality(raw: bytes) -> dict:
    """Measure real optical & photometric quality metrics on a captured image frame."""
    img = decode(raw, resize=False)
    width, height = img.size
    rgb = np.asarray(img, dtype=np.float32) / np.float32(255.0)
    tel = capture_telemetry(rgb, source_resolution=(width, height))

    gray = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    # 3x3 Laplacian variance proxy for focus/sharpness (scale-consistent on capped 320px view)
    sample_img = img.convert("L")
    sample_img.thumbnail((320, 320))
    g = np.asarray(sample_img, dtype=np.float32) / np.float32(255.0)
    padded = np.pad(g, 1, mode="edge")
    lap = (
        padded[:-2, 1:-1] + padded[2:, 1:-1] + padded[1:-1, :-2] + padded[1:-1, 2:]
        - 4.0 * padded[1:-1, 1:-1]
    )
    sharpness = float(np.var(lap) * 10000.0)

    # Highlight & shadow clipping ratios
    shadow_clip_pct = float(np.mean(gray <= 0.02) * 100.0)
    highlight_clip_pct = float(np.mean(gray >= 0.98) * 100.0)

    # Dynamic range (p95 - p05)
    p05, p95 = float(np.percentile(gray, 5)), float(np.percentile(gray, 95))
    dynamic_range = max(0.0, p95 - p05)

    issues: list[str] = []
    status = "pass"

    if width < 128 or height < 128:
        status = "fail"
        issues.append(f"Resolution {width}x{height} is below minimum 128x128.")
    if tel["mean_luma"] < 0.12:
        status = "fail"
        issues.append("Frame is severely underexposed (mean luminance < 0.12). Increase exposure or lighting.")
    elif tel["mean_luma"] > 0.90:
        status = "fail"
        issues.append("Frame is severely overexposed (mean luminance > 0.90). Reduce exposure or gain.")
    elif tel["mean_luma"] < 0.20 or tel["mean_luma"] > 0.82:
        if status == "pass":
            status = "warn"
        issues.append("Luminance is near operating bounds; fine-tune exposure or LED intensity.")

    if tel["std_luma"] < 0.04:
        status = "fail"
        issues.append("Extremely low image contrast (std < 0.04); check lens cap, lighting, or focus.")
    elif tel["std_luma"] < 0.08:
        if status == "pass":
            status = "warn"
        issues.append("Low contrast; verify lighting angle and aperture.")

    if highlight_clip_pct > 15.0:
        if status == "pass":
            status = "warn"
        issues.append(f"Specular highlight clipping on {highlight_clip_pct:.1f}% of pixels.")
    if sharpness < 1.2:
        if status == "pass":
            status = "warn"
        issues.append("Low edge sharpness detected; verify camera focus distance.")

    return {
        "status": status,
        "resolution": [width, height],
        "sha256": digest(raw),
        "mean_luma": tel["mean_luma"],
        "std_luma": tel["std_luma"],
        "dynamic_range": round(dynamic_range, 4),
        "sharpness_score": round(sharpness, 2),
        "shadow_clip_pct": round(shadow_clip_pct, 2),
        "highlight_clip_pct": round(highlight_clip_pct, 2),
        "issues": issues,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def normalize_camera_params(raw_params: dict | None) -> dict:
    """Validate and normalize optical, exposure, gain, focus, and lighting settings."""
    src = raw_params if isinstance(raw_params, dict) else {}
    resolution = str(src.get("resolution") or "1280x960").strip()
    if not _VALID_RESOLUTION.match(resolution):
        raise ValueError("resolution must use WxH format (e.g. 1280x960)")

    def _num(key: str, default: float, lo: float, hi: float) -> float:
        val = src.get(key, default)
        if val in (None, ""):
            return default
        f = float(val)
        if not np.isfinite(f) or not lo <= f <= hi:
            raise ValueError(f"{key} must be between {lo} and {hi}")
        return round(f, 3)

    focus_mode = str(src.get("focus_mode") or "manual").strip().lower()
    if focus_mode not in {"manual", "auto", "fixed"}:
        raise ValueError("focus_mode must be manual, auto, or fixed")

    lighting_mode = str(src.get("lighting_mode") or src.get("lighting") or "Controlled LED ring").strip()[:80]
    return {
        "resolution": resolution,
        "fps": int(_num("fps", 15, 1, 240)),
        "exposure_us": int(_num("exposure_us", 4000, 50, 2000000)),
        "gain_db": _num("gain_db", 0.0, 0.0, 48.0),
        "focus_mode": focus_mode,
        "focus_distance_mm": _num("focus_distance_mm", 350.0, 10.0, 10000.0),
        "lighting": lighting_mode,
        "lighting_mode": lighting_mode,
        "lighting_intensity_pct": int(_num("lighting_intensity_pct", 75, 0, 100)),
        "lighting_color_k": int(_num("lighting_color_k", 5500, 2500, 10000)),
    }


class CameraAdapter(ABC):
    source_type: str
    capabilities: CameraCapabilities

    def __init__(self, plant: PlantProfile):
        self.plant = plant

    @abstractmethod
    def probe(self) -> dict:
        """Inspect device/source availability and return honest connection & commissioning status."""

    @abstractmethod
    def test_capture(self) -> tuple[bytes | None, dict]:
        """Acquire a single test frame (if supported/available) plus diagnostic metadata."""


class DirectoryReplayAdapter(CameraAdapter):
    source_type = PlantProfile.SourceType.DIRECTORY_REPLAY
    capabilities = CameraCapabilities(
        supports_exposure=False,
        supports_gain=False,
        supports_focus=False,
        supports_hardware_trigger=False,
        industrial_grade=False,
        sdk_requirement="Built-in local filesystem replay (reproducible offline captures)",
    )

    def _resolve_dir(self) -> Path:
        from . import plant_ops

        if self.plant.source_uri:
            return plant_ops.resolve_safe_path(self.plant.source_uri, must_exist=True, expect_dir=True)
        return settings.REPLAY_ROOT.resolve()

    def probe(self) -> dict:
        try:
            root = self._resolve_dir()
            files = sorted(
                p for p in root.iterdir()
                if p.is_file() and not p.is_symlink() and p.suffix.lower() in IMAGE_SUFFIXES
            )
            return {
                "connected": len(files) > 0,
                "verified": len(files) > 0,
                "mode": "recorded_replay",
                "hardware_validated": False,
                "adapter": "DirectoryReplayAdapter",
                "capabilities": self.capabilities.__dict__,
                "image_count": len(files),
                "message": (
                    f"Verified local replay directory ({len(files)} recorded images)."
                    if files
                    else "Replay directory exists but contains no PNG/JPEG images."
                ),
            }
        except (OSError, ValueError) as exc:
            return {
                "connected": False,
                "verified": False,
                "mode": "recorded_replay",
                "hardware_validated": False,
                "adapter": "DirectoryReplayAdapter",
                "capabilities": self.capabilities.__dict__,
                "image_count": 0,
                "message": str(exc),
            }

    def test_capture(self) -> tuple[bytes | None, dict]:
        try:
            root = self._resolve_dir()
            for path in sorted(root.iterdir()):
                if not path.is_file() or path.is_symlink() or path.suffix.lower() not in IMAGE_SUFFIXES:
                    continue
                raw = image_bytes(path)
                try:
                    quality = assess_image_quality(raw)
                except InvalidImage:
                    continue
                return raw, {
                    "captured": True,
                    "source_file": path.name,
                    "mode": "recorded_replay",
                    "hardware_validated": False,
                    "quality": quality,
                }
            return None, {"captured": False, "error": "No valid PNG/JPEG image found in replay directory."}
        except (OSError, ValueError) as exc:
            return None, {"captured": False, "error": str(exc)}


class StaticImageAdapter(CameraAdapter):
    source_type = PlantProfile.SourceType.STATIC_IMAGE
    capabilities = CameraCapabilities(
        supports_exposure=False,
        supports_gain=False,
        supports_focus=False,
        supports_hardware_trigger=False,
        industrial_grade=False,
        sdk_requirement="Built-in single-image file reader",
    )

    def probe(self) -> dict:
        from . import plant_ops

        if not self.plant.source_uri:
            return {
                "connected": False,
                "verified": False,
                "mode": "recorded_media",
                "hardware_validated": False,
                "adapter": "StaticImageAdapter",
                "capabilities": self.capabilities.__dict__,
                "message": "Configured as offline media source. Provide a safe file path inside workspace or use directory replay.",
            }
        try:
            path = plant_ops.resolve_safe_path(self.plant.source_uri, must_exist=True, expect_dir=False)
            ok = path.suffix.lower() in IMAGE_SUFFIXES
            return {
                "connected": ok,
                "verified": ok,
                "mode": "recorded_media",
                "hardware_validated": False,
                "adapter": "StaticImageAdapter",
                "capabilities": self.capabilities.__dict__,
                "message": f"Static image file ready ({path.name})." if ok else "Unsupported image format.",
            }
        except (OSError, ValueError) as exc:
            return {
                "connected": False,
                "verified": False,
                "mode": "recorded_media",
                "hardware_validated": False,
                "adapter": "StaticImageAdapter",
                "capabilities": self.capabilities.__dict__,
                "message": str(exc),
            }

    def test_capture(self) -> tuple[bytes | None, dict]:
        from . import plant_ops

        if not self.plant.source_uri:
            return None, {"captured": False, "error": "No static image path configured."}
        try:
            path = plant_ops.resolve_safe_path(self.plant.source_uri, must_exist=True, expect_dir=False)
            raw = image_bytes(path)
            return raw, {
                "captured": True,
                "source_file": path.name,
                "mode": "recorded_media",
                "hardware_validated": False,
                "quality": assess_image_quality(raw),
            }
        except (OSError, ValueError, InvalidImage) as exc:
            return None, {"captured": False, "error": str(exc)}


def discover_os_uvc_cameras() -> list[dict]:
    """Discover local USB/UVC cameras read-only via OS interfaces (never claims industrial GigE certification)."""
    devices: list[dict] = []
    if os.name == "nt":
        try:
            import winreg

            key_path = r"SYSTEM\CurrentControlSet\Control\DeviceClasses\{e5323777-f976-4f5b-9b55-b94699c46e44}"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as root_key:
                count = min(winreg.QueryInfoKey(root_key)[0], 32)
                for idx in range(count):
                    sub = winreg.EnumKey(root_key, idx)
                    try:
                        with winreg.OpenKey(root_key, sub + r"\#GLOBAL\Device Parameters") as dp:
                            friendly, _ = winreg.QueryValueEx(dp, "FriendlyName")
                    except OSError:
                        continue
                    vid_pid = re.search(r"VID_[0-9A-Fa-f]{4}&PID_[0-9A-Fa-f]{4}", sub)
                    devices.append({
                        "name": str(friendly).strip()[:80],
                        "device_id": vid_pid.group(0).upper() if vid_pid else f"UVC-{idx}",
                        "source_type": PlantProfile.SourceType.USB_CAMERA,
                        "source_uri": str(len(devices)),
                        "detected_physically": True,
                        "industrial_certified": False,
                        "platform": "windows_uvc",
                        "note": "Physical OS USB/UVC device identified; consumer webcams do NOT certify industrial GigE Vision compatibility.",
                    })
        except OSError:
            pass
    elif Path("/dev").is_dir():
        for node in sorted(Path("/dev").glob("video*"))[:16]:
            devices.append({
                "name": f"V4L2 Device ({node.name})",
                "device_id": node.name,
                "source_type": PlantProfile.SourceType.USB_CAMERA,
                "source_uri": str(node),
                "detected_physically": True,
                "industrial_certified": False,
                "platform": "linux_v4l2",
                "note": "V4L2 video node detected; requires on-site optical and capture verification.",
            })
    return devices


def discover_local_devices() -> dict:
    """Discover local replay directories, OS UVC cameras, and report SDK readiness for RTSP / GigE Vision."""
    replay_sources: list[dict] = []
    candidate_dirs = [settings.REPLAY_ROOT.resolve()]
    demo_replay = (settings.BASE_DIR / "data" / "demo" / "replay").resolve()
    if demo_replay not in candidate_dirs and demo_replay.is_dir():
        candidate_dirs.append(demo_replay)

    for folder in candidate_dirs:
        if not folder.is_dir():
            continue
        count = sum(
            1 for p in folder.iterdir()
            if p.is_file() and not p.is_symlink() and p.suffix.lower() in IMAGE_SUFFIXES
        )
        rel = (
            folder.relative_to(settings.BASE_DIR.resolve()).as_posix()
            if settings.BASE_DIR.resolve() in folder.parents
            else ""
        )
        replay_sources.append({
            "name": f"Local Replay ({folder.name})",
            "source_type": PlantProfile.SourceType.DIRECTORY_REPLAY,
            "source_uri": rel,
            "image_count": count,
            "verified": count > 0,
            "industrial_certified": False,
            "note": f"Reproducible offline image folder ({count} PNG/JPEG files).",
        })

    uvc_cameras = discover_os_uvc_cameras()
    has_cv2 = importlib.util.find_spec("cv2") is not None
    has_harvesters = importlib.util.find_spec("harvesters") is not None
    return {
        "discovered_at": datetime.now(timezone.utc).isoformat(),
        "replay_sources": replay_sources,
        "usb_uvc_devices": uvc_cameras,
        "sdk_readiness": {
            "opencv_uvc_installed": has_cv2,
            "harvesters_genicam_installed": has_harvesters,
            "gige_vision_verified": False,
            "rtsp_verified": False,
        },
        "honesty_notice": (
            "Discovering a local USB webcam or replay folder does NOT certify industrial GigE Vision / GenICam "
            "or RTSP camera compatibility. Physical hardware + vendor SDK commissioning is required."
        ),
    }


def save_test_capture_preview(plant: PlantProfile, raw: bytes) -> str:
    """Persist a resized PNG preview of the latest commissioning test capture inside artifacts/commissioning/."""
    img = decode(raw, resize=False)
    img.thumbnail((640, 480))
    out_dir = (settings.BASE_DIR / "artifacts" / "commissioning").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{plant.id}-latest.png"
    img.save(out_path, format="PNG")
    if settings.BASE_DIR.resolve() in out_path.parents:
        return out_path.relative_to(settings.BASE_DIR.resolve()).as_posix()
    return str(out_path)


class UsbCameraAdapter(CameraAdapter):
    source_type = PlantProfile.SourceType.USB_CAMERA
    capabilities = CameraCapabilities(
        supports_exposure=True,
        supports_gain=True,
        supports_focus=True,
        supports_hardware_trigger=False,
        industrial_grade=False,
        sdk_requirement="Optional OpenCV (cv2) UVC backend; consumer webcams are NOT industrial-grade certified.",
    )

    def probe(self) -> dict:
        has_cv2 = importlib.util.find_spec("cv2") is not None
        device_idx = (self.plant.source_uri or "0").strip()
        detected = discover_os_uvc_cameras()
        return {
            "connected": False,
            "verified": False,
            "mode": "physical_camera_unverified",
            "hardware_validated": False,
            "adapter": "UsbCameraAdapter",
            "driver_installed": has_cv2,
            "device_index": device_idx,
            "detected_devices": detected,
            "detected_nodes": [d["device_id"] for d in detected],
            "capabilities": self.capabilities.__dict__,
            "message": (
                f"USB UVC adapter configured ({len(detected)} OS camera device(s) detected; NOT industrial-grade certified). "
                + (
                    "OpenCV backend detected; run an on-site hardware capture check to validate optics and exposure."
                    if has_cv2
                    else "Install optional OpenCV UVC driver on the edge host to test USB capture; a webcam test never certifies industrial GigE compatibility."
                )
            ),
        }

    def test_capture(self) -> tuple[bytes | None, dict]:
        if importlib.util.find_spec("cv2") is None:
            return None, {
                "captured": False,
                "hardware_validated": False,
                "error": (
                    "USB capture driver (cv2) is not installed in the portable core runtime. "
                    "Use recorded replay or install optional edge camera drivers on the target host."
                ),
            }
        # Only attempt real UVC grab when explicitly enabled on a physical edge host
        if os.environ.get("VISIONLINE_ALLOW_LIVE_USB") != "1":
            return None, {
                "captured": False,
                "hardware_validated": False,
                "error": "Live USB capture is gated behind VISIONLINE_ALLOW_LIVE_USB=1 for safety.",
            }
        import cv2  # pragma: no cover - hardware-dependent path

        idx = int(self.plant.source_uri) if (self.plant.source_uri or "").isdigit() else 0
        cap = cv2.VideoCapture(idx)
        try:
            ok, frame = cap.read()
            if not ok or frame is None:
                return None, {"captured": False, "hardware_validated": False, "error": f"Failed to read frame from USB index {idx}."}
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            buf = io.BytesIO()
            Image.fromarray(rgb).save(buf, format="PNG")
            raw = buf.getvalue()
            return raw, {
                "captured": True,
                "hardware_validated": True,
                "industrial_certified": False,
                "warning": "Validated on local USB UVC camera only; does NOT certify industrial GigE Vision compatibility.",
                "quality": assess_image_quality(raw),
            }
        finally:
            cap.release()


class RtspStreamAdapter(CameraAdapter):
    source_type = PlantProfile.SourceType.RTSP_STREAM
    capabilities = CameraCapabilities(
        supports_exposure=False,
        supports_gain=False,
        supports_focus=False,
        supports_hardware_trigger=False,
        industrial_grade=False,
        sdk_requirement="RTSP/FFmpeg/GStreamer edge stream reader on site LAN.",
    )

    def probe(self) -> dict:
        uri = (self.plant.source_uri or "").strip()
        parsed = urlsplit(uri) if uri else None
        uri_valid = bool(parsed and parsed.scheme in {"rtsp", "rtsps"} and parsed.hostname)
        return {
            "connected": False,
            "verified": False,
            "mode": "physical_camera_unverified",
            "hardware_validated": False,
            "adapter": "RtspStreamAdapter",
            "uri_valid": uri_valid,
            "capabilities": self.capabilities.__dict__,
            "message": (
                f"RTSP URI syntax valid ({parsed.scheme}://{parsed.hostname}); requires live stream commissioning and jitter verification."
                if uri_valid
                else "Invalid or empty RTSP URI. Expected rtsp://<host>:<port>/<stream> and live on-site commissioning."
            ),
        }

    def test_capture(self) -> tuple[bytes | None, dict]:
        return None, {
            "captured": False,
            "hardware_validated": False,
            "error": "RTSP live capture requires an active RTSP camera stream and site network commissioning (not verified from static files).",
        }


class GigEVisionAdapter(CameraAdapter):
    source_type = PlantProfile.SourceType.GIGE_VISION
    capabilities = CameraCapabilities(
        supports_exposure=True,
        supports_gain=True,
        supports_focus=True,
        supports_hardware_trigger=True,
        industrial_grade=True,
        sdk_requirement="GenICam / GenTL Producer (.cti) + Harvesters or vendor SDK (Basler pylon / Allied Vision Vimba / FLIR Spinnaker).",
    )

    def probe(self) -> dict:
        uri = (self.plant.source_uri or "").strip()
        parsed = urlsplit(uri) if uri else None
        host = parsed.hostname if parsed and parsed.scheme in {"gige", "genicam"} else uri
        ip_valid = False
        if host:
            try:
                ipaddress.ip_address(host)
                ip_valid = True
            except ValueError:
                ip_valid = False
        has_harvesters = importlib.util.find_spec("harvesters") is not None
        return {
            "connected": False,
            "verified": False,
            "mode": "physical_camera_unverified",
            "hardware_validated": False,
            "adapter": "GigEVisionAdapter",
            "ip_valid": ip_valid,
            "genicam_sdk_detected": has_harvesters,
            "capabilities": self.capabilities.__dict__,
            "message": (
                "GigE Vision / GenICam acquisition requires physical industrial camera hardware and a verified GenTL/vendor SDK. "
                "Not verified from recorded image files or webcam tests."
            ),
        }

    def test_capture(self) -> tuple[bytes | None, dict]:
        return None, {
            "captured": False,
            "hardware_validated": False,
            "error": (
                "GigE Vision test capture blocked: no commissioned GenTL/GenICam hardware camera detected. "
                "Validate with physical GigE Vision hardware and vendor SDK."
            ),
        }


ADAPTER_REGISTRY: dict[str, type[CameraAdapter]] = {
    PlantProfile.SourceType.DIRECTORY_REPLAY: DirectoryReplayAdapter,
    PlantProfile.SourceType.STATIC_IMAGE: StaticImageAdapter,
    PlantProfile.SourceType.VIDEO_FILE: StaticImageAdapter,
    PlantProfile.SourceType.USB_CAMERA: UsbCameraAdapter,
    PlantProfile.SourceType.RTSP_STREAM: RtspStreamAdapter,
    PlantProfile.SourceType.GIGE_VISION: GigEVisionAdapter,
}


def get_camera_adapter(plant: PlantProfile) -> CameraAdapter:
    cls = ADAPTER_REGISTRY.get(plant.source_type, GigEVisionAdapter)
    return cls(plant)


def build_commissioning_checklist(plant: PlantProfile, recipe: InspectionRecipe | None = None) -> dict:
    """Evaluate all guided commissioning steps for a station profile and active recipe."""
    from . import plant_ops

    adapter = get_camera_adapter(plant)
    probe_result = adapter.probe()
    params = plant.camera_params if isinstance(plant.camera_params, dict) else {}
    state = plant.commissioning_state if isinstance(plant.commissioning_state, dict) else {}
    last_quality = state.get("last_quality")
    active_recipe = recipe or plant_ops.get_active_recipe()
    deployed = plant_ops.get_deployed_model(active_recipe) if active_recipe else None

    steps = [
        {
            "key": "device_identification",
            "title": "Device identification (Plant -> Camera)",
            "completed": bool(plant.plant_name and plant.line_name and plant.station_name and plant.camera_name),
            "detail": f"{plant.plant_name} / {plant.line_name} / {plant.station_name} / {plant.camera_name}",
        },
        {
            "key": "connection_probe",
            "title": "Connection & adapter verification",
            "completed": bool(probe_result.get("verified")),
            "detail": probe_result.get("message", ""),
        },
        {
            "key": "optical_parameters",
            "title": "Resolution, exposure, gain, focus & lighting",
            "completed": bool(params.get("resolution") and params.get("exposure_us") and params.get("lighting")),
            "detail": (
                f"{params.get('resolution', '—')}, {params.get('exposure_us', '—')} us, "
                f"gain {params.get('gain_db', 0)} dB, {params.get('lighting', '—')}"
            ),
        },
        {
            "key": "image_quality",
            "title": "Test capture & image quality check",
            "completed": bool(last_quality and last_quality.get("status") in {"pass", "warn"}),
            "detail": (
                f"Quality {last_quality.get('status').upper()} (sharpness {last_quality.get('sharpness_score')}, "
                f"luma {last_quality.get('mean_luma')})"
                if last_quality
                else "Run test capture to verify sharpness, luminance, contrast, and clipping."
            ),
        },
        {
            "key": "roi_and_calibration",
            "title": "ROI region & model calibration",
            "completed": bool(active_recipe and (len(active_recipe.zones or []) > 0 or deployed is not None)),
            "detail": (
                f"{len(active_recipe.zones or [])} zones configured; "
                + (f"deployed model {deployed.version_tag}" if deployed else "baseline calibration active")
                if active_recipe
                else "No recipe assigned."
            ),
        },
        {
            "key": "sku_recipe_binding",
            "title": "SKU -> Recipe -> Model association",
            "completed": bool(active_recipe and active_recipe.product_code),
            "detail": (
                f"SKU {active_recipe.product_code} -> {active_recipe.name} "
                f"({deployed.version_tag if deployed else 'default-env'})"
                if active_recipe
                else "Bind a product SKU and recipe."
            ),
        },
    ]
    done = sum(1 for s in steps if s["completed"])
    return {
        "completed_steps": done,
        "total_steps": len(steps),
        "progress_pct": int(round(done * 100 / len(steps))),
        "probe": probe_result,
        "last_quality": last_quality,
        "steps": steps,
    }
