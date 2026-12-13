from invoicing.application.signing.signing_error_code import SigningErrorCode


class SigningError(ValueError):
    def __init__(self, code: SigningErrorCode) -> None:
        super().__init__(code)
        self.code = code
