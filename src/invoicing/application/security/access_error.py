from invoicing.application.security.access_error_code import AccessErrorCode


class AccessError(RuntimeError):
    def __init__(self, code: AccessErrorCode) -> None:
        super().__init__(code)
        self.code = code
