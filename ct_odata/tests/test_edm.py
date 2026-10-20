import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient

from config import Config
from edm import FILTER_FUNCTIONS, metadata_xml, service_document
from main import create_app
from tests.fakes import KEY, FakeRegistry, basic, client_row
from tests.test_catalog import model

NS = {"edmx": "http://docs.oasis-open.org/odata/ns/edmx", "edm": "http://docs.oasis-open.org/odata/ns/edm"}


def parse(sets):
    return ET.fromstring(metadata_xml(sets))


def test_metadata_is_well_formed_csdl():
    root = parse(list(model().sets.values()))
    assert root.tag == f"{{{NS['edmx']}}}Edmx" and root.get("Version") == "4.0"
    schema = root.find("edmx:DataServices/edm:Schema", NS)
    assert schema.get("Namespace") == "ControlTower"
    types = {t.get("Name"): t for t in schema.findall("edm:EntityType", NS)}
    sets = {s.get("Name"): s for s in schema.findall("edm:EntityContainer/edm:EntitySet", NS)}
    assert set(types) == set(sets) == set(model().sets)
    assert sets["dv_item"].get("EntityType") == "ControlTower.dv_item"


def test_keys_and_property_facets():
    types = {t.get("Name"): t for t in parse(list(model().sets.values())).iter(f"{{{NS['edm']}}}EntityType")}
    kv = types["kv_picks"]
    assert [r.get("Name") for r in kv.findall("edm:Key/edm:PropertyRef", NS)] == \
        ["tenant_id", "company_code", "bucket", "section_code"]
    props = {p.get("Name"): p for p in kv.findall("edm:Property", NS)}
    assert props["bucket"].get("Type") == "Edm.DateTimeOffset"
    assert "wall-clock" in props["bucket"].find("edm:Annotation", NS).get("String")
    assert props["tenant_id"].get("Nullable") == "false"
    rv = {p.get("Name"): p for p in types["rv_scwt_task"].findall("edm:Property", NS)}
    assert (rv["qty"].get("Type"), rv["qty"].get("Precision"), rv["qty"].get("Scale")) == \
        ("Edm.Decimal", "20", "0")
    th = {p.get("Name"): p for p in types["kv__thresholds"].findall("edm:Property", NS)}
    assert th["red_value"].get("Nullable") is None              # nullable is the default


def test_capability_annotations():
    sets = {s.get("Name"): s for s in parse(list(model().sets.values())).iter(f"{{{NS['edm']}}}EntitySet")}
    terms = lambda s: {a.get("Term"): a for a in s.findall("edm:Annotation", NS)}   # noqa: E731
    dim = terms(sets["dv_item"])
    assert [x.text for x in dim["Capabilities.FilterFunctions"].iter(f"{{{NS['edm']}}}String")] == FILTER_FUNCTIONS
    assert dim["Capabilities.TopSupported"].get("Bool") == "true"
    assert "Capabilities.FilterRestrictions" not in dim
    fact = terms(sets["rv_scwt_task"])["Capabilities.FilterRestrictions"]
    assert [p.text for p in fact.iter(f"{{{NS['edm']}}}PropertyPath")] == ["create_date"]
    assert "Capabilities.FilterRestrictions" not in terms(sets["rv_scwt_door"])     # read whole


def test_description_is_escaped():
    m = model()
    s = m.sets["kv_picks"]
    s.description = 'Picks <"quoted"> & more'
    root = parse([s])
    t = root.find("edmx:DataServices/edm:Schema/edm:EntityType", NS)
    assert t.find("edm:Annotation", NS).get("String") == 'Picks <"quoted"> & more'


def test_service_document():
    doc = service_document("https://api.example.com/odata/v1", list(model().sets.values())[:2])
    assert doc["@odata.context"] == "https://api.example.com/odata/v1/$metadata"
    assert doc["value"][0] == {"name": doc["value"][0]["name"], "kind": "EntitySet",
                               "url": doc["value"][0]["name"]}


class FakeCatalog:
    def __init__(self, m):
        self.m = m

    def model(self, db):
        return self.m if db == "ct_reporting" else None

    def health(self):
        return {"entity_sets": len(self.m.sets), "last_catalog_refresh": None, "skipped": []}


def _client(scopes, m=None):
    app = create_app(Config(), registry=FakeRegistry(client_row(scopes=scopes)),
                     catalog=FakeCatalog(m or model()))
    return TestClient(app)


def _names(c):
    doc = c.get("/odata/v1", headers=basic("powerbi", KEY))
    assert doc.status_code == 200, doc.text
    assert doc.headers["content-type"].startswith("application/json;odata.metadata=minimal")
    meta = c.get("/odata/v1/$metadata", headers=basic("powerbi", KEY))
    assert meta.headers["content-type"].startswith("application/xml")
    in_meta = {s.get("Name") for s in ET.fromstring(meta.text).iter(f"{{{NS['edm']}}}EntitySet")}
    in_doc = {v["name"] for v in doc.json()["value"]}
    assert in_doc == in_meta                                    # both filtered the same way
    return in_doc


def test_scopes_filter_both_documents():
    assert _names(_client(["odata:measures", "odata:dimensions"])) == \
        {"kv_picks", "kv__catalog", "kv__thresholds", "dv_item"}
    assert _names(_client(["odata:dimensions"])) == {"dv_item"}
    assert _names(_client(["odata:detail:*"])) == {"dv_task", "rv_scwt_task", "rv_scwt_door"}
    assert _names(_client(["odata:detail:rv_scwt_task"])) == {"rv_scwt_task"}
    assert _names(_client(["sql"])) == set()


def test_trailing_slash_and_auth():
    c = _client(["odata:measures"])
    assert c.get("/odata/v1/", headers=basic("powerbi", KEY)).status_code == 200
    assert c.get("/odata/v1/$metadata").status_code == 401


def test_catalogue_not_loaded_is_503():
    app = create_app(Config(), registry=FakeRegistry(client_row()))
    r = TestClient(app).get("/odata/v1", headers=basic("powerbi", KEY))
    assert r.status_code == 503 and r.json()["error"]["code"] == "unavailable"
