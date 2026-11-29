"""YAML writing tuned for hand-edited records: no anchors/aliases, small mappings inline."""
from __future__ import annotations

import datetime as dt

import yaml


class RecordDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


def _repr_dict(dumper, data):
    # Mappings of plain scalars (e.g. ``source``) go on one line; everything else is block style.
    flow = bool(data) and all(isinstance(v, (str, int, float, bool, type(None), dt.date)) for v in data.values()) \
        and len(data) <= 4 and sum(len(str(v)) for v in data.values()) < 90
    return dumper.represent_mapping("tag:yaml.org,2002:map", data, flow_style=flow)


RecordDumper.add_representer(dict, _repr_dict)


def dump(data) -> str:
    return yaml.dump(data, Dumper=RecordDumper, sort_keys=False, allow_unicode=True, width=110)
