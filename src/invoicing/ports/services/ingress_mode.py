from enum import StrEnum


class IngressMode(StrEnum):
    S3_ONLY = "S3_ONLY"
    S3_THEN_TABLE = "S3_THEN_TABLE"
