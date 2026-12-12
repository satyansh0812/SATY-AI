"""Local OpenCV image telemetry, basic object/face detection, and multimodal LLM image analysis."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import cv2
import numpy as np

from backend.core.brain import AIBrain, LLMConfigOverride


def inspect_image_opencv(image_bytes: bytes) -> Dict[str, Any]:
    """Extract resolution, brightness, color tone, and basic Haar-cascade detections locally."""
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return {"ok": False, "error": "Unable to decode image bytes."}

    height, width, channels = img.shape
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    brightness = float(np.mean(gray))

    # Dominant BGR -> RGB mean
    mean_bgr = np.mean(img, axis=(0, 1))
    dominant_rgb = [int(mean_bgr[2]), int(mean_bgr[1]), int(mean_bgr[0])]

    # Basic Haar cascade face detection (built into opencv-python data)
    detected_objects: List[str] = []
    face_count = 0
    try:
        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        face_cascade = cv2.CascadeClassifier(cascade_path)
        if not face_cascade.empty():
            faces = face_cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(30, 30))
            face_count = int(len(faces))
            if face_count > 0:
                detected_objects.append(f"human_face (x{face_count})")
    except Exception:
        pass

    # Edge density estimate
    edges = cv2.Canny(gray, 80, 180)
    edge_density = float(np.mean(edges > 0))

    lighting = "dark" if brightness < 65 else ("bright" if brightness > 185 else "balanced")
    return {
        "ok": True,
        "width": int(width),
        "height": int(height),
        "channels": int(channels),
        "brightness": round(brightness, 1),
        "lighting": lighting,
        "mean_rgb": dominant_rgb,
        "edge_density": round(edge_density, 3),
        "faces_detected": face_count,
        "detected_objects": detected_objects,
    }


async def analyze_image_with_saty(
    image_bytes: bytes,
    prompt: str = "Describe what you see in this image concisely.",
    mime_type: str = "image/jpeg",
    brain: Optional[AIBrain] = None,
    override: Optional[LLMConfigOverride] = None,
) -> Dict[str, Any]:
    """Combine local OpenCV inspection with multimodal LLM analysis when configured."""
    telemetry = inspect_image_opencv(image_bytes)
    if not telemetry.get("ok"):
        return telemetry

    ai = brain or AIBrain()
    summary_parts = [
        f"Image dimensions: {telemetry['width']}x{telemetry['height']} ({telemetry['lighting']} lighting, brightness {telemetry['brightness']}/255)."
    ]
    if telemetry["faces_detected"] > 0:
        summary_parts.append(f"Local CV detected {telemetry['faces_detected']} face(s).")

    if ai.is_configured(override):
        ai_response = await ai.generate_reply(
            user_message=prompt,
            history=[],
            memories=None,
            image_bytes=image_bytes,
            image_mime=mime_type,
            override=override,
        )
    else:
        ai_response = (
            " ".join(summary_parts)
            + " Note: Configure a multimodal LLM API key (OpenAI, Gemini, or Anthropic) for full semantic scene understanding."
        )

    return {
        "ok": True,
        "telemetry": telemetry,
        "analysis": ai_response,
    }
