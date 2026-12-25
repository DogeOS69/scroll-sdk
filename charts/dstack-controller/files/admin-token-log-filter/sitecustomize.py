"""Keep dstack's admin token out of the controller's logs.

Installed by the dstack-controller chart (adminTokenLogFilter) and loaded by
Python at startup through PYTHONPATH. dstack 0.21.5 logs "The admin token is
<token>" at INFO on every start. This rewrites that line, and any other log
message that contains the token from DSTACK_SERVER_ADMIN_TOKEN, before a
handler formats it. Other log records are unchanged. Exception tracebacks and
extra= fields are not rewritten.
"""
from collections.abc import Mapping
import logging
import os

_PREFIX = "The admin token is "
# No square brackets: dstack's rich handler would read them as markup.
_REDACTED = "<redacted by the dstack-controller chart>"
# Shorter values could match unrelated text; dstack's own tokens are UUIDs.
_MIN_TOKEN_LENGTH = 16
_token = os.environ.get("DSTACK_SERVER_ADMIN_TOKEN", "")
if len(_token) < _MIN_TOKEN_LENGTH:
    _token = ""
_base_factory = logging.getLogRecordFactory()


def _redact(record, message):
    if isinstance(record.args, Mapping):
        # Keep a mapping argument, which handlers such as dstack's rich
        # handler read for options; escape the message so it formats as is.
        record.msg = message.replace("%", "%%")
    else:
        record.msg = message
        record.args = None


def _redacting_record_factory(*args, **kwargs):
    record = _base_factory(*args, **kwargs)
    try:
        message = record.getMessage()
    except Exception:
        # logging reports a failed format with the raw arguments on stderr.
        raw = str(record.msg) + repr(record.args)
        if str(record.msg).startswith(_PREFIX) or (_token and _token in raw):
            record.msg = _REDACTED
            record.args = None
        return record
    redacted = message
    if redacted.startswith(_PREFIX):
        # The logged token can differ from the variable: the variable only
        # initializes the admin of a new database.
        redacted = _PREFIX + _REDACTED
    if _token:
        redacted = redacted.replace(_token, _REDACTED)
    if redacted != message:
        _redact(record, redacted)
    return record


logging.setLogRecordFactory(_redacting_record_factory)
