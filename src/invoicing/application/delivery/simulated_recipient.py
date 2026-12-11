from re import fullmatch


def simulated_recipient(recipient: str, attempt_id: str) -> str:
    if fullmatch(r"[A-Za-z0-9_-]{1,64}\.[0-9]{1,9}@simulator\.invalid", recipient):
        return recipient
    return f"{attempt_id}.1@simulator.invalid"
