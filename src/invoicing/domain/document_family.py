from enum import StrEnum


class DocumentFamily(StrEnum):
    INVOICE = "01"
    PURCHASE_SETTLEMENT = "03"
    CREDIT_NOTE = "04"
    DEBIT_NOTE = "05"
    REMISSION_GUIDE = "06"
    WITHHOLDING = "07"
