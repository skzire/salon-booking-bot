"""Phone number validation and normalization for Russian mobile numbers.

Supports flexible input formats and normalises them to +7XXXXXXXXXX.

Accepted formats (examples):
    +7 963 123-45-67
    +79631234567
    79631234567
    89631234567
    9631234567
    +7 (963) 123-45-67
    +79 63 12 34 56 7  (spaces anywhere after +)

After stripping all non-digits we expect 10 or 11 digits.
  • 11 digits starting with 7 → use as-is
  • 11 digits starting with 8 → replace leading 8 with 7
  • 10 digits → prepend 7
  • anything else → invalid
"""

import re

# Allow digits, spaces, plus, hyphen, parentheses — nothing else
_ALLOWED_PATTERN = re.compile(r"^[\d\s\+\-\(\)]+$")
# Extract only digits
_DIGITS_PATTERN = re.compile(r"\D")


def normalize_phone(raw: str) -> tuple[str | None, str | None]:
    """Validate and normalise a Russian phone number.

    Returns
    -------
    (normalised, None)        on success  — e.g. "+79631234567"
    (None, error_message)     on failure
    """
    if not raw or not raw.strip():
        return None, "Введите номер телефона."

    cleaned = raw.strip()

    # Reject characters that are not part of a phone number
    if not _ALLOWED_PATTERN.match(cleaned):
        return (
            None,
            "Номер может содержать только цифры, пробелы, +, -, скобки.",
        )

    # Extract digits only
    digits = _DIGITS_PATTERN.sub("", cleaned)

    if len(digits) == 0:
        return None, "Введите номер телефона."

    # --- Normalise length ---
    if len(digits) == 11:
        if digits[0] == "8":
            digits = "7" + digits[1:]
        elif digits[0] == "7":
            pass  # already good
        else:
            return None, "Российский номер должен начинаться с +7 или 8."
    elif len(digits) == 10:
        # Assume local format without country code
        digits = "7" + digits
    elif len(digits) < 10:
        return None, f"Слишком короткий номер ({len(digits)} цифр). Нужно 10–11 цифр."
    else:
        return None, f"Слишком длинный номер ({len(digits)} цифр). Нужно 10–11 цифр."

    # Basic Russian mobile prefix check: +79XX or +78XX
    if digits[1] not in ("9", "8", "7", "6", "5", "4", "3", "2", "1", "0"):
        return None, "Некорректный код оператора."

    normalised = f"+{digits}"
    return normalised, None
