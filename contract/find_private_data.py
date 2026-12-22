import re

PRIVATE_PATTERNS = {
    "an AWS account": re.compile(r"\b\d{12}\b"),
    "an AWS resource name": re.compile(r"\barn:aws", re.IGNORECASE),
    "an AWS host": re.compile(
        r"\b(?:amazonaws|amazoncognito|cloudfront|awsapps)\.(?:com|net)\b", re.IGNORECASE
    ),
    "an internal account name": re.compile(
        r"\bcodelabs-invoicing-(?:dev|evidence|prod)\b", re.IGNORECASE
    ),
    "an SRI access key": re.compile(r"\b\d{49}\b"),
    "a tax identifier": re.compile(r"\b\d{10}001\b"),
    "an email address": re.compile(
        r"[\w.+-]+@(?!example\.(?:com|org|net)\b)[\w-]+\.[\w.-]+", re.IGNORECASE
    ),
    "a private key": re.compile(r"-----BEGIN [A-Z ]*(?:PRIVATE KEY|CERTIFICATE)-----"),
    "an access credential": re.compile(
        r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b|\beyJ[\w-]{10,}\.[\w-]{10,}\."
    ),
}


def find_private_data(content: bytes) -> list[str]:
    text = content.decode("utf-8")
    return [name for name, pattern in PRIVATE_PATTERNS.items() if pattern.search(text)]
