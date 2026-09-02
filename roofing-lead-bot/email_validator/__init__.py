import re

class EmailNotValidError(ValueError):
    pass

DISPOSABLE_DOMAINS = {
    "mailinator.com", "tempmail.com", "10minutemail.com", "guerrillamail.com",
    "sharklasers.com", "trashmail.com", "yopmail.com", "dispostable.com"
}

EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$"
)

class ValidatedEmail:
    def __init__(self, email: str):
        self.email = email.strip().lower()
        self.normalized = self.email
        parts = self.email.split("@")
        self.local_part = parts[0]
        self.domain = parts[1] if len(parts) > 1 else ""

def validate_email(email: str, check_deliverability: bool = True) -> ValidatedEmail:
    if not email or not isinstance(email, str):
        raise EmailNotValidError("Email must be a non-empty string")
    clean = email.strip()
    if not EMAIL_REGEX.match(clean):
        raise EmailNotValidError(f"Invalid email format: {email}")
    domain = clean.split("@")[-1].lower()
    if check_deliverability and domain in DISPOSABLE_DOMAINS:
        raise EmailNotValidError(f"Disposable domain not allowed: {domain}")
    return ValidatedEmail(clean)

__all__ = ["validate_email", "EmailNotValidError", "ValidatedEmail"]
