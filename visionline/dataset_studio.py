"""Dataset preparation, defect labeling, duplicate detection, reproducible export, and human correction approval.

Strict governance rule:
- Operator corrections are recorded as reviewable evidence (pending approval).
- Approved corrections can be promoted into a versioned DatasetCollection,
  but VisionLine NEVER automatically retrains a model from human feedback without
  explicit engineering training, independent validation, and acceptance-gate verification.
"""
from __future__ import annotations

import io
import json
import math
import re
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone as dj_timezone

from .models import DatasetCollection, DatasetSample, Inspection, OperatorCorrection
from .validation_program import dhash_hamming, perceptual_dhash, tiny_fingerprint
from .vision import MAX_BYTES, InvalidImage, decode, digest

VALID_SPLITS = {choice[0] for choice in DatasetSample.Split.choices}
LABEL_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
DEFAULT_CATEGORIES = ["good", "scratch", "stain", "chip", "missing_feature", "unknown_product"]


def _datasets_root() -> Path:
    root = (settings.BASE_DIR / "artifacts" / "datasets").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def normalize_label(raw: str) -> str:
    cleaned = str(raw or "").strip().lower().replace(" ", "_")
    if not LABEL_PATTERN.match(cleaned):
        raise ValueError("Category/label must be 1-48 lowercase letters, digits, underscores, or dashes")
    return cleaned


def normalize_regions(regions: list[dict] | None) -> list[dict]:
    """Validate normalized [0.0, 1.0] defect bounding boxes."""
    if not regions:
        return []
    if not isinstance(regions, list) or len(regions) > 32:
        raise ValueError("Regions must be a list of at most 32 annotations")
    out: list[dict] = []
    for idx, item in enumerate(regions):
        if not isinstance(item, dict):
            raise ValueError("Each region must be a JSON object")
        try:
            x = float(item["x"])
            y = float(item["y"])
            w = float(item["w"])
            h = float(item["h"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Region must include finite numeric x, y, w, h") from exc
        if not all(math.isfinite(v) for v in (x, y, w, h)):
            raise ValueError("Region coordinates must be finite")
        if x < 0.0 or y < 0.0 or w <= 0.0 or h <= 0.0 or x + w > 1.0001 or y + h > 1.0001:
            raise ValueError("Region coordinates must lie inside [0.0, 1.0]")
        category = normalize_label(item.get("category") or "defect")
        note = str(item.get("note") or "").strip()[:120]
        out.append({
            "id": str(item.get("id") or f"reg-{idx + 1}")[:40],
            "category": category,
            "x": round(min(max(x, 0.0), 1.0), 6),
            "y": round(min(max(y, 0.0), 1.0), 6),
            "w": round(min(w, 1.0 - min(max(x, 0.0), 1.0)), 6),
            "h": round(min(h, 1.0 - min(max(y, 0.0), 1.0)), 6),
            "note": note,
        })
    return out


def ensure_default_collection() -> DatasetCollection:
    existing = DatasetCollection.objects.first()
    if existing is not None:
        return existing
    return DatasetCollection.objects.create(
        name="Station 01 Reference Dataset",
        product_code="SKU-DEFAULT-01",
        version_tag="v1.0",
        license_name="Internal / Authorized Plant Data (MIT Demo)",
        commercial_allowed=True,
        categories=list(DEFAULT_CATEGORIES),
        provenance={
            "origin": "VisionLine Dataset Studio",
            "created_by": "system",
            "notes": "Authorized dataset collection with strict train/calibration/validation/test isolation.",
        },
    )


def create_collection(
    *,
    name: str,
    product_code: str,
    version_tag: str = "v1.0",
    license_name: str = "Internal / Authorized Plant Data",
    commercial_allowed: bool = True,
    categories: list[str] | None = None,
    provenance: dict | None = None,
) -> DatasetCollection:
    clean_cats = ["good"]
    for raw in (categories or DEFAULT_CATEGORIES):
        lbl = normalize_label(raw)
        if lbl not in clean_cats:
            clean_cats.append(lbl)
    return DatasetCollection.objects.create(
        name=name.strip()[:100],
        product_code=product_code.strip()[:64],
        version_tag=version_tag.strip()[:48] or "v1.0",
        license_name=license_name.strip()[:80] or "Internal / Authorized Plant Data",
        commercial_allowed=bool(commercial_allowed),
        categories=clean_cats,
        provenance=provenance if isinstance(provenance, dict) else {},
    )


def detect_duplicate_in_collection(
    collection: DatasetCollection,
    sha256_hex: str,
    dhash_hex: str,
    *,
    target_split: str,
    max_hamming: int = 2,
    near_dup_mae: float = 0.003,
    candidate_thumb=None,
    exclude_sample_id=None,
) -> dict:
    """Detect exact SHA-256 and perceptual+pixel near-duplicates across a DatasetCollection.

    Uses both perceptual dHash AND 32x32 RGB MAE confirmation when candidate_thumb is provided,
    avoiding false duplicate blocks between two distinct fixed-fixture parts of the same SKU.
    """
    import numpy as np

    from . import plant_ops

    qs = DatasetSample.objects.filter(collection=collection)
    if exclude_sample_id is not None:
        qs = qs.exclude(pk=exclude_sample_id)

    exact = qs.filter(image_sha256=sha256_hex).first()
    if exact is not None:
        return {
            "is_duplicate": True,
            "match_type": "exact_sha256",
            "cross_split": exact.split != target_split,
            "existing_sample_id": str(exact.id),
            "existing_split": exact.split,
            "existing_filename": exact.filename,
            "existing_sha256": exact.image_sha256,
            "hamming_distance": 0,
        }

    if dhash_hex:
        for other in qs.only("id", "split", "filename", "image_sha256", "perceptual_hash", "storage_path")[:500]:
            if not other.perceptual_hash:
                continue
            dist = dhash_hamming(dhash_hex, other.perceptual_hash)
            if dist <= max_hamming:
                if candidate_thumb is not None:
                    try:
                        other_path = plant_ops.resolve_safe_path(other.storage_path, must_exist=True, expect_dir=False)
                        other_thumb = tiny_fingerprint(decode(other_path.read_bytes(), resize=False))
                        mae = float(np.mean(np.abs(candidate_thumb - other_thumb)))
                        if mae > near_dup_mae:
                            continue
                    except (OSError, ValueError, InvalidImage):
                        continue
                return {
                    "is_duplicate": True,
                    "match_type": "near_duplicate_dhash",
                    "cross_split": other.split != target_split,
                    "existing_sample_id": str(other.id),
                    "existing_split": other.split,
                    "existing_filename": other.filename,
                    "existing_sha256": other.image_sha256,
                    "hamming_distance": dist,
                }

    return {"is_duplicate": False, "match_type": None, "cross_split": False}


@transaction.atomic
def ingest_sample(
    collection: DatasetCollection,
    raw_bytes: bytes,
    *,
    filename: str,
    split: str = "train",
    label: str = "good",
    regions: list[dict] | None = None,
    capture_conditions: dict | None = None,
    source_origin: str = "manual_upload",
    block_cross_split_duplicates: bool = True,
) -> tuple[DatasetSample, dict]:
    """Strip EXIF, compute SHA-256 & perceptual dHash, check duplicates, and persist sample."""
    if not 0 < len(raw_bytes) <= MAX_BYTES:
        raise InvalidImage("Image must be between 1 byte and 8 MiB")
    if split not in VALID_SPLITS:
        raise ValueError(f"split must be one of {sorted(VALID_SPLITS)}")
    clean_label = normalize_label(label)
    if split in {"train", "calibration"} and clean_label != "good":
        raise ValueError("Train and calibration splits only accept normal ('good') reference images")

    clean_img = decode(raw_bytes, resize=False)
    buf = io.BytesIO()
    clean_img.save(buf, format="PNG")
    sanitized_bytes = buf.getvalue()

    # Fingerprint the sanitized RGB image so EXIF-stripped re-uploads still match exact duplicates
    sha = digest(sanitized_bytes)
    dhash = perceptual_dhash(clean_img)
    thumb = tiny_fingerprint(clean_img)

    dup_info = detect_duplicate_in_collection(
        collection, sha, dhash, target_split=split, candidate_thumb=thumb
    )
    if dup_info["is_duplicate"] and dup_info["cross_split"] and block_cross_split_duplicates:
        raise ValueError(
            f"Duplicate leakage blocked ({dup_info['match_type']}): matches "
            f"'{dup_info['existing_filename']}' already in split '{dup_info['existing_split']}'."
        )

    valid_regions = normalize_regions(regions)
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename or "capture.png").stem)[:60] or "capture"
    stored_name = f"{safe_stem}-{uuid.uuid4().hex[:6]}.png"

    dest_dir = _datasets_root() / str(collection.id) / split / clean_label
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / stored_name
    dest_path.write_bytes(sanitized_bytes)

    rel_path = (
        dest_path.relative_to(settings.BASE_DIR).as_posix()
        if settings.BASE_DIR.resolve() in dest_path.resolve().parents
        else str(dest_path)
    )

    cats = list(collection.categories or ["good"])
    if clean_label not in cats:
        cats.append(clean_label)
        collection.categories = cats
        collection.save(update_fields=["categories", "updated_at"])

    sample = DatasetSample.objects.create(
        collection=collection,
        filename=stored_name,
        split=split,
        label=clean_label,
        is_anomalous=(clean_label != "good"),
        regions=valid_regions,
        capture_conditions=capture_conditions if isinstance(capture_conditions, dict) else {},
        image_sha256=sha,
        perceptual_hash=dhash,
        duplicate_of=dup_info.get("existing_sha256", "") if dup_info["is_duplicate"] else "",
        storage_path=rel_path,
        source_origin=str(source_origin)[:120],
    )
    return sample, dup_info


@transaction.atomic
def update_sample_annotation(
    sample: DatasetSample,
    *,
    label: str | None = None,
    split: str | None = None,
    regions: list[dict] | None = None,
    capture_conditions: dict | None = None,
) -> DatasetSample:
    """Update label, split, normalized defect regions, or capture metadata with split-leakage checks."""
    target_split = split if split is not None else sample.split
    target_label = normalize_label(label) if label is not None else sample.label

    if target_split not in VALID_SPLITS:
        raise ValueError(f"split must be one of {sorted(VALID_SPLITS)}")
    if target_split in {"train", "calibration"} and target_label != "good":
        raise ValueError("Train and calibration splits only accept 'good' normal images")

    if target_split != sample.split:
        dup = detect_duplicate_in_collection(
            sample.collection,
            sample.image_sha256,
            sample.perceptual_hash,
            target_split=target_split,
            exclude_sample_id=sample.id,
        )
        if dup["is_duplicate"] and dup["cross_split"]:
            raise ValueError(
                f"Cannot move sample to '{target_split}': duplicate already exists in '{dup['existing_split']}'."
            )

    sample.split = target_split
    sample.label = target_label
    sample.is_anomalous = target_label != "good"
    if regions is not None:
        sample.regions = normalize_regions(regions)
    if capture_conditions is not None:
        if not isinstance(capture_conditions, dict):
            raise ValueError("capture_conditions must be a JSON object")
        sample.capture_conditions = capture_conditions
    sample.save()

    cats = list(sample.collection.categories or ["good"])
    if target_label not in cats:
        cats.append(target_label)
        sample.collection.categories = cats
        sample.collection.save(update_fields=["categories", "updated_at"])
    return sample


def export_collection_zip(collection: DatasetCollection) -> tuple[bytes, dict]:
    """Export a reproducible ZIP dataset bundle with strict manifest, checksums, and provenance."""
    from . import plant_ops

    samples = list(DatasetSample.objects.filter(collection=collection).order_by("split", "label", "filename"))
    manifest_records: list[dict] = []
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for s in samples:
            try:
                file_path = plant_ops.resolve_safe_path(s.storage_path, must_exist=True, expect_dir=False)
                raw = file_path.read_bytes()
            except (OSError, ValueError):
                continue
            arcname = f"{s.split}/{s.label}/{s.filename}"
            zf.writestr(arcname, raw)
            manifest_records.append({
                "id": str(s.id),
                "path": arcname,
                "split": s.split,
                "label": s.label,
                "is_anomalous": s.is_anomalous,
                "sha256": s.image_sha256,
                "perceptual_hash": s.perceptual_hash,
                "regions": s.regions,
                "capture_conditions": s.capture_conditions,
                "source_origin": s.source_origin,
                "duplicate_of": s.duplicate_of,
            })

        manifest = {
            "dataset_id": str(collection.id),
            "name": collection.name,
            "product_code": collection.product_code,
            "version_tag": collection.version_tag,
            "license": collection.license_name,
            "commercial_allowed": collection.commercial_allowed,
            "categories": collection.categories,
            "provenance": collection.provenance,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "sample_count": len(manifest_records),
            "split_summary": {
                sp: sum(1 for r in manifest_records if r["split"] == sp)
                for sp in ("train", "calibration", "validation", "test")
            },
            "records": manifest_records,
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, sort_keys=True) + "\n")

    archive_bytes = buf.getvalue()
    manifest["archive_sha256"] = digest(archive_bytes)
    return archive_bytes, manifest


def submit_operator_correction(
    inspection: Inspection,
    *,
    operator_name: str,
    corrected_label: str,
    rationale: str,
    regions: list[dict] | None = None,
) -> OperatorCorrection:
    """Record an operator classification correction as reviewable evidence (never auto-trains)."""
    op = str(operator_name or "").strip()
    if not op or len(op) > 60 or not op.isprintable():
        raise ValueError("Valid operator name or initials required")
    clean_label = normalize_label(corrected_label)
    reason = str(rationale or "").strip()
    if not reason or len(reason) > 500:
        raise ValueError("Correction rationale is required (max 500 chars)")
    valid_regions = normalize_regions(regions)

    return OperatorCorrection.objects.create(
        inspection=inspection,
        operator_name=op,
        machine_decision=inspection.decision,
        corrected_label=clean_label,
        is_anomalous=(clean_label != "good"),
        regions=valid_regions,
        rationale=reason,
        approval_status=OperatorCorrection.ApprovalStatus.PENDING,
    )


@transaction.atomic
def review_operator_correction(
    correction_id,
    *,
    approve: bool,
    reviewer: str,
    review_note: str = "",
    target_collection: DatasetCollection | None = None,
    target_split: str = "validation",
) -> OperatorCorrection:
    """Explicit engineering approval gate before a human correction can enter a dataset.

    Never automatically triggers model training or model activation.
    """
    rev = str(reviewer or "").strip()
    if not rev or len(rev) > 60 or not rev.isprintable():
        raise ValueError("Reviewer name is required")

    corr = OperatorCorrection.objects.select_for_update().select_related("inspection").get(pk=correction_id)
    if corr.approval_status != OperatorCorrection.ApprovalStatus.PENDING:
        raise ValueError(f"Correction already finalized with status '{corr.approval_status}'")

    corr.reviewed_by = rev
    corr.reviewed_at = dj_timezone.now()
    corr.review_note = str(review_note or "").strip()[:300]

    if not approve:
        corr.approval_status = OperatorCorrection.ApprovalStatus.REJECTED
        corr.save(update_fields=["approval_status", "reviewed_by", "reviewed_at", "review_note"])
        return corr

    # Approve and optionally promote inspection image into target DatasetCollection
    collection = target_collection or ensure_default_collection()
    promoted: DatasetSample | None = None
    insp = corr.inspection
    raw_bytes = bytes(insp.preview) if insp.preview else None
    if raw_bytes:
        # Convert stored preview (WebP/PNG) to PNG bytes for dataset ingestion
        from PIL import Image

        with Image.open(io.BytesIO(raw_bytes)) as img:
            out_buf = io.BytesIO()
            img.convert("RGB").save(out_buf, format="PNG")
            png_bytes = out_buf.getvalue()
        safe_split = target_split if (target_split in VALID_SPLITS) else "validation"
        if safe_split in {"train", "calibration"} and corr.corrected_label != "good":
            safe_split = "validation"
        promoted, _ = ingest_sample(
            collection,
            png_bytes,
            filename=f"corr-{insp.part_id}.png",
            split=safe_split,
            label=corr.corrected_label,
            regions=corr.regions,
            capture_conditions={
                "promoted_from_inspection_id": str(insp.id),
                "machine_decision": corr.machine_decision,
                "operator_name": corr.operator_name,
                "approved_by": rev,
            },
            source_origin=f"operator_correction:{corr.id}",
            block_cross_split_duplicates=False,
        )

    corr.approval_status = OperatorCorrection.ApprovalStatus.APPROVED
    corr.promoted_sample = promoted
    corr.save(update_fields=["approval_status", "reviewed_by", "reviewed_at", "review_note", "promoted_sample"])
    return corr


@transaction.atomic
def add_collection_category(collection: DatasetCollection, raw_category: str) -> list[str]:
    """Register a new normalized defect category on a DatasetCollection."""
    cat = normalize_label(raw_category)
    cats = list(collection.categories or ["good"])
    if cat not in cats:
        cats.append(cat)
        collection.categories = cats
        collection.save(update_fields=["categories", "updated_at"])
    return cats


@transaction.atomic
def bump_collection_version(
    collection: DatasetCollection,
    *,
    new_version_tag: str | None = None,
    note: str = "",
) -> DatasetCollection:
    """Increment or assign a new dataset version tag and append a snapshot entry to provenance."""
    if new_version_tag and new_version_tag.strip():
        tag = new_version_tag.strip()[:48]
    else:
        m = re.match(r"^(.*?)(\d+)$", collection.version_tag or "v1.0")
        tag = f"{m.group(1)}{int(m.group(2)) + 1}" if m else f"{collection.version_tag}.1"

    prov = dict(collection.provenance or {})
    history = list(prov.get("version_history") or [])
    sample_count = DatasetSample.objects.filter(collection=collection).count()
    history.append({
        "previous_version": collection.version_tag,
        "new_version": tag,
        "sample_count": sample_count,
        "note": str(note or "Dataset version snapshot").strip()[:240],
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    })
    prov["version_history"] = history[-25:]
    collection.version_tag = tag
    collection.provenance = prov
    collection.save(update_fields=["version_tag", "provenance", "updated_at"])
    return collection


def collection_training_path(collection: DatasetCollection) -> str:
    """Return the workspace-relative training directory path for a DatasetCollection."""
    col_dir = (_datasets_root() / str(collection.id)).resolve()
    col_dir.mkdir(parents=True, exist_ok=True)
    if settings.BASE_DIR.resolve() in col_dir.parents:
        return col_dir.relative_to(settings.BASE_DIR.resolve()).as_posix()
    return str(col_dir)


def import_directory_into_collection(
    collection: DatasetCollection,
    directory_path: str | Path,
    *,
    split: str = "train",
    label: str = "good",
    capture_conditions: dict | None = None,
    max_files: int = 100,
) -> dict:
    """Bulk-import PNG/JPEG files from an authorized workspace directory with duplicate guards."""
    from . import plant_ops
    from .dataset import IMAGE_SUFFIXES

    root = plant_ops.resolve_safe_path(directory_path, must_exist=True, expect_dir=True)
    imported = 0
    skipped_duplicates = 0
    failed = 0
    details: list[str] = []

    files = sorted(
        p for p in root.iterdir()
        if p.is_file() and not p.is_symlink() and p.suffix.lower() in IMAGE_SUFFIXES
    )[:max_files]

    for img_path in files:
        try:
            raw = img_path.read_bytes()
            _, dup = ingest_sample(
                collection,
                raw,
                filename=img_path.name,
                split=split,
                label=label,
                capture_conditions=capture_conditions or {"source_directory": root.name},
                source_origin=f"directory_import:{root.name}",
                block_cross_split_duplicates=True,
            )
            if dup.get("is_duplicate"):
                skipped_duplicates += 1
            imported += 1
        except ValueError as exc:
            if "Duplicate leakage blocked" in str(exc):
                skipped_duplicates += 1
            else:
                failed += 1
            if len(details) < 10:
                details.append(f"{img_path.name}: {exc}")
        except (OSError, InvalidImage) as exc:
            failed += 1
            if len(details) < 10:
                details.append(f"{img_path.name}: {exc}")

    return {
        "imported": imported,
        "skipped_duplicates": skipped_duplicates,
        "failed": failed,
        "training_dir": collection_training_path(collection),
        "details": details,
    }
