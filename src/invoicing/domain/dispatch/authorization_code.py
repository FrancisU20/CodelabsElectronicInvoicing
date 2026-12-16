from enum import StrEnum

from invoicing.domain.dispatch.correction_class import CorrectionClass


class AuthorizationCode(StrEnum):
    INVALID_SIGNATURE = "39"
    INVALID_SIGNATURE_CERTIFICATE = "40"
    INVALID_TOTALS = "52"
    ACCESS_KEY_INCONSISTENT = "58"
    ISSUER_IMPEDIMENT_02 = "2"
    ISSUER_IMPEDIMENT_10 = "10"
    ISSUER_IMPEDIMENT_27 = "27"
    ISSUER_IMPEDIMENT_37 = "37"
    ISSUER_IMPEDIMENT_46 = "46"
    ISSUER_IMPEDIMENT_56 = "56"
    ISSUER_IMPEDIMENT_57 = "57"
    ISSUER_IMPEDIMENT_63 = "63"
    INVALID_QUERY = "80"
    WARNING_59 = "59"
    WARNING_60 = "60"
    WARNING_62 = "62"
    WARNING_68 = "68"

    @property
    def correction_class(self) -> CorrectionClass:
        match self:
            case self.INVALID_SIGNATURE | self.INVALID_SIGNATURE_CERTIFICATE | self.INVALID_TOTALS:
                return CorrectionClass.CORRECTABLE
            case self.ACCESS_KEY_INCONSISTENT:
                return CorrectionClass.ESCALATE
            case self.INVALID_QUERY:
                return CorrectionClass.PLATFORM_DEFECT
            case self.WARNING_59 | self.WARNING_60 | self.WARNING_62 | self.WARNING_68:
                return CorrectionClass.WARNING
            case _:
                return CorrectionClass.IMPEDIMENT
