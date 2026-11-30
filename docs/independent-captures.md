# Independent capture evaluation

Use this workflow with legally usable images already exported to a local folder. Keep the image folder, labels and frozen artifact under ignored paths such as `data/` and `artifacts/`. Record the origin, rights, attribution, acquisition conditions and unit of independence in your local study notes. The command reads PNG and JPEG files from disk.

## Build two manifests

For a new authorized collection, record lighting, viewing distance and part position at acquisition. Repeat normal captures across the intended range of those conditions. Collect small defects, contamination and low-contrast cases across independent pieces and sessions. Keep every repeat and variant of one physical piece together, and group by session when it creates a stronger dependency. Export images manually before labeling and splitting.

Create `data/development.csv` in UTF-8 with these columns. The names below illustrate the format.

```csv
image,group,split,label
normal/a.png,session-a,train,good
normal/b.png,session-b,train,good
normal/c.png,session-c,calibration,good
normal/d.png,session-d,calibration,good
examples/e.png,session-e,development,contamination
```

- Assign a stable group to each related set of captures. Use the same group for a piece and its repeated frames, or use the acquisition session if it is the stronger dependency. Assign groups to sets before inspecting model results. Both training and calibration need at least two images labeled `good`. Use more independent normals for informative calibration.
- The optional `development` rows reserve groups and file hashes. The freeze step does not fit on them. Use them for exploratory checks before freezing the experiment recipe. Keep them out of the final manifest.
- Keep `data/final.csv` separate and hold its labels back until the candidate and its artifact are frozen. Its rows use the same columns, `split=final`, and either `good` or a stable defect name. Include both classes. Use relative file names rooted at your capture folder.

## Run

With the project dependencies installed, run these commands from the repository root:

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m visionline.capture_study freeze data/captures data/development.csv artifacts/contrast-capture-v1.json
& $python -m visionline.capture_study evaluate data/captures data/final.csv artifacts/contrast-capture-v1.json artifacts/contrast-capture-results.json
```

The same normal captures fit both recipes. A common allowance of `floor(calibration images / 20)` false positives sets each cutoff with ties kept below it. The final command scores the same images for both methods. Missing, unreadable, and invalid captures contribute to the respective error denominators. Results include observed false positives, per-defect counts, recall on scored and all anomalies, AUROC, average precision and paired changes. Evaluate writes aggregate results without file paths or group names. Review defect labels before sharing aggregates.

The loader rejects group reuse, path escapes and exact duplicates across all fully readable inputs, including invalid images and files larger than the decode limit. An unreadable input has no fingerprint and counts as a processing error. Review near duplicates, recoded frames and incorrect group assignments manually.

Reports record the artifact fingerprint, threshold policy, and separate provenance for freezing and evaluation. Provenance includes Python, NumPy, Pillow, relevant source fingerprints, and the Git HEAD when available. HEAD identifies the checkout reference and source hashes cover working-tree edits. Hashes identify bytes and require a trusted reference for authentication. Existing v1 artifacts can still be evaluated. Their freeze provenance is recorded as null.

When the test domain differs from the station, interpret the results as transfer to that domain. This tests recipes fitted on the new development normals. The station retains its original frozen MVTec bottle model.
