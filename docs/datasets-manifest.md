# Industrial Datasets Manifest & Licensing Registry

Last updated: 2026-12-16

VisionLine strictly enforces dataset provenance, commercial licensing compliance, and split isolation (zero train/calibration/test leakage). Large datasets are excluded from Git and fetched or generated via reproducible scripts.

## 1. Registered Datasets & License Audit

| Dataset | Source / URL | License | Commercial Use Allowed? | Role in VisionLine | Restrictions & Attribution |
| --- | --- | --- | --- | --- | --- |
| **MVTec AD (`bottle` v1)** | MVTec Software GmbH (`https://www.mvtec.com/research-teaching/datasets/mvtec-ad/downloads`) | **CC BY-NC-SA 4.0** | **No** (Non-Commercial only) | Local research & comparative benchmark only (frozen protocol v1 vs v2). Never bundled in commercial releases or distributed weights. | Attribution: Paul Bergmann, Michael Fauser, David Sattlegger, Carsten Steger (CVPR 2019). Archive SHA-256: `726512129cb3b1f47d4f6cd7c7fc9170db7fc209132249c788fec06029cb5dc3`. Size: 155,880,244 bytes (209 train good, 20 test good, 63 test defects across 3 subtypes). |
| **BTAD (BeanTech Anomaly Detection)** | BeanTech (`https://github.com/pankajmishra000/VT-ADL`) | **CC BY-SA 4.0** | **Yes** (with ShareAlike & attribution) | Recommended external real-world industrial dataset for commercial evaluation of body/surface defects (3 products). | Requires attribution and ShareAlike for derivative datasets. Not bundled in Git. |
| **NEU-DET / NEU-CLS (Steel Surface Defects)** | Northeastern University (`https://figshare.com` / Kechen Song et al.) | **CC BY 4.0** (verified curated mirrors) | **Yes** (with attribution) | Recommended external surface-defect dataset (6 steel defect classes: crazing, inclusion, patches, pitted surface, rolled-in scale, scratches). | Verify mirror carries explicit CC BY 4.0 before commercial redistribution. Not bundled in Git. |
| **VisA (Visual Anomaly)** | Amazon / KAIST (`https://registry.opendata.aws/visa/`) | **CC BY-NC-SA 4.0** | **No** (Non-Commercial only) | Academic benchmark reference only; excluded from commercial training. | Non-commercial clause prohibits commercial product training. |
| **KolektorSDD / KolektorSDD2** | ViCoS Lab, Univ. of Ljubljana (`https://www.vicos.si/resources/kolektorsdd2/`) | **CC BY-NC-SA 4.0** | **No** (unless separate license negotiated) | Academic benchmark reference only. | Commercial use requires direct permission from authors. |
| **VisionLine Multi-Condition Industrial Suite (`synthetic-industrial-v2`)** | Project-native deterministic generator (`visionline/dataset.py`) | **Project License (MIT / Internal)** | **Yes** | Automated CI, regression, ROI masking, lighting-shift (±35%), resolution-invariance, multi-SKU changeover, and drift testing. | Deterministic seed (`SEED = 42` / configurable per SKU); zero personal or private plant data. |

## 2. Data Leakage & Generalization Controls

1. **SHA-256 Content Deduplication**: Training, calibration, validation, and test splits are checked by raw file SHA-256 so identical images can never cross split boundaries.
2. **Per-Class & Error Denominators**: Every evaluation report records `precision`, `recall`, `f1`, `auroc`, `average_precision`, `fpr`, `fnr`, `recall_all_anomalies`, `inference_ms_p95`, and a `by_defect` breakdown so weak defect classes are never hidden behind an aggregate average.
3. **Resolution & Lighting Stress**: Candidate models are tested not only on clean held-out captures, but also on:
   - Global illumination shifts (`0.65x` to `1.35x` brightness/contrast),
   - Cluttered background artifacts outside the inspection ROI / inside exclusion masks,
   - Subtle low-contrast scratches and small local blemishes,
   - Resized/non-square aspect ratios to verify normalized ROI coordinate invariance.
4. **Honest Boundaries**: Synthetic and offline replay evaluations are always reported separately from live physical camera verification. No camera or PLC integration is declared field-certified without physical hardware commissioning.
