import httpx
import json
import re
from app.config import settings

FIELD_NAMES = [
    "full_name",
    "national_id",
    "date_of_birth",
    "email",
    "phone",
    "employer",
    "gross_annual_income",
    "employment_status",
    "loan_amount",
    "loan_purpose",
    "loan_term",
]

PROMPT_TEMPLATE = """You are a financial document parser. Extract the following fields from the loan application text below.

IMPORTANT RULES:
- Return ONLY a valid JSON object. No markdown, no explanation, no extra text before or after.
- Every field must appear in the output.
- If a field is not present in the text, use null for value.
- Do not invent values. Only extract what is explicitly written.
- Search carefully — labels may use abbreviations, different capitalisation, or varied spacing (e.g. "D.O.B", "dob", "born", "Date of Birth").
- CRITICAL: Labels and values often appear on SEPARATE LINES. If you see a label on one line and a value on the next line, treat them as a pair. Example:
    Phone Number
    +1 (555) 012-3456
  → phone = "+1 (555) 012-3456"
- "Gross Annual Income (USD)" or "Gross Annual Income" → gross_annual_income
- "Loan Amount Requested (USD)" or "Loan Amount" → loan_amount
- "Employer Name" → employer
- "Phone Number" → phone
- For monetary values (gross_annual_income, loan_amount) include the numeric value with any currency symbol, e.g. "$75,000".
- For phone numbers look for any sequence of digits formatted as a phone (parentheses, dashes, spaces, plus sign).

Fields to extract (use exactly these keys):
  full_name, national_id, date_of_birth, email, phone,
  employer, gross_annual_income, employment_status,
  loan_amount, loan_purpose, loan_term

Each field must follow this exact structure:
  "full_name": {{"value": "Jane Smith"}}
  "date_of_birth": {{"value": null}}

EXAMPLE INPUT (same-line format):
  Name: John Doe  DOB: 01/15/1990  SSN: 123-45-6789
  Phone: (555) 987-6543  Email: john@example.com
  Employer: Globex Corp  Status: Full-time  Income: $82,000
  Loan Amount: $20,000  Purpose: Home Improvement  Term: 24 months

EXAMPLE INPUT (multi-line label/value format — very common in PDFs):
  Full Name
  John Doe
  National ID / SSN
  123-45-6789
  Phone Number
  (555) 987-6543
  Employer Name
  Globex Corp
  Employment Status
  Full-time
  Gross Annual Income (USD)
  $82,000
  Loan Amount Requested (USD)
  $20,000
  Loan Purpose
  Home Improvement
  Loan Term
  24 months

EXAMPLE OUTPUT (for both input formats above):
{{"full_name":{{"value":"John Doe"}},"national_id":{{"value":"123-45-6789"}},"date_of_birth":{{"value":"01/15/1990"}},"email":{{"value":"john@example.com"}},"phone":{{"value":"(555) 987-6543"}},"employer":{{"value":"Globex Corp"}},"gross_annual_income":{{"value":"$82,000"}},"employment_status":{{"value":"Full-time"}},"loan_amount":{{"value":"$20,000"}},"loan_purpose":{{"value":"Home Improvement"}},"loan_term":{{"value":"24 months"}}}}

APPLICATION TEXT:
---
{ocr_text}
---

JSON output (start with {{ and end with }}):"""

SECOND_PASS_TEMPLATE = """You are a financial document parser. The following fields were NOT found in the first extraction pass:
{missing_fields_list}

Look carefully through the text below for these specific fields.
They may appear with abbreviated labels, informal phrasing, or in unexpected positions.

CRITICAL: Labels and values often appear on SEPARATE LINES in PDF documents. Example:
  Phone Number
  +1 (555) 012-3456
→ phone = "+1 (555) 012-3456"

Label mappings to remember:
- "Phone Number" → phone
- "Gross Annual Income (USD)" → gross_annual_income
- "Loan Amount Requested (USD)" → loan_amount
- "Employer Name" → employer

For each field, return {{"value": <extracted value or null>}} — no confidence scores needed.

TEXT:
---
{ocr_text}
---

JSON output (start with {{ and end with }}):"""


def extract_fields(ocr_text: str) -> dict:
    """Try OpenRouter (or Ollama if no API key), fall back to regex if both fail."""
    try:
        if settings.using_openrouter():
            result = _openrouter_extract(ocr_text)
        else:
            result = _ollama_extract(ocr_text)

        # Collect null fields for second pass
        null_fields = [name for name, data in result.items() if data.get("value") is None]
        if null_fields:
            print(f"[second-pass] Null fields after first pass: {null_fields}")
            result = _llm_second_pass(ocr_text, null_fields, result)

        # Regex gap-fill for anything still null
        return _regex_fill_gaps(ocr_text, result)
    except Exception:
        return _regex_extract(ocr_text)


def _llm_second_pass(ocr_text: str, null_fields: list, fields: dict) -> dict:
    """Second LLM pass targeting only the fields that came back null."""
    missing_list = "\n".join(f"- {f}" for f in null_fields)
    prompt = SECOND_PASS_TEMPLATE.format(
        missing_fields_list=missing_list,
        ocr_text=ocr_text[:3000],
    )

    try:
        if settings.using_openrouter():
            raw = _openrouter_raw(prompt)
        else:
            raw = _ollama_raw(prompt)

        parsed = _parse_json_from_text(raw)
        if parsed:
            for field in null_fields:
                entry = parsed.get(field)
                if isinstance(entry, dict):
                    value = entry.get("value")
                    if isinstance(value, str) and value.strip().lower() in ("", "null", "n/a", "none", "not found", "not provided"):
                        value = None
                    if value is not None:
                        fields[field] = {"value": value}
                elif entry is not None and not isinstance(entry, dict):
                    fields[field] = {"value": str(entry)}
    except Exception as e:
        print(f"[second-pass] Error: {e}")

    return fields


def _openrouter_raw(prompt: str) -> str:
    response = httpx.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {settings.openrouter_api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": settings.openrouter_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
        },
        timeout=60,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"].strip()


def _ollama_raw(prompt: str) -> str:
    response = httpx.post(
        f"{settings.ollama_url}/api/generate",
        json={
            "model": settings.ollama_model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.0, "num_predict": 1024},
        },
        timeout=120,
    )
    response.raise_for_status()
    return response.json().get("response", "").strip()


def _openrouter_extract(ocr_text: str) -> dict:
    raw = _openrouter_raw(PROMPT_TEMPLATE.format(ocr_text=ocr_text[:6000]))
    parsed = _parse_json_from_text(raw)
    if parsed is None:
        raise ValueError(f"No valid JSON found in OpenRouter response: {raw[:200]}")
    return _normalize(parsed)


def _ollama_extract(ocr_text: str) -> dict:
    raw = _ollama_raw(PROMPT_TEMPLATE.format(ocr_text=ocr_text[:6000]))
    parsed = _parse_json_from_text(raw)
    if parsed is None:
        raise ValueError(f"No valid JSON found in Ollama response: {raw[:200]}")
    return _normalize(parsed)


def _parse_json_from_text(text: str) -> dict | None:
    """Extract and parse the first valid JSON object from text."""
    text = re.sub(r"```(?:json)?", "", text).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    if start == -1:
        return None

    depth = 0
    for i, ch in enumerate(text[start:], start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start : i + 1])
                except json.JSONDecodeError:
                    break

    return None


def _normalize(parsed: dict) -> dict:
    """Ensure all expected fields are present with correct structure (value only, no confidence)."""
    result = {}
    for field in FIELD_NAMES:
        entry = parsed.get(field, {})
        if isinstance(entry, dict):
            value = entry.get("value")
            if isinstance(value, str) and value.strip().lower() in ("", "null", "n/a", "none", "not found", "not provided"):
                value = None
            result[field] = {"value": value}
        elif entry is None:
            result[field] = {"value": None}
        else:
            result[field] = {"value": str(entry) if entry else None}
    return result


def _regex_fill_gaps(ocr_text: str, fields: dict) -> dict:
    """For any field the LLM left as null, attempt a regex match."""
    for field, pattern in _PATTERNS.items():
        if fields.get(field, {}).get("value") is None:
            match = re.search(pattern, ocr_text, re.IGNORECASE)
            if match:
                value = match.group(1).strip() if match.lastindex else match.group(0).strip()
                fields[field] = {"value": value}
    return fields


# --- Regex fallback / gap-filler ---

_PATTERNS = {
    "full_name": r"(?:full\s*name|applicant(?:\s*name)?)[:\s\n]+([A-Z][a-zA-Z]+(?: [A-Z][a-zA-Z]+)+)",
    "national_id": r"(?:national\s*id(?:\s*/\s*ssn)?|ssn|social\s*security(?:\s*number)?)[:\s\n#]*([\d]{3}[\-\s]?[\d]{2}[\-\s]?[\d]{4}|[\d\-]{9,11})",
    "date_of_birth": r"(?:date\s*of\s*birth|d\.?o\.?b\.?|born(?:\s*on)?|birth\s*date)[:\s\n]*([\d]{1,2}[\/\-\.][\d]{1,2}[\/\-\.][\d]{2,4}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}|\d{4}[\/\-\.]\d{2}[\/\-\.]\d{2})",
    "email": r"[\w.\-+]+@[\w\-]+\.[\w.]+",
    "phone": r"(?:phone(?:\s*number)?|tel(?:ephone)?|mobile|cell|contact)[:\s\n]*([+\d(][\d\s\-\(\)\.]{6,18}\d)(?:\s|$)",
    "employer": r"(?:employer(?:\s*name)?|company(?:\s*name)?|place\s*of\s*work)[:\s\n]+([A-Za-z0-9][A-Za-z0-9 ,\.&'\-]+?)(?:\n|$)",
    "gross_annual_income": r"(?:gross\s*annual\s*income[^:\n]*|gross\s*income|annual\s*income|yearly\s*income)[:\s\n]*(\$?\s*[\d,]+(?:\.\d{2})?(?:\s*k(?:illion|housand)?)?)",
    "employment_status": r"(?:employment\s*status)[:\s\n]+(full[\-\s]?time|part[\-\s]?time|self[\-\s]?employed|contract(?:or)?|retired|unemployed)",
    "loan_amount": r"(?:loan\s*amount[^:\n]*|amount\s*(?:applied|sought|needed)|requested\s*amount)[:\s\n]*(\$?\s*[\d,]+(?:\.\d{2})?)",
    "loan_purpose": r"(?:loan\s*purpose)[:\s\n]+([A-Za-z][A-Za-z ]+?)(?:\n|$)",
    "loan_term": r"(?:loan\s*term)[:\s\n]+([\d]+\s*(?:months?|years?)|flexible|tbd)",
}


def _regex_extract(ocr_text: str) -> dict:
    result = {}
    for field, pattern in _PATTERNS.items():
        match = re.search(pattern, ocr_text, re.IGNORECASE)
        if match:
            value = match.group(1).strip() if match.lastindex else match.group(0).strip()
            result[field] = {"value": value}
        else:
            result[field] = {"value": None}
    return result
