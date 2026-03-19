def evaluate(fields: dict) -> dict:
    missing = [name for name, data in fields.items() if data.get("value") is None]
    return {
        "route": "review" if missing else "auto",
        "missing_fields": missing,
    }
