from enum import StrEnum


class DownloadVariant(StrEnum):
    SIGNED = "signed"
    AUTHORIZED = "authorized"
    RIDE = "ride"
