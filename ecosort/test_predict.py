import os
import sys
import json
import numpy as np
import tensorflow as tf
from PIL import Image, ImageOps

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(BASE_DIR, "ecosort_v1.keras")
LABELS_PATH = os.path.join(BASE_DIR, "labels.json")
if not os.path.exists(LABELS_PATH):
    LABELS_PATH = os.path.join(BASE_DIR, "class_names.json")

def load_labels():
    with open(LABELS_PATH, "r") as f:
        labels = json.load(f)
    return labels

def predict_image(image_path):
    print("=" * 60)
    print("EcoSort Waste Detection Model Standalone Test")
    print("=" * 60)
    print(f"TensorFlow Version: {tf.__version__}")
    print(f"Model Path:         {MODEL_PATH}")
    print(f"Labels Path:        {LABELS_PATH}")

    if not os.path.exists(MODEL_PATH):
        print(f"ERROR: Model file not found at {MODEL_PATH}")
        sys.exit(1)

    # 1. Load Model
    print("\n[1/3] Loading Keras model...")
    model = tf.keras.models.load_model(MODEL_PATH)
    print("Model loaded successfully.")
    print(f" - Input Shape:  {model.input_shape}")
    print(f" - Output Shape: {model.output_shape}")

    # 2. Load Labels
    labels = load_labels()
    print(f" - Output Classes ({len(labels)}): {labels}")

    # 3. Preprocess Image
    if not os.path.exists(image_path):
        print(f"ERROR: Image file not found at {image_path}")
        sys.exit(1)

    print(f"\n[2/3] Preprocessing image: {image_path}")
    raw_img = Image.open(image_path)
    # Handle EXIF orientation
    raw_img = ImageOps.exif_transpose(raw_img)
    # Convert RGBA/grayscale to RGB
    rgb_img = raw_img.convert("RGB")
    # Resize to exact model input dimension
    resized_img = rgb_img.resize((224, 224))

    # Convert to float32 array in [0.0, 255.0] range expected by MobileNetV2 base
    arr = np.array(resized_img, dtype="float32")
    batch_input = np.expand_dims(arr, axis=0)
    print(f" - Preprocessed Batch Shape: {batch_input.shape}")
    print(f" - Value Range: [{batch_input.min():.1f}, {batch_input.max():.1f}], dtype: {batch_input.dtype}")

    # 4. Predict
    print("\n[3/3] Running inference...")
    probs = model.predict(batch_input, verbose=0)[0]
    best_idx = int(np.argmax(probs))
    predicted_class = labels[best_idx]
    confidence_pct = float(probs[best_idx]) * 100.0

    print("-" * 60)
    print(f"PREDICTED CLASS:      {predicted_class.upper()}")
    print(f"CONFIDENCE:           {confidence_pct:.2f}%")
    if confidence_pct < 60.0:
        print("WARNING: Low confidence prediction! Further verification recommended.")
    print("\nClass Probabilities:")
    for idx, (label, prob) in enumerate(zip(labels, probs)):
        bar = "#" * int(prob * 30)
        print(f"  [{idx}] {label.ljust(12)}: {prob * 100:6.2f}% | {bar}")
    print("-" * 60)
    return predicted_class, confidence_pct

if __name__ == "__main__":
    target_img = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE_DIR, "sample_test.jpg")
    predict_image(target_img)
