"""
Image Processing Service

Handles card image cropping, rotation, and perspective correction.
Uses OpenCV for precise card detection.
"""

import cv2
import numpy as np
from pathlib import Path
from typing import Optional, Tuple
import io
import hashlib
from PIL import Image


def compute_image_hash(image_path: Path, hash_size: int = 16) -> str:
    """
    Compute a perceptual hash of an image.

    Uses average hash (aHash) - resistant to minor variations but
    identifies nearly-identical images.

    Args:
        image_path: Path to the image file
        hash_size: Size of the hash (default 16 = 256-bit hash)

    Returns:
        Hex string of the image hash
    """
    # Load and convert to grayscale
    img = Image.open(image_path).convert('L')

    # Resize to hash_size x hash_size
    img = img.resize((hash_size, hash_size), Image.Resampling.LANCZOS)

    # Get pixel data
    pixels = list(img.getdata())

    # Calculate average
    avg = sum(pixels) / len(pixels)

    # Create hash: 1 if pixel > average, 0 otherwise
    bits = ''.join('1' if p > avg else '0' for p in pixels)

    # Convert to hex
    hash_int = int(bits, 2)
    return format(hash_int, f'0{hash_size * hash_size // 4}x')


def order_points(pts: np.ndarray) -> np.ndarray:
    """
    Order points in: top-left, top-right, bottom-right, bottom-left order.
    """
    rect = np.zeros((4, 2), dtype="float32")

    # Top-left has smallest sum, bottom-right has largest sum
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]

    # Top-right has smallest difference, bottom-left has largest difference
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]

    return rect


def four_point_transform(image: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """
    Apply perspective transform to get a top-down view of the card.
    """
    rect = order_points(pts)
    (tl, tr, br, bl) = rect

    # Compute width of new image
    width_a = np.sqrt(((br[0] - bl[0]) ** 2) + ((br[1] - bl[1]) ** 2))
    width_b = np.sqrt(((tr[0] - tl[0]) ** 2) + ((tr[1] - tl[1]) ** 2))
    max_width = max(int(width_a), int(width_b))

    # Compute height of new image
    height_a = np.sqrt(((tr[0] - br[0]) ** 2) + ((tr[1] - br[1]) ** 2))
    height_b = np.sqrt(((tl[0] - bl[0]) ** 2) + ((tl[1] - bl[1]) ** 2))
    max_height = max(int(height_a), int(height_b))

    # Destination points for perspective transform
    dst = np.array([
        [0, 0],
        [max_width - 1, 0],
        [max_width - 1, max_height - 1],
        [0, max_height - 1]
    ], dtype="float32")

    # Compute perspective transform matrix and apply it
    M = cv2.getPerspectiveTransform(rect, dst)
    warped = cv2.warpPerspective(image, M, (max_width, max_height))

    return warped


def find_card_contour(image: np.ndarray) -> Optional[np.ndarray]:
    """
    Find the card contour in the image using multiple detection methods.
    Works for both card fronts and backs.
    Returns the 4 corner points of the card, or None if not found.
    """
    h, w = image.shape[:2]
    img_area = h * w

    # Method 1: Detect card against white/light scanner background
    # This works well for both fronts and backs
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    # Threshold to find non-white areas (the card)
    # Scanner backgrounds are typically very light (>240)
    _, thresh_white = cv2.threshold(gray, 230, 255, cv2.THRESH_BINARY_INV)

    # Clean up with morphological operations
    kernel_large = np.ones((15, 15), np.uint8)
    kernel_small = np.ones((5, 5), np.uint8)

    # Close gaps and fill holes
    closed = cv2.morphologyEx(thresh_white, cv2.MORPH_CLOSE, kernel_large)
    # Remove small noise
    opened = cv2.morphologyEx(closed, cv2.MORPH_OPEN, kernel_small)

    # Find contours
    contours, _ = cv2.findContours(opened, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    best_contour = None
    best_score = 0

    for contour in contours:
        area = cv2.contourArea(contour)

        # Card should be at least 10% of image and no more than 95%
        if area < img_area * 0.1 or area > img_area * 0.95:
            continue

        # Get bounding rectangle
        rect = cv2.minAreaRect(contour)
        box = cv2.boxPoints(rect)
        box_area = rect[1][0] * rect[1][1]

        if box_area == 0:
            continue

        # Check aspect ratio - Pokemon cards are 2.5:3.5 (width:height) = 0.714
        # Allow for rotation, so check both orientations
        width, height = rect[1]
        if width > height:
            width, height = height, width

        if height == 0:
            continue

        aspect_ratio = width / height
        # Pokemon card aspect ratio is ~0.714, allow some tolerance
        aspect_score = 1.0 - abs(aspect_ratio - 0.714) * 2

        # Rectangularity score - how well the contour fills its bounding box
        rect_score = area / box_area if box_area > 0 else 0

        # Combined score
        score = (aspect_score * 0.4 + rect_score * 0.6) * (area / img_area)

        if score > best_score and rect_score > 0.7:
            best_score = score
            best_contour = contour

    if best_contour is not None:
        # Get the minimum area rectangle
        rect = cv2.minAreaRect(best_contour)
        box = cv2.boxPoints(rect)
        return np.intp(box)

    # Method 2: Fallback to edge-based detection
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 30, 100)

    # Dilate edges to connect them
    kernel = np.ones((5, 5), np.uint8)
    dilated = cv2.dilate(edges, kernel, iterations=3)

    contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    if contours:
        # Find largest contour that looks like a rectangle
        contours = sorted(contours, key=cv2.contourArea, reverse=True)

        for contour in contours[:3]:
            area = cv2.contourArea(contour)
            if area < img_area * 0.1:
                continue

            # Approximate to polygon
            peri = cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, 0.02 * peri, True)

            if len(approx) == 4:
                return approx.reshape(4, 2)

            # Use bounding rectangle
            rect = cv2.minAreaRect(contour)
            box = cv2.boxPoints(rect)
            return np.intp(box)

    return None


def detect_and_crop_card(
    image: np.ndarray,
    rotate_180: bool = False
) -> Tuple[np.ndarray, bool]:
    """
    Detect the card in the image and crop/transform it.

    Args:
        image: Input image
        rotate_180: If True, apply 180° rotation for upside-down scans

    Returns:
        Tuple of (processed_image, success)
        If card detection fails, returns the original image with basic crop.
    """
    h, w = image.shape[:2]
    is_landscape = w > h

    # Check if image already has card-like aspect ratio and fills the frame
    # This handles cases where the scan has minimal background
    aspect = w / h if h > w else h / w
    card_aspect = 0.714  # 2.5:3.5

    # Check corners for white background
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    corners = [
        gray[10, 10],           # TL
        gray[10, w-10],         # TR
        gray[h-10, 10],         # BL
        gray[h-10, w-10],       # BR
    ]
    white_corners = sum(1 for c in corners if c > 220)

    # If less than 2 corners are white and aspect is close to card, minimal processing needed
    if white_corners < 2 and abs(aspect - card_aspect) < 0.15:
        # Image already fills frame, just ensure portrait orientation
        if is_landscape:
            # For landscape scans: 90° CCW if rotate_180 enabled, else 90° CW
            if rotate_180:
                image = cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
            else:
                image = cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
        elif rotate_180:
            image = cv2.rotate(image, cv2.ROTATE_180)
        return image, True

    # Try to find card contour
    card_corners = find_card_contour(image)

    if card_corners is not None:
        # Verify the detected area is reasonable
        detected_area = cv2.contourArea(card_corners)
        img_area = h * w

        # If detected area is very close to full image, skip transform
        if detected_area > img_area * 0.85:
            if is_landscape:
                if rotate_180:
                    image = cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
                else:
                    image = cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
            elif rotate_180:
                image = cv2.rotate(image, cv2.ROTATE_180)
            return image, True

        # Apply perspective transform to get a straight-on view
        warped = four_point_transform(image, card_corners.astype("float32"))

        # Pokemon card aspect ratio is 2.5:3.5 = 5:7
        # Ensure correct orientation (portrait)
        wh, ww = warped.shape[:2]
        if ww > wh:
            # Card is landscape, rotate to portrait
            # Use CCW if rotate_180, CW otherwise
            if rotate_180:
                warped = cv2.rotate(warped, cv2.ROTATE_90_COUNTERCLOCKWISE)
            else:
                warped = cv2.rotate(warped, cv2.ROTATE_90_CLOCKWISE)
        elif rotate_180:
            warped = cv2.rotate(warped, cv2.ROTATE_180)

        return warped, True

    # Fallback: basic threshold-based crop
    cropped = basic_crop(image)

    # Ensure portrait orientation
    ch, cw = cropped.shape[:2]
    if cw > ch:
        if rotate_180:
            cropped = cv2.rotate(cropped, cv2.ROTATE_90_COUNTERCLOCKWISE)
        else:
            cropped = cv2.rotate(cropped, cv2.ROTATE_90_CLOCKWISE)
    elif rotate_180:
        cropped = cv2.rotate(cropped, cv2.ROTATE_180)

    return cropped, False


def auto_adjust_brightness_contrast(image: np.ndarray) -> np.ndarray:
    """
    Automatically adjust brightness and contrast.
    Uses CLAHE (Contrast Limited Adaptive Histogram Equalization) for natural results.
    """
    # Convert to LAB color space
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)

    # Apply CLAHE to L channel (lightness)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    l_adjusted = clahe.apply(l)

    # Merge channels back
    lab_adjusted = cv2.merge([l_adjusted, a, b])

    # Convert back to BGR
    result = cv2.cvtColor(lab_adjusted, cv2.COLOR_LAB2BGR)

    return result


def adjust_levels(image: np.ndarray, brightness: int = 10, contrast: float = 1.1) -> np.ndarray:
    """
    Simple brightness and contrast adjustment.

    Args:
        brightness: Value to add to pixels (-100 to 100)
        contrast: Multiplier for contrast (0.5 to 2.0, 1.0 = no change)
    """
    # Apply contrast and brightness: new_pixel = contrast * pixel + brightness
    adjusted = cv2.convertScaleAbs(image, alpha=contrast, beta=brightness)
    return adjusted


def basic_crop(image: np.ndarray, threshold: int = 240) -> np.ndarray:
    """
    Basic crop using threshold to find non-white regions.
    Fallback when card detection fails.
    """
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    # Find non-white pixels
    mask = gray < threshold

    # Find bounding box
    coords = np.column_stack(np.where(mask))
    if len(coords) == 0:
        return image

    y_min, x_min = coords.min(axis=0)
    y_max, x_max = coords.max(axis=0)

    # Add small margin
    margin = 10
    y_min = max(0, y_min - margin)
    x_min = max(0, x_min - margin)
    y_max = min(image.shape[0], y_max + margin)
    x_max = min(image.shape[1], x_max + margin)

    return image[y_min:y_max, x_min:x_max]


def process_card_image(
    image_path: Path,
    rotate: bool = False,
    crop: bool = True,
    enhance: bool = True,
    target_width: Optional[int] = None
) -> bytes:
    """
    Process a card image for presentation.

    Args:
        image_path: Path to the image file
        rotate: Rotate 180 degrees (for scanners that produce upside-down images)
        crop: Detect and crop to card boundaries
        enhance: Apply brightness/contrast enhancement
        target_width: Optional target width for resizing

    Returns:
        JPEG bytes of the processed image
    """
    # Read image with OpenCV
    img = cv2.imread(str(image_path))

    if img is None:
        raise ValueError(f"Could not read image: {image_path}")

    # Detect and crop card (rotation is handled inside to properly handle landscape scans)
    if crop:
        img, detected = detect_and_crop_card(img, rotate_180=rotate)
    elif rotate:
        # If not cropping but rotation requested, do simple 180° rotation
        img = cv2.rotate(img, cv2.ROTATE_180)

    # Enhance brightness/contrast
    if enhance:
        img = adjust_levels(img, brightness=15, contrast=1.1)

    # Resize if target width specified
    if target_width and img.shape[1] != target_width:
        aspect = img.shape[0] / img.shape[1]
        target_height = int(target_width * aspect)
        img = cv2.resize(img, (target_width, target_height), interpolation=cv2.INTER_LANCZOS4)

    # Encode as JPEG
    encode_params = [cv2.IMWRITE_JPEG_QUALITY, 92]
    _, buffer = cv2.imencode('.jpg', img, encode_params)

    return buffer.tobytes()


def analyze_centering(image: np.ndarray) -> dict:
    """
    Analyze card centering by measuring border widths.

    Returns dict with:
        - left_right: "50/50" style ratio
        - top_bottom: "50/50" style ratio
        - left_pct, right_pct, top_pct, bottom_pct: individual percentages
        - grade_estimate: PSA-style grade impact estimate
    """
    h, w = image.shape[:2]

    # Convert to HSV to detect the yellow/gold border
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)

    # Yellow/gold hue range (Pokemon card borders)
    # Yellow is roughly 20-35 in OpenCV HSV
    lower_yellow = np.array([15, 80, 80])
    upper_yellow = np.array([45, 255, 255])

    # Create mask for yellow regions
    yellow_mask = cv2.inRange(hsv, lower_yellow, upper_yellow)

    # Also detect by saturation - borders tend to be saturated
    # and inner content varies more
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    # Find edges to detect border-to-content transition
    edges = cv2.Canny(gray, 50, 150)

    # Measure border widths by scanning from each edge
    def find_border_width(scan_line: np.ndarray, reverse: bool = False) -> int:
        """Find where the border ends (significant color change)."""
        if reverse:
            scan_line = scan_line[::-1]

        if len(scan_line) < 10:
            return 0

        # Look for transition from border to content
        # Use gradient to find significant changes
        gradient = np.abs(np.diff(scan_line.astype(float)))

        # Smooth the gradient
        kernel_size = 5
        if len(gradient) > kernel_size:
            kernel = np.ones(kernel_size) / kernel_size
            gradient = np.convolve(gradient, kernel, mode='valid')

        # Find first significant edge (threshold based on max gradient)
        threshold = max(gradient) * 0.3 if len(gradient) > 0 and max(gradient) > 10 else 15

        for i, g in enumerate(gradient):
            if g > threshold and i > 5:  # Skip first few pixels (card edge artifacts)
                return i + kernel_size // 2

        return len(scan_line) // 10  # Default to 10% if no edge found

    # Sample multiple rows/columns for more accurate measurement
    num_samples = 20

    # Measure left border - sample from middle 60% of height
    left_widths = []
    for i in range(num_samples):
        y = int(h * (0.2 + 0.6 * i / num_samples))
        row = gray[y, :w//3]  # Only look at left third
        left_widths.append(find_border_width(row))
    left_border = int(np.median(left_widths))

    # Measure right border
    right_widths = []
    for i in range(num_samples):
        y = int(h * (0.2 + 0.6 * i / num_samples))
        row = gray[y, 2*w//3:]  # Only look at right third
        right_widths.append(find_border_width(row, reverse=True))
    right_border = int(np.median(right_widths))

    # Measure top border - sample from middle 60% of width
    top_widths = []
    for i in range(num_samples):
        x = int(w * (0.2 + 0.6 * i / num_samples))
        col = gray[:h//3, x]  # Only look at top third
        top_widths.append(find_border_width(col))
    top_border = int(np.median(top_widths))

    # Measure bottom border
    bottom_widths = []
    for i in range(num_samples):
        x = int(w * (0.2 + 0.6 * i / num_samples))
        col = gray[2*h//3:, x]  # Only look at bottom third
        bottom_widths.append(find_border_width(col, reverse=True))
    bottom_border = int(np.median(bottom_widths))

    # Calculate percentages
    lr_total = left_border + right_border
    tb_total = top_border + bottom_border

    if lr_total > 0:
        left_pct = round(left_border / lr_total * 100)
        right_pct = 100 - left_pct
    else:
        left_pct = right_pct = 50

    if tb_total > 0:
        top_pct = round(top_border / tb_total * 100)
        bottom_pct = 100 - top_pct
    else:
        top_pct = bottom_pct = 50

    # Calculate how far from perfect (50/50)
    lr_deviation = abs(50 - left_pct)
    tb_deviation = abs(50 - top_pct)
    max_deviation = max(lr_deviation, tb_deviation)

    # PSA centering standards (approximate):
    # PSA 10: 55/45 or better (deviation <= 5)
    # PSA 9: 60/40 or better (deviation <= 10)
    # PSA 8: 65/35 or better (deviation <= 15)
    # PSA 7: 70/30 or better (deviation <= 20)
    if max_deviation <= 5:
        grade_estimate = "PSA 10 eligible"
    elif max_deviation <= 10:
        grade_estimate = "PSA 9 eligible"
    elif max_deviation <= 15:
        grade_estimate = "PSA 8 range"
    elif max_deviation <= 20:
        grade_estimate = "PSA 7 range"
    else:
        grade_estimate = "Below PSA 7"

    return {
        "left_right": f"{left_pct}/{right_pct}",
        "top_bottom": f"{top_pct}/{bottom_pct}",
        "left_pct": left_pct,
        "right_pct": right_pct,
        "top_pct": top_pct,
        "bottom_pct": bottom_pct,
        "lr_deviation": lr_deviation,
        "tb_deviation": tb_deviation,
        "grade_estimate": grade_estimate,
    }


def analyze_centering_from_path(image_path: Path, rotate: bool = False) -> dict:
    """
    Analyze centering from an image file path.

    Args:
        image_path: Path to card image
        rotate: Whether to rotate 180 degrees (for scanners with upside-down output)

    Returns:
        Centering analysis dict
    """
    img = cv2.imread(str(image_path))

    if img is None:
        raise ValueError(f"Could not read image: {image_path}")

    # Crop to card first for accurate measurement (handles rotation internally)
    img, _ = detect_and_crop_card(img, rotate_180=rotate)

    return analyze_centering(img)


def process_card_image_pil(
    image_path: Path,
    rotate: bool = False,
    crop: bool = True,
) -> bytes:
    """
    Alternative processing using PIL (for comparison/fallback).
    """
    # Read with OpenCV for processing
    img = cv2.imread(str(image_path))

    if img is None:
        raise ValueError(f"Could not read image: {image_path}")

    if crop:
        img, _ = detect_and_crop_card(img, rotate_180=rotate)
    elif rotate:
        img = cv2.rotate(img, cv2.ROTATE_180)

    # Convert BGR to RGB for PIL
    img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(img_rgb)

    # Save to bytes
    buffer = io.BytesIO()
    pil_img.save(buffer, format='JPEG', quality=92)
    buffer.seek(0)

    return buffer.getvalue()
