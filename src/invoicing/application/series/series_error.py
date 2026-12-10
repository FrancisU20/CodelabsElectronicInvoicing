from invoicing.application.series.series_error_code import SeriesErrorCode


class SeriesError(Exception):
    def __init__(self, code: SeriesErrorCode) -> None:
        super().__init__(code)
        self.code = code
