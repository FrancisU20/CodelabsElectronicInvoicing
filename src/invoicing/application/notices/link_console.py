from datetime import UTC, datetime, timedelta
from re import Match, sub
from urllib.parse import quote

from invoicing.application.notices.alarm_notice import AlarmNotice
from invoicing.application.notices.console_access import ConsoleAccess
from invoicing.application.notices.console_links import ConsoleLinks

BEFORE_ALARM = timedelta(hours=1)
AFTER_ALARM = timedelta(minutes=10)
LOG_QUERY = (
    "fields @timestamp, @log, @message"
    " | filter @message not like /^(START|END|REPORT|INIT_START)/"
    ' and @message not like /"message":"reconcile_group"/'
    " | sort @timestamp desc | limit 1000"
)


def link_console(notice: AlarmNotice, access: ConsoleAccess) -> ConsoleLinks:
    return ConsoleLinks(
        _link(access, f"alarmsV2:alarm/{quote(notice.name, safe='')}"),
        _link(access, f"logsV2:logs-insights$3FqueryDetail$3D{_log_search(notice, access)}"),
    )


def _link(access: ConsoleAccess, page: str) -> str:
    host = f"https://{access.region}.console.aws.amazon.com"
    destination = f"{host}/cloudwatch/home?region={access.region}#{page}"
    return f"{access.gateway}{quote(destination, safe='')}" if access.gateway else destination


def _log_search(notice: AlarmNotice, access: ConsoleAccess) -> str:
    sources = "".join(f"~'{_encode(group)}" for group in access.log_groups)
    return (
        f"~(end~'{_instant(notice.moment + AFTER_ALARM)}"
        f"~start~'{_instant(notice.moment - BEFORE_ALARM)}"
        f"~timeType~'ABSOLUTE~tz~'LOCAL~editorString~'{_encode(LOG_QUERY)}~source~({sources}))"
    )


def _instant(moment: datetime) -> str:
    return _encode(f"{moment.astimezone(UTC):%Y-%m-%dT%H:%M:%S}.000Z")


def _encode(text: str) -> str:
    return sub(r"[^A-Za-z0-9_.-]", _escape, text)


def _escape(symbol: Match[str]) -> str:
    return f"*{ord(symbol.group()):02x}"
