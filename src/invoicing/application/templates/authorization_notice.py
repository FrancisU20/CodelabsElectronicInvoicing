from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AuthorizationNotice:
    label: str
    message: str


AUTHORIZATION_PENDING = AuthorizationNotice(
    "Autorización en proceso",
    "Emitimos tu comprobante y el SRI está procesando su autorización. "
    "Te avisaremos por correo cuando quede autorizado.",
)
AUTHORIZATION_CONFIRMED = AuthorizationNotice(
    "Autorización confirmada",
    "El SRI ya autorizó tu comprobante. Conserva los archivos adjuntos para tu respaldo.",
)
