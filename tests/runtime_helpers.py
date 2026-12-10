"""Build the runtime data of a config entry in tests."""

from types import SimpleNamespace
from typing import Any

from custom_components.stiebel_eltron_isg.coordinator import StiebelEltronRuntimeData


def modbus_runtime(**kwargs: Any) -> StiebelEltronRuntimeData:
    """Return runtime data whose Modbus coordinator is a namespace of kwargs."""
    return StiebelEltronRuntimeData(modbus=SimpleNamespace(**kwargs))


def runtime_of(coordinator: Any) -> StiebelEltronRuntimeData:
    """Return runtime data reading Modbus through ``coordinator``, no web."""
    return StiebelEltronRuntimeData(modbus=coordinator)
