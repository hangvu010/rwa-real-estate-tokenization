from fastapi import HTTPException


def parse_positive_int(raw: str, label: str) -> int:
    try:
        value = int(str(raw).strip(), 10)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"{label} must be an integer string") from exc
    if value <= 0:
        raise HTTPException(status_code=400, detail=f"{label} must be > 0")
    if value >= 2**256:
        raise HTTPException(status_code=400, detail=f"{label} is too large")
    return value
