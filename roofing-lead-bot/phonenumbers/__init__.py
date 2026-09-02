import re
from enum import Enum

class PhoneNumberFormat(Enum):
    E164 = 1
    INTERNATIONAL = 2
    NATIONAL = 3
    RFC3966 = 4

class PhoneNumber:
    def __init__(self, country_code: int, national_number: int):
        self.country_code = country_code
        self.national_number = national_number

    def __str__(self):
        return f"+{self.country_code}{self.national_number}"

def parse(number_str: str, default_region: str = "US") -> PhoneNumber:
    digits = re.sub(r"\D", "", str(number_str))
    if str(number_str).strip().startswith("+"):
        if digits.startswith("1") and len(digits) == 11:
            return PhoneNumber(1, int(digits[1:]))
        elif len(digits) >= 10:
            return PhoneNumber(int(digits[:len(digits)-10] or 1), int(digits[-10:]))
    else:
        if default_region == "US":
            if len(digits) == 11 and digits.startswith("1"):
                return PhoneNumber(1, int(digits[1:]))
            elif len(digits) == 10:
                return PhoneNumber(1, int(digits))
    if len(digits) >= 10:
        return PhoneNumber(1, int(digits[-10:]))
    raise ValueError("Invalid phone number format")

def is_valid_number(parsed: PhoneNumber) -> bool:
    if not isinstance(parsed, PhoneNumber):
        return False
    digits = str(parsed.national_number)
    return len(digits) == 10 and int(digits[0]) >= 2

def format_number(parsed: PhoneNumber, num_format: PhoneNumberFormat) -> str:
    return f"+{parsed.country_code}{parsed.national_number}"
