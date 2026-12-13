"""Photo analysis without UI dependencies. Model errors leave manual review available."""

import hashlib
import logging
from functools import lru_cache

import joblib

from scout import ROOT
from vision import MIN_CLASS_SCORE, MIN_PHOTO_SCORE, looks_like_screen

LOG = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def load_model():
    from embedding import MobileNet

    folder = ROOT / "model"
    bundle = joblib.load(folder / "field.joblib")
    version = hashlib.sha256((folder / "field.joblib").read_bytes()).hexdigest()[:12]
    return MobileNet(folder / "mobilenetv2.onnx"), bundle, version


def analyze(image):
    if looks_like_screen(image):
        return {"state": "screen", "prediction": None, "version": None}
    try:
        encoder, bundle, version = load_model()
        vector = encoder(image)
        gate = bundle["gate"]
        score = float(gate.predict_proba([vector])[0, list(gate.classes_).index(1)])
        if score < MIN_PHOTO_SCORE:
            return {"state": "uncertain", "prediction": None, "version": version}
        classifier = bundle["classifier"]
        scores = classifier.predict_proba([vector])[0]
        best = int(scores.argmax())
        prediction = (str(classifier.classes_[best]), float(scores[best]))
        if prediction[1] < MIN_CLASS_SCORE:
            return {"state": "ambiguous", "prediction": None, "version": version}
        return {"state": "accept", "prediction": prediction, "version": version}
    except Exception:
        LOG.exception("Photo analysis failed")
        return {"state": "unavailable", "prediction": None, "version": None}
