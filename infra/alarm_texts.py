from collections.abc import Mapping

from infra.alarm_text import AlarmText

ALARM_TEXTS: Mapping[str, AlarmText] = {
    "InvoiceRejected": AlarmText(
        "El SRI rechazó una factura",
        "el SRI devolvió o no autorizó al menos un comprobante.",
        "revisa todos los comprobantes recientes y corrige los rechazados antes de reenviarlos.",
        "alta",
    ),
    "InvoiceStuck": AlarmText(
        "Una factura o su correo está atascado",
        "una factura o su envío lleva más tiempo del esperado sin avanzar, "
        "o el revisor automático no pudo procesarlo.",
        "revisa los comprobantes pendientes. No emitas otro en su lugar.",
        "alta",
    ),
    "DecisionRequired": AlarmText(
        "Un caso necesita tu decisión",
        "hay un conflicto de numeración o fecha, un hueco en la serie o un archivo no disponible.",
        "revisa el caso antes de seguir emitiendo en esa serie.",
        "alta",
    ),
    "SigningUnavailable": AlarmText(
        "Una factura no se pudo firmar",
        "falló la firma por el certificado, el firmador o los datos de la factura.",
        "mira el código de error de la factura. Si es el certificado, no saldrá ninguna otra.",
        "crítica",
    ),
    "CertificateExpiring": AlarmText(
        "El certificado de firma está por vencer",
        "se acerca la fecha de vencimiento del certificado.",
        "renueva el certificado y cárgalo antes de que venza.",
        "media",
    ),
    "FailedWork": AlarmText(
        "Un trabajo falló y quedó sin procesar",
        "un proceso agotó sus intentos y su mensaje quedó en una cola de fallos.",
        "revisa qué cola de fallos tiene mensajes, corrige la causa y sigue su recuperación.",
        "alta",
    ),
    "ApiFailures": AlarmText(
        "La API de facturación está fallando",
        "la API respondió con errores internos.",
        "revisa sus registros. Al reintentar una factura usa el mismo identificador externo.",
        "alta",
    ),
    "MailUndelivered": AlarmText(
        "Hay un problema con el correo de facturas",
        "un envío quedó aplazado o sin confirmar, el correo del emisor se suspendió "
        "o falló la recepción de avisos de entrega.",
        "revisa las entregas recientes y la función email-events-ingress. "
        "La validez de la factura no cambia.",
        "media",
    ),
    "BackupMailAtRisk": AlarmText(
        "El correo de respaldo no está listo",
        "a Brevo le queda menos del 20 % de los envíos del día o no se pudo comprobar su estado.",
        "revisa el saldo y la clave de Brevo. El correo principal sigue por su cuenta.",
        "media",
    ),
    "SesBounceCritical": AlarmText(
        "Demasiados correos rebotados",
        "los rebotes llegaron al 8 %. AWS puede suspender el envío desde el 10 %.",
        "pausa los envíos y corrige las direcciones inválidas.",
        "crítica",
    ),
    "SesComplaintCritical": AlarmText(
        "Demasiadas quejas de spam",
        "las quejas llegaron al 0,4 %. AWS puede suspender el envío desde el 0,5 %.",
        "pausa los envíos y revisa quién marcó los correos como spam.",
        "crítica",
    ),
    "ReconcilerStoppedOrMailPaused": AlarmText(
        "El correo está pausado o el revisor se detuvo",
        "en 30 minutos el correo siguió pausado o el revisor automático no dio señales.",
        "si no pausaste el correo a propósito, comprueba que el revisor se esté ejecutando.",
        "alta",
    ),
    "CustodyMonitorOverdue": AlarmText(
        "La vigilancia del certificado se detuvo",
        "en 15 minutos no se pudo comprobar el certificado de firma.",
        "revisa la función de custodia y el estado del certificado.",
        "alta",
    ),
}
