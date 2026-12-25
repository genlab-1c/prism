"""Один технический журнал на сеанс. Текст исключений и содержимое API не записываются."""

import logging
import re
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

from harness.schemas.logging import EVENT_COMPONENT, EVENTS
from harness.utils.diagnostic_files import Segments

log = logging.Logger("prism.diagnostics")
log.addHandler(logging.NullHandler())

_NUMERIC = set(
    "exit_code elapsed_ms pairs generation_workers score_workers check_workers attempt delay_ms retry_number http_status round timeout count failed completed total scored tokens".split()
)
_IDS = {
    "release": r"prism-[0-9.]+-\d{4}",
    "run_id": r"[0-9a-f]{10}",
    "task_id": r"(?:[AB]\d+|P\d+-\d+-\d+)",
    "model_id": r"[a-zA-Z0-9._:/@+-]{1,120}",
    "provider": r"[a-z0-9_]{1,40}",
    "error_type": r"[a-zA-Z_]{1,70}",
    "score_mode": r"after|parallel|later",
    "axis": r"[SMOP]",
    "stage": r"metadata|code|scoring",
    "reason": (
        r"tool_unavailable|missing_tests|missing_scorer|not_requested|gated_by_m|lock_unverified|"
        r"no_result|no_entry|candidate_error|execution_failed|invalid_profile|insufficient_counts|"
        r"cpu_exhausted|techlog_missing|incomplete_profiles|"
        r"generation_failed|no_execution_profile|missing_profile|crashed_before_tests|query_never_parsed|no_db_access|timeout|infra_error|round_limit|character_limit|object_limit|unmeasured"
    ),
}
_context = ContextVar("diagnostic_fields", default=None)


@contextmanager
def scope(**fields):
    token = _context.set({**(_context.get() or {}), **fields})
    try:
        yield
    finally:
        _context.reset(token)


def attempt(number):
    _context.set({**(_context.get() or {}), "attempt": number})


def bind(**fields):
    """Общие данные для потоков текущего CLI-сеанса под блокировкой holdout.session."""
    for sink in log.handlers:
        if isinstance(sink, _Journal):
            sink.acquire()
            try:
                sink.shared.update(fields)
                if fields.get("run_id"):
                    sink.flush_pending()
            finally:
                sink.release()


class _Journal(logging.Handler):
    def __init__(self, root, command, split, config):
        super().__init__()
        self.files = Segments(root, config.file)
        self.command = command
        self.split = split
        self.failed = False
        self.shared = {}
        self.pending = []
        self.thresholds = {
            key: logging.getLevelNamesMapping()[config.components.get(key, config.level)]
            for key in EVENTS
        }

    def emit(self, record):
        if self.failed or not isinstance(record.msg, str):
            return
        component = EVENT_COMPONENT.get(record.msg)
        if component is None or record.levelno < self.thresholds[component]:
            return
        fields = {**self.shared, **(_context.get() or {}), **record.__dict__}
        row = dict(
            at=datetime.fromtimestamp(record.created, UTC).isoformat(),
            level=record.levelname,
            command=self.command,
            split=self.split,
            component=component,
            event=record.msg,
        )
        for key in _NUMERIC:
            if type(fields.get(key)) is int:
                row[key] = fields[key]
        for key, pattern in _IDS.items():
            value = fields.get(key)
            if self.split != "open" and key in {"task_id", "model_id", "provider"}:
                continue
            if (
                isinstance(value, str)
                and re.fullmatch(pattern, value)
                and not value.lower().startswith(("sk-", "bearer"))
            ):
                row[key] = value
        if (
            not row.get("run_id")
            and self.command != "check"
            and record.msg in {"command_started", "bank_loaded"}
            and len(self.pending) < 64
        ):
            self.pending.append(row)
            return
        self.flush_pending()
        self.write_row(row)

    def flush_pending(self):
        while self.pending:
            row = self.pending.pop(0)
            for key in ("run_id", "release"):
                value = self.shared.get(key)
                if isinstance(value, str) and re.fullmatch(_IDS[key], value):
                    row[key] = value
            self.write_row(row)

    def write_row(self, row):
        if self.failed:
            return
        try:
            self.files.append(row)
        except (OSError, ValueError, RuntimeError):
            self.failed = True
            print("PRISM · запись технического журнала недоступна", file=sys.stderr)


@contextmanager
def session(command):
    from harness.bank import holdout
    from harness.settings import logging_settings

    config = logging_settings()
    if not config.enabled:
        yield
        return
    handler = _Journal(holdout.storage(), command, holdout.current(), config)
    log.addHandler(handler)
    started = time.monotonic()
    try:
        log.info("command_started")
        yield
    except KeyboardInterrupt:
        log.warning("interrupted")
        raise
    except (Exception, SystemExit) as exc:
        log.error("command_failed", extra={"error_type": type(exc).__name__})
        raise
    finally:
        log.debug(
            "session_closed", extra={"elapsed_ms": round((time.monotonic() - started) * 1000)}
        )
        log.removeHandler(handler)
        handler.flush_pending()
        handler.close()


def observe_progress(event, fields):
    if event == "run_done":
        log.info(
            "attempt_finished",
            extra={"attempt": fields.get("run"), "failed": int(not fields.get("success"))},
        )
    elif event == "done" and fields.get("infra"):
        log.warning("scoring_infrastructure_failure")
    elif event == "pair_done" and fields.get("success") is False:
        log.warning("generation_pair_incomplete")
