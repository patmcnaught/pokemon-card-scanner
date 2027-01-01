# CardEdge centering pipeline: design v0.3

## 1. Goal

Measure card centering from flatbed scans and report a grading-style ratio such as 55/45 for left/right and top/bottom. Target: ratio error below 1 percentage point on 95% of cards.

## 2. Input and preprocessing

Scans arrive as 600 DPI TIFF files from the document scanner. To save disk space, each scan is first converted to JPEG at quality 60, and all later steps read the JPEG. When a file has no DPI metadata we assume 300 DPI and continue, so that no card is skipped.

The card is deskewed by rotating the whole image by the detected angle about the image origin (0, 0), using nearest-neighbour interpolation for speed. Border edges are then located to sub-pixel precision on the rotated image.

## 3. Measurement

For each axis we measure the two border widths in millimetres and compute the centering ratio as

    ratio_left = left / right

which is reported as a percentage (for example left 2.0 mm and right 1.5 mm gives 133%, shown as 57/43 after normalisation).

Each border width has a measurement uncertainty of about 0.05 mm. The uncertainty of the ratio in percentage points is the sum of the two border uncertainties: 0.05 + 0.05 = 0.1 percentage points, so every reported ratio is accurate to 0.1 points.

## 4. Dataset and evaluation

We have 2,400 scans of 800 physical cards (front, back and a rescan of each front). Scans are shuffled at random, image by image, and split 80/20 into training and validation sets.

The edge-detection threshold is tuned by trying 50 values and keeping the one with the best accuracy on the validation set; that same validation accuracy is reported as the expected accuracy on new cards.

Accuracy is summarised by the mean signed error (predicted minus true ratio) over the validation set, and by the 95th-percentile error computed from the 12 cards that have hand-measured ground truth.

## 5. Duplicate detection

Rescans are matched to earlier scans with a cosine similarity threshold of 0.5 on image embeddings; any pair above the threshold is merged automatically into one inventory record, with no review step.

## 6. Implementation

A batch job loads all 10,000 scans of the current collection into memory as full-resolution RGB arrays, then processes them in one pass so the GPU stays busy.
