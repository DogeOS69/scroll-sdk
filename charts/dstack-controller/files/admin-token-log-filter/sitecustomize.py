"""Keep dstack's admin token out of the controller's logs.

Installed by the dstack-controller chart (adminTokenLogFilter) and loaded by
Python at startup through PYTHONPATH. dstack 0.21.5 logs "The admin token is
<token>" at INFO on every start. This rewrites that line, and any other log
message that contains the token from DSTACK_SERVER_ADMIN_TOKEN, before a
handler formats it. Other log records are unchanged.
"""
import logging
import os

_PREFIX = "The admin token is "
_REDACTED = "[redacted by the dstack-controller chart]"
# Shorter values could match unrelated text; dstack's own tokens are UUIDs.
_MIN_TOKEN_LENGTH = 16
_token = os.environ.get("DSTACK_SERVER_ADMIN_TOKEN", "")
_base_factory = logging.getLogRecordFactory()


def _redacting_record_factory(*args, **kwargs):
    record = _base_factory(*args, **kwargs)
    try:
        message = record.getMessage()
    except Exception:
        # Leave a record with broken arguments to logging's own error report.
        return record
    redacted = message
    if redacted.startswith(_PREFIX):
        # The logged token can differ from the variable: the variable only
        # initializes the admin of a new database.
        redacted = _PREFIX + _REDACTED
    if len(_token) >= _MIN_TOKEN_LENGTH:
        redacted = redacted.replace(_token, _REDACTED)
    if redacted != message:
        record.msg = redacted
        record.args = None
    return record


logging.setLogRecordFactory(_redacting_record_factory)
