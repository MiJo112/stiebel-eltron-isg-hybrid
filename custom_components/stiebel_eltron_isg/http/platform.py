"""Entities for the values read from the ISG web interface.

Only values that Modbus does not provide get an entity here, see
``value_sources``. On ISGs without Modbus, every value of the web interface
does.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from ..const import ATTR_MANUFACTURER, DOMAIN
from ..entity import build_unique_id
from ..value_sources import ValuePair, modbus_pair
from .const import CREATE_KEYS_KEY, HW_VERSION_KEY, SW_VERSION_KEY
from .coordinator import StiebelEltronHttpCoordinator
from .isg_values import BINARY_SENSOR_DESCRIPTIONS, SENSOR_DESCRIPTIONS

if TYPE_CHECKING:
    from ..coordinator import StiebelEltronConfigEntry

# Platforms a paired Modbus value can live on.
MODBUS_PAIR_DOMAINS = ("sensor", "binary_sensor", "switch")
# States of a Modbus entity that does not get its value from this controller.
UNSERVED_STATES = (STATE_UNAVAILABLE, STATE_UNKNOWN)

# a drop of a total_increasing value by less than this is noise, not a reset
COUNTER_JITTER = 0.9


def http_unique_id(entry_id: str, key: str) -> str:
    """Return the unique id of a web interface entity.

    The ``http_`` part keeps it apart from a Modbus entity of the same key:
    both integrations used ``<entry id>_<key>`` and share key names such as
    ``compressor_starts`` or ``dew_point_temperature``.
    """
    return f"{entry_id}_http_{key}"


def modbus_family(entry: StiebelEltronConfigEntry) -> str | None:
    """Return the register family Modbus reads, None without Modbus."""
    modbus = entry.runtime_data.modbus
    return None if modbus is None else modbus.family.value


def paired_modbus_entities(
    hass: HomeAssistant, entry: StiebelEltronConfigEntry, pair: ValuePair
) -> list[tuple[str, str]]:
    """Return (Modbus key, entity id) of every existing entity reading a pair."""
    registry = er.async_get(hass)
    found = []
    for modbus_key in pair.modbus_keys:
        unique_id = build_unique_id(entry, modbus_key)
        for domain in MODBUS_PAIR_DOMAINS:
            if entity_id := registry.async_get_entity_id(domain, DOMAIN, unique_id):
                found.append((modbus_key, entity_id))
                break
    return found


class StiebelEltronHttpEntity(CoordinatorEntity[StiebelEltronHttpCoordinator]):
    """One value of the web interface."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: StiebelEltronHttpCoordinator,
        entry: StiebelEltronConfigEntry,
        description: EntityDescription,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = http_unique_id(entry.entry_id, description.key)
        # The same device as the Modbus entities. The MAC address is left out
        # on purpose: the manufacturer identifies an installation by it.
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer=ATTR_MANUFACTURER,
            sw_version=coordinator.device_data.get(SW_VERSION_KEY),
            hw_version=coordinator.device_data.get(HW_VERSION_KEY),
        )
        self._update_from_coordinator()

    @property
    def value_from_coordinator(self) -> Any:
        """Return this entity's current value, None if the ISG hides it."""
        return (self.coordinator.data or {}).get(self.entity_description.key)

    def _update_from_coordinator(self) -> None:
        """Take over the value of the latest update."""
        raise NotImplementedError

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._update_from_coordinator()
        super()._handle_coordinator_update()


class StiebelEltronHttpSensor(StiebelEltronHttpEntity, SensorEntity):
    """A value of the web interface."""

    def _update_from_coordinator(self) -> None:
        """Take over the value, keeping daily counters monotonic."""
        new_value = self.value_from_coordinator
        old_value = getattr(self, "_attr_native_value", None)
        if (
            self.entity_description.state_class == SensorStateClass.TOTAL_INCREASING
            and isinstance(new_value, float)
            and isinstance(old_value, float)
            and old_value * COUNTER_JITTER < new_value < old_value
        ):
            # The ISG recomputes daily counters and they can dip by a few Wh;
            # a real reset at midnight drops far below this band.
            new_value = old_value
        self._attr_native_value = new_value


class StiebelEltronHttpBinarySensor(StiebelEltronHttpEntity, BinarySensorEntity):
    """An on/off item of an ISG status page."""

    def _update_from_coordinator(self) -> None:
        """Take over the on/off state."""
        self._attr_is_on = self.value_from_coordinator


def _async_add_seen(  # noqa: C901, PLR0913, PLR0915
    hass: HomeAssistant,
    entry: StiebelEltronConfigEntry,
    async_add_entities: AddEntitiesCallback,
    descriptions: Iterable[EntityDescription],
    factory: Callable[..., StiebelEltronHttpEntity],
    *,
    is_seen: Callable[[Any], bool] = lambda value: value is not None,
    always_seen: Callable[[Any, dict[str, Any]], bool] = lambda *_: False,
) -> None:
    """Add an entity once its value has been seen.

    What an ISG shows depends on model, controller and operating state, so an
    entity is created once its value was seen now, in an earlier run (it is in
    the entity registry) or later on.

    A value Modbus also reads is left to Modbus, unless this controller does
    not serve it there: the Modbus entity does not exist or has no value. That
    is only known once the Modbus entities have been added, so these values
    are decided from the first web update after setup on.
    """
    if (http := entry.runtime_data.http) is None:
        return
    coordinator = http.coordinator
    registry = er.async_get(hass)
    known = {
        entity.unique_id
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    family = modbus_family(entry)
    pending = {description.key: description for description in descriptions}

    def _modbus_serves(key: str) -> bool:
        """Return True if the paired Modbus entity exists and has a value."""
        if (pair := modbus_pair(key, family)) is None:
            return False
        modbus = entry.runtime_data.modbus
        if modbus is None:
            return False
        if not modbus.last_update_success:
            # A Modbus outage says nothing about what the controller serves:
            # decide on a later update instead of adding a duplicate for good.
            return True
        for modbus_key, entity_id in paired_modbus_entities(hass, entry, pair):
            registry_entry = registry.async_get(entity_id)
            if registry_entry is not None and registry_entry.disabled_by:
                # A disabled entity has no state. If its register holds a
                # value, the entity was turned off on purpose: no web stand-in
                # either. An empty register (or one no platform declared) is
                # not served, whoever disabled the entity.
                if modbus.key_has_value(modbus_key):
                    return True
                continue
            state = hass.states.get(entity_id)
            if state is not None and state.state not in UNSERVED_STATES:
                return True
        return False

    @callback
    def _async_remove_duplicate(unique_id: str) -> None:
        for domain in ("sensor", "binary_sensor"):
            if entity_id := registry.async_get_entity_id(domain, DOMAIN, unique_id):
                registry.async_remove(entity_id)
        known.discard(unique_id)

    # Paired values added as web stand-ins; checked again on every update, as
    # the Modbus side may only start serving them later (a switch that shows
    # the web state, a register that fills after a restart of the controller).
    stand_ins: dict[str, EntityDescription] = {}

    @callback
    def _async_recheck_stand_ins() -> None:
        for key, description in list(stand_ins.items()):
            if _modbus_serves(key):
                _async_remove_duplicate(http_unique_id(entry.entry_id, key))
                del stand_ins[key]
                pending[key] = description

    @callback
    def _async_add(*, initial: bool = False) -> None:
        data = coordinator.data or {}
        new_entities = []
        if not initial:
            _async_recheck_stand_ins()
        for key, description in list(pending.items()):
            unique_id = http_unique_id(entry.entry_id, key)
            if modbus_pair(key, family) is not None:
                if initial:
                    continue
                if _modbus_serves(key):
                    if unique_id in known:
                        # A web stand-in from an earlier release or a wrong
                        # pair: Modbus reads the value, drop the duplicate.
                        _async_remove_duplicate(unique_id)
                        del pending[key]
                    continue
            value = data.get(key)
            if (
                is_seen(value)
                or (value is not None and always_seen(description, data))
                or unique_id in known
            ):
                del pending[key]
                if modbus_pair(key, family) is not None:
                    stand_ins[key] = description
                new_entities.append(factory(coordinator, entry, description))
        if new_entities:
            async_add_entities(new_entities)

    _async_add(initial=True)
    entry.async_on_unload(coordinator.async_add_listener(_async_add))


@callback
def async_add_http_sensors(
    hass: HomeAssistant,
    entry: StiebelEltronConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the sensors of the web interface."""
    _async_add_seen(
        hass, entry, async_add_entities, SENSOR_DESCRIPTIONS, StiebelEltronHttpSensor
    )


@callback
def async_add_http_binary_sensors(
    hass: HomeAssistant,
    entry: StiebelEltronConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the status items of the web interface."""
    _async_add_seen(
        hass,
        entry,
        async_add_entities,
        BINARY_SENSOR_DESCRIPTIONS,
        StiebelEltronHttpBinarySensor,
        # status pages list "on" items only: an item that was never on (e.g.
        # defrost on a brine heat pump) may not exist on this model at all
        is_seen=lambda value: value is True,
        always_seen=lambda description, data: (
            description.always_create
            or description.key in data.get(CREATE_KEYS_KEY, ())
        ),
    )
