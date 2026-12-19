from invoicing.application.admission.batch_request import BatchRequest
from invoicing.application.admission.invoice_request import InvoiceRequest

type AdmissionRequest = InvoiceRequest | BatchRequest
