from pydantic import BaseModel, Field, field_validator
import re

class LeadSchema(BaseModel):
    first_name: str = Field(..., min_length=1)
    last_name: str = Field(..., min_length=1)
    company: str = Field(..., min_length=1)
    company_domain: str = Field(..., min_length=1)
    title: str = Field(default="")
    phone_number: str = Field(..., min_length=5)
    email: str = Field(default="")

    @field_validator("phone_number")
    def validate_phone(cls, v):
        # Allow numbers starting with optional +, followed by digits
        v_clean = re.sub(r"\s+", "", v)
        if not re.match(r"^\+?[0-9]{5,20}$", v_clean):
            raise ValueError("Phone number must contain between 5 and 20 digits.")
        return v_clean
