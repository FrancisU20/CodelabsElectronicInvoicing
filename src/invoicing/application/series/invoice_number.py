from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.domain.access_key import AccessKey
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue

NORMAL_EMISSION = "1"
XSD_ISSUE_YEARS = range(2000, 2100)


@dataclass(frozen=True, slots=True)
class InvoiceNumber:
    series: SeriesIdentity
    sequential: int | None
    issue_date: date

    @classmethod
    def read(
        cls, scope: AdmissionScope, fields: dict[str, JsonValue], document_type: str
    ) -> InvoiceNumber:
        missing = "secuencial" not in fields and document_type == DocumentFamily.INVOICE
        match fields:
            case {
                "estab": str(establishment),
                "ptoEmi": str(point),
                "fechaEmision": str(issue_date),
            }:
                sequential = fields.get("secuencial")
                if not missing and not (
                    isinstance(sequential, str)
                    and re.fullmatch(r"[0-9]{9}", sequential)
                    and int(sequential) > 0
                ):
                    raise ValueError("Invalid invoice sequential")
                parsed = datetime.strptime(issue_date, "%d/%m/%Y").date()
                if parsed.year not in XSD_ISSUE_YEARS or parsed.strftime("%d/%m/%Y") != issue_date:
                    raise ValueError("Invalid issue date")
                series = SeriesIdentity(
                    scope.environment, scope.issuer_ruc, establishment, point, document_type
                )
                return cls(series, int(sequential) if isinstance(sequential, str) else None, parsed)
            case _:
                raise ValueError("Invalid invoice series fields")

    def access_key(self, numeric_code: str) -> str:
        if self.sequential is None:
            raise ValueError("Unassigned invoice number")
        return AccessKey(
            issue_date=self.issue_date,
            document_type=self.series.document_type,
            issuer_tax_id=self.series.ruc,
            fiscal_environment=self.series.environment.sri_code,
            establishment=self.series.establishment,
            emission_point=self.series.point,
            sequential=f"{self.sequential:09d}",
            numeric_code=numeric_code,
            emission_type=NORMAL_EMISSION,
        ).encode()
