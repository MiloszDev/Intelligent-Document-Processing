from datetime import datetime, timezone


def build_payload(job_id: str, fields: dict) -> dict:
    """Build the structured CRM payload from extracted fields."""

    def val(field: str) -> str | None:
        return fields.get(field, {}).get("value")

    return {
        "application_id": job_id,
        "submitted_at": datetime.now(timezone.utc).isoformat(),
        "source": "finserve-idp-bot",
        "applicant": {
            "full_name": val("full_name"),
            "national_id": val("national_id"),
            "date_of_birth": val("date_of_birth"),
            "email": val("email"),
            "phone": val("phone"),
        },
        "employment": {
            "employer": val("employer"),
            "gross_annual_income": val("gross_annual_income"),
            "employment_status": val("employment_status"),
        },
        "loan": {
            "amount_requested": val("loan_amount"),
            "purpose": val("loan_purpose"),
            "term": val("loan_term"),
        },
    }
