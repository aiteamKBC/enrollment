"""Calendar source errors. No LMS connection is used by this app."""


class SessionsUnavailable(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)
