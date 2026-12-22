from invoicing.application.notices.console_access import ConsoleAccess
from invoicing.application.notices.console_address import console_address
from invoicing.application.notices.console_links import ConsoleLinks

COSTS = "costmanagement/home#"


def link_costs(access: ConsoleAccess) -> ConsoleLinks:
    return ConsoleLinks(
        console_address(access, f"{COSTS}/budgets"),
        console_address(access, f"{COSTS}/cost-explorer"),
        "Ver gastos",
    )
