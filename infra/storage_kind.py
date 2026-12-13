from enum import StrEnum


class StorageKind(StrEnum):
    JOURNAL = "journal"
    FISCAL = "fiscal"
    STAGING = "staging"
    CERTIFICATES = "certs"
