from io import BytesIO

import numpy as np
from PIL import Image, ImageOps

MIN_PHOTO_SCORE = 0.72
MIN_CLASS_SCORE = 0.90


def prepare(raw):
    with Image.open(BytesIO(raw)) as original:
        if original.width * original.height > 25_000_000:
            raise ValueError("Фото слишком большое. Максимум 25 мегапикселей.")
        image = ImageOps.exif_transpose(original).convert("RGB")
    image.thumbnail((1200, 1200))
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=90)
    return image, buffer.getvalue()


def features(image):
    small = image.resize((96, 96), Image.Resampling.BILINEAR)
    rgb = np.asarray(small, dtype=np.float32) / 255
    hsv = np.asarray(small.convert("HSV"), dtype=np.float32) / 255
    gray = rgb.mean(axis=2)
    dy, dx = np.gradient(gray)
    strength = np.hypot(dx, dy)
    angle = np.mod(np.arctan2(dy, dx), np.pi)
    vector = []
    for row in range(0, 96, 24):
        for col in range(0, 96, 24):
            tile = np.s_[row : row + 24, col : col + 24]
            histogram, _ = np.histogram(
                angle[tile], bins=9, range=(0, np.pi), weights=strength[tile]
            )
            vector.extend(histogram / max(histogram.sum(), 1e-6))
            for channel in range(3):
                values = hsv[tile][..., channel]
                counts, _ = np.histogram(values, bins=12, range=(0, 1))
                vector.extend(counts / values.size)
    return np.asarray(vector, dtype=np.float32)


def predict(model, image):
    scores = model.predict_proba([features(image)])[0]
    best = int(np.argmax(scores))
    return str(model.classes_[best]), float(scores[best])


def looks_like_screen(image):
    pixels = np.asarray(image.resize((160, 160)), dtype=np.int16)
    dark = pixels.min(axis=2)
    color = (pixels.max(axis=2) - dark > 22).mean()
    white = (dark > 235).mean()
    texture = (np.abs(np.diff(pixels, axis=0)).mean(axis=2) > 9).mean()
    return (white > 0.72 and color < 0.12) or (color < 0.07 and texture < 0.10)


def photo_status(gate, image):
    if looks_like_screen(image):
        return "screen"
    score = gate.predict_proba([features(image)])[0, list(gate.classes_).index(1)]
    if score >= 0.8:
        return "accept"
    return "outside" if score <= 0.2 else "uncertain"
