"""Read-only production equipment snapshots and GC device descriptors."""

import math
from datetime import datetime

from gathercore.interfaces.IO.devices.base import BaseDeviceBuilder
from gathercore.interfaces.IO.devices.models import DeviceBuildResult, DeviceInstance
from gathercore.myexceptions import ConfigException


def _reading(metric):
    value = metric["value"]
    if isinstance(value, (list, tuple)) and len(value) == 1:
        value = value[0]
    if not metric["dost"]:
        return None
    if metric["value_type"] == "string":
        return value if isinstance(value, str) and value else None
    if metric["value_type"] == "boolean":
        return bool(value) if value in (0, 1) else None
    if type(value) is int or (type(value) is float and math.isfinite(value)):
        return value
    return None


def equipment_state(args):
    """Publish a new snapshot without touching source channels or DB counters."""
    metrics = {}
    for key, spec in args.metrics.items():
        value = _reading(spec)
        metrics[key] = {"value": value, "dost": value is not None}
    state = args.state
    since = args.state_since
    args.result = {
        "state": state if type(state) is int and state in range(4) else 0,
        "state_since": since.isoformat() if isinstance(since, datetime) else None,
        "metrics": metrics,
    }


def _binding(value):
    return (
        isinstance(value, str) and value.startswith("@") and not value.startswith("@@")
    )


def build_equipment_descriptor(config):
    """Extract engineering metadata once, before resolving the live references."""
    name = config["name"]
    meta = config.get("meta") or {}
    args = config.get("args") or {}

    def require(ok, field):
        if not ok:
            raise ConfigException(f"{name}: invalid equipment_state {field}")

    for field in ("device_name", "device_comment", "device_type"):
        require(isinstance(meta.get(field), str) and meta[field].strip(), field)
    for field in ("project_id", "device_db_id"):
        require(type(meta.get(field)) is int, field)
    require(meta.get("profile_name") == "equipment_state", "profile_name")
    require(meta.get("profile_version") == "1.0", "profile_version")
    require(args.get("result") == "@self.result", "result")
    for field in ("state", "state_since"):
        require(_binding(args.get(field)), field)
    require(isinstance(args.get("metrics"), dict), "metrics")

    counter_ids = set()
    params = {
        "state": {
            "key": "state",
            "state_path": "state",
            "value_type": "number",
            "access": "read",
            "meta": {
                "kind": "state",
                "title": "Состояние оборудования",
                "enum": {"0": "N/A", "1": "Отключено", "2": "Включено", "3": "Работа"},
            },
        },
        "state_since": {
            "key": "state_since",
            "state_path": "state_since",
            "value_type": "string",
            "access": "read",
            "meta": {
                "kind": "timestamp",
                "title": "Начало текущего состояния",
                "format": "iso8601",
            },
        },
    }
    for key, spec in args["metrics"].items():
        label = f"metrics.{key}"
        require(
            isinstance(key, str) and key.isidentifier() and key not in params, label
        )
        require(isinstance(spec, dict), label)
        for field in ("value", "dost"):
            require(_binding(spec.get(field)), f"{label}.{field}")
        kind = spec.get("kind")
        require(kind in ("counter", "measurement", "signal"), f"{label}.kind")
        expected = spec.get("value_type")
        allowed = ("boolean", "string") if kind == "signal" else ("number",)
        require(expected in allowed, f"{label}.value_type")
        require(
            isinstance(spec.get("title"), str) and spec["title"].strip(),
            f"{label}.title",
        )
        if kind == "counter":
            cid = spec.get("counter_id")
            require(type(cid) is int and cid > 0, f"{label}.counter_id")
            require(cid not in counter_ids, f"{label}.counter_id")
            require(isinstance(spec.get("unit"), str) and spec["unit"].strip(), f"{label}.unit")
            counter_ids.add(cid)
        if "precision" in spec:
            require(
                type(spec["precision"]) is int and spec["precision"] >= 0,
                f"{label}.precision",
            )
        if "unit" in spec:
            require(isinstance(spec["unit"], str), f"{label}.unit")
        fields = ["kind", "title", "unit", "precision"]
        if "trend" in spec:
            trend = spec["trend"]
            require(kind == "measurement" and isinstance(trend, dict), label)
            seconds = trend.get("interval_sec")
            require(type(seconds) is int and seconds > 0 and 3600 % seconds == 0, label)
            ids = trend.get("series")
            require(isinstance(ids, dict) and set(ids) in ({"avg"}, {"min", "avg", "max"})
                    and all(type(i) is int and i > 0 for i in ids.values())
                    and len(set(ids.values())) == len(ids), label)
            require(set(trend) <= {"interval_sec", "series", "min_above", "limits"}, label)
            if "min_above" in trend:
                require(type(trend["min_above"]) in (int, float), f"{label}.trend.min_above")
            if "limits" in trend:
                limits = trend["limits"]
                require(isinstance(limits, dict)
                        and all(type(limits.get(k)) in (int, float) for k in ("min", "max"))
                        and limits["min"] < limits["max"], f"{label}.trend.limits")
            fields.append("trend")
        if kind == "counter":
            fields.append("counter_id")
        params[key] = {
            "key": key,
            "state_path": f"{label}.value",
            "dost_path": f"{label}.dost",
            "value_type": expected,
            "access": "read",
            "meta": {k: spec[k] for k in fields if k in spec},
        }

    return {
        "schema_version": 1,
        "device_type": meta["device_type"],
        "profile_name": meta["profile_name"],
        "profile_version": meta["profile_version"],
        "instance_key": meta["device_name"],
        "name": meta["device_comment"],
        "state": {"point": f"{name}.result"},
        "params": params,
        "meta": {
            "project_id": meta["project_id"],
            "device_db_id": meta["device_db_id"],
            "export": meta.get("export", True),
        },
    }


def register_equipment_descriptors(channels, descriptors):
    keys = {item["instance_key"] for item in descriptors}
    for config in channels:
        handlers = config.get("handler")
        if isinstance(handlers, list):
            if equipment_state not in handlers:
                continue
        elif handlers is not equipment_state:
            continue
        descriptor = build_equipment_descriptor(config)
        key = descriptor["instance_key"]
        if key in keys:
            raise ConfigException(f"Duplicate device instance_key: {key}")
        keys.add(key)
        descriptors.append(descriptor)


class EquipmentDescriptorBuilder(BaseDeviceBuilder):
    """Publish an existing virtual channel without adding sources or channels."""

    def __init__(self, descriptor):
        self.descriptor = descriptor
        self.instance = DeviceInstance(
            device_id=descriptor["meta"]["device_db_id"],
            name=descriptor["instance_key"],
            comment=descriptor["name"],
        )

    def build(self) -> DeviceBuildResult:
        return DeviceBuildResult(device_descriptors=[self.descriptor])


def equipment_devices(channels):
    """Resolve the project's monitoring profiles before GC binds channel args."""
    descriptors = []
    register_equipment_descriptors(channels, descriptors)
    return [EquipmentDescriptorBuilder(item) for item in descriptors]
