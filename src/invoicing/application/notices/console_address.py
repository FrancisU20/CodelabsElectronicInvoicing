from urllib.parse import quote

from invoicing.application.notices.console_access import ConsoleAccess


def console_address(access: ConsoleAccess, page: str) -> str:
    destination = f"https://{access.region}.console.aws.amazon.com/{page}"
    return f"{access.gateway}{quote(destination, safe='')}" if access.gateway else destination
