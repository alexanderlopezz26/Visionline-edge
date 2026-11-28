# Evaluation protocol

## Freeze record

MVTec AD bottle v1 was obtained from the [publisher's download page](https://www.mvtec.com/research-teaching/datasets/mvtec-ad/downloads). The archive was 155,880,244 bytes. Use it under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) and attribute Paul Bergmann, Michael Fauser, David Sattlegger and Carsten Steger for MVTec AD (CVPR 2019). The [publisher paper](https://www.mvtec.com/fileadmin/Redaktion/mvtec.com/05_research_teaching/datasets/mvtec_ad.pdf) describes the category and separates 209 training normals from 20 normal and 63 anomalous 900×900 test images.

- Archive SHA-256: `726512129cb3b1f47d4f6cd7c7fc9170db7fc209132249c788fec06029cb5dc3`
- Model SHA-256: `7b42b11e8270dc612e33773c19ba339eacc722654af63286dcb6b0fbc7086fe1`
- Training split: 168 normals
- Calibration split: 41 distinct normals
- Split rule: sort filenames, shuffle with Python seed 42, reserve the first 20% rounded down for calibration.
- Score: RGB bilinear resize to 128², spatial 8×8 patches with six RGB mean and deviation features, scale floor 0.035, aggregate the four most deviant patches.
- Threshold: first finite float above the largest calibration score. The calibration range was 0.8274611590310925 to 2.7014031855145056. Threshold is 2.701403185514506.
- Protocol: evaluate the untouched official image-level test groups once with the frozen model. Report label/subtype counts, errors, scored denominators, AUROC (including half credit for ties), confusion matrix, precision, recall, FPR and FNR. Any test images that fail processing contribute to separate error denominators. Do not adjust the model after observing these results.

The target decision is whether a quality operator needs to review an item. False negatives miss anomalies and false positives send usable items to review. The maximum normal calibration rule passes the observed calibration normals by construction. Test FPR must be measured independently. Spatial features trade robustness to misalignment and lighting for less compute and additional sensitivity to local changes. A new candidate needs independent validation after the test is scored.

## Results

Awaiting the official test run. Synthetic fixtures exercise software behavior.
