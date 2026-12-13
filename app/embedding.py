from threading import Lock

import cv2
import numpy as np
from PIL import Image, ImageOps

MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


class MobileNet:
    def __init__(self, path):
        cv2.setNumThreads(3)
        self.network = cv2.dnn.readNetFromONNX(str(path))
        self.lock = Lock()

    def __call__(self, image):
        frame = ImageOps.pad(
            image, (224, 224), Image.Resampling.BILINEAR, color=(124, 116, 104)
        )
        values = (np.asarray(frame, dtype=np.float32) / 255 - MEAN) / STD
        batch = values.transpose(2, 0, 1)[None].copy()
        with self.lock:
            self.network.setInput(batch)
            vector = (
                self.network.forward("onnx_node!GlobalAveragePool_97")
                .reshape(-1)
                .copy()
            )
        return vector / max(float(np.linalg.norm(vector)), 1e-8)
