"""The service document and $metadata (CSDL XML) for the sets a client may see.

Annotations tell Power Query what folds: the filter functions the translator supports,
sorting / top / skip / count, and on every fact or detail set the date column as a
required filter property (spec "Metadata").
"""

from xml.sax.saxutils import escape, quoteattr

from catalog import EntitySet

NAMESPACE = "ControlTower"
CONTAINER = "Container"

# The $filter functions filter.py translates (spec "Query options").
FILTER_FUNCTIONS = ["startswith", "endswith", "contains", "tolower", "toupper", "trim", "length",
                    "substring", "indexof", "year", "month", "day", "hour", "minute", "second",
                    "date", "time", "now"]

_VOCABULARIES = [
    ("https://oasis-tcs.github.io/odata-vocabularies/vocabularies/Org.OData.Core.V1.xml",
     "Org.OData.Core.V1", "Core"),
    ("https://oasis-tcs.github.io/odata-vocabularies/vocabularies/Org.OData.Capabilities.V1.xml",
     "Org.OData.Capabilities.V1", "Capabilities"),
]

BUCKET_NOTE = "Local wall-clock time of the tenant, not UTC; remove the zone on load."


def service_document(root: str, sets: list[EntitySet]) -> dict:
    return {"@odata.context": f"{root}/$metadata",
            "value": [{"name": s.name, "kind": "EntitySet", "url": s.name} for s in sets]}


def _property(p, group: str) -> str:
    attrs = [f"Name={quoteattr(p.name)}", f"Type={quoteattr(p.edm)}"]
    if not p.nullable:
        attrs.append('Nullable="false"')
    if p.edm == "Edm.Decimal":
        attrs += [f'Precision="{p.precision}"', f'Scale="{p.scale}"']
    elif p.edm == "Edm.DateTimeOffset" and p.precision:
        attrs.append(f'Precision="{p.precision}"')
    tag = "<Property " + " ".join(attrs)
    if p.name == "bucket" and group == "measures" and p.edm == "Edm.DateTimeOffset":
        return f'{tag}><Annotation Term="Core.Description" String={quoteattr(BUCKET_NOTE)}/></Property>'
    return tag + "/>"


def _entity_type(s: EntitySet) -> str:
    keys = "".join(f"<PropertyRef Name={quoteattr(k)}/>" for k in s.key)
    props = "".join(_property(p, s.group) for p in s.props)
    desc = (f'<Annotation Term="Core.Description" String={quoteattr(s.description)}/>'
            if s.description else "")
    return f"<EntityType Name={quoteattr(s.name)}><Key>{keys}</Key>{props}{desc}</EntityType>"


def _bool(term: str) -> str:
    return f'<Annotation Term="Capabilities.{term}" Bool="true"/>'


def _record(term: str, *values: str) -> str:
    return f'<Annotation Term="Capabilities.{term}"><Record>{"".join(values)}</Record></Annotation>'


def _entity_set(s: EntitySet) -> str:
    functions = "".join(f"<String>{f}</String>" for f in FILTER_FUNCTIONS)
    notes = [
        f'<Annotation Term="Capabilities.FilterFunctions"><Collection>{functions}</Collection></Annotation>',
        _record("SortRestrictions", '<PropertyValue Property="Sortable" Bool="true"/>'),
        _bool("TopSupported"),
        _bool("SkipSupported"),
        _record("CountRestrictions", '<PropertyValue Property="Countable" Bool="true"/>'),
    ]
    if s.windowed:
        notes.append(_record(
            "FilterRestrictions",
            '<PropertyValue Property="Filterable" Bool="true"/>',
            '<PropertyValue Property="RequiresFilter" Bool="true"/>',
            '<PropertyValue Property="RequiredProperties"><Collection>'
            f"<PropertyPath>{escape(s.date_column)}</PropertyPath></Collection></PropertyValue>"))
    return (f"<EntitySet Name={quoteattr(s.name)} EntityType={quoteattr(f'{NAMESPACE}.{s.name}')}>"
            f"{''.join(notes)}</EntitySet>")


def metadata_xml(sets: list[EntitySet]) -> str:
    refs = "".join(
        f'<edmx:Reference Uri={quoteattr(uri)}><edmx:Include Namespace={quoteattr(ns)} '
        f"Alias={quoteattr(alias)}/></edmx:Reference>" for uri, ns, alias in _VOCABULARIES)
    types = "".join(_entity_type(s) for s in sets)
    container = (f'<EntityContainer Name="{CONTAINER}">'
                 f"{''.join(_entity_set(s) for s in sets)}</EntityContainer>")
    return ('<?xml version="1.0" encoding="utf-8"?>'
            '<edmx:Edmx Version="4.0" xmlns:edmx="http://docs.oasis-open.org/odata/ns/edmx">'
            f"{refs}<edmx:DataServices>"
            f'<Schema Namespace="{NAMESPACE}" xmlns="http://docs.oasis-open.org/odata/ns/edm">'
            f"{types}{container}</Schema></edmx:DataServices></edmx:Edmx>")
