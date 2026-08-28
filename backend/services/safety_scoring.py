from __future__ import annotations

from typing import Any


def risk_level(class_name: str) -> str:
    normalized = class_name.lower().strip()
    if "no-" in normalized or "no " in normalized or normalized in {"no-hardhat", "no-mask", "no-safety vest"}:
        return "High"
    if normalized in {"person", "machinery", "vehicle", "safety cone"}:
        return "Medium"
    return "Low"


def score_detections(detections: list[dict[str, Any]]) -> dict[str, Any]:
    weights = {
        "no-hardhat": 25,
        "no-mask": 20,
        "no-safety vest": 22,
        "person": 8,
        "machinery": 17,
        "vehicle": 15,
        "safety cone": 10,
        "hardhat": 3,
        "mask": 3,
        "safety vest": 3,
    }

    score = 100
    triggered: list[dict[str, Any]] = []
    risk_factors: list[str] = []

    for item in detections:
        class_name = str(item.get("class", "")).strip()
        normalized = class_name.lower()
        weight = weights.get(normalized, 0)
        confidence = float(item.get("confidence", 0.0) or 0.0)
        if weight:
            penalty = weight * confidence * 1.4
            score -= penalty
            risk_factors.append(f"{class_name} detected with {confidence:.2f} confidence")
            triggered.append({
                "class": class_name,
                "confidence": round(confidence, 3),
                "risk_level": risk_level(class_name),
                "penalty": round(penalty, 2),
            })

    score = max(0, min(100, round(score)))
    if score >= 80:
        severity = "LOW"
        recommendations = [
            "Continue regular site observations.",
            "Review PPE compliance logs during the next toolbox talk.",
        ]
    elif score >= 50:
        severity = "MEDIUM"
        recommendations = [
            "Correct PPE violations and restrict access to active machinery areas.",
            "Escalate repeated non-compliance to site supervision.",
        ]
    elif score >= 25:
        severity = "HIGH"
        recommendations = [
            "Stop work in the affected zone and enforce immediate PPE compliance.",
            "Notify site supervisor and coordinate with the safety officer.",
            "Inspect equipment and traffic management before continuing operations.",
        ]
    else:
        severity = "CRITICAL"
        recommendations = [
            "Stop work immediately and isolate the affected zone.",
            "Escalate to the site safety officer and authority contact.",
            "Complete corrective action verification before reopening the zone.",
        ]

    if not triggered:
        risk_factors = []
        recommendations = [
            "No active hazards detected in the current image.",
            "Continue standard safety monitoring and routine inspections.",
        ]

    return {
        "safety_score": score,
        "severity": severity,
        "hazards": triggered,
        "risk_factors": risk_factors,
        "recommendations": recommendations,
    }
