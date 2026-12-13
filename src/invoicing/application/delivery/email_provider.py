from enum import StrEnum


class EmailProvider(StrEnum):
    SES = "SES"
    BREVO = "BREVO"
    SIMULATOR = "SIMULATOR"
