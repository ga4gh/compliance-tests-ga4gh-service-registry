import copy
import json
from pathlib import Path
import shutil

import pytest

from registry_compliance.specification import Specification, SPEC_DIR

T = {"group": "org.ga4gh", "artifact": "drs", "version": "1.2.0"}
REG = {"group": "org.ga4gh", "artifact": "service-registry", "version": "1.0.0"}
SERVICE = {
    "id": "org.example.drs", "name": "Example DRS", "type": T,
    "organization": {"name": "Example", "url": "https://example.org"},
    "version": "build-1", "url": "https://example.org/drs",
    "contactUrl": "mailto:help@example.org", "createdAt": "2026-01-02T03:04:05Z",
}
INFO = {**SERVICE, "id": "org.example.registry", "type": REG,
        "url": "https://example.org/registry"}


@pytest.fixture
def spec():
    return Specification()


@pytest.mark.parametrize("path,instance", [
    ("/service-info", INFO),
    ("/services", [SERVICE]),
    ("/services", []),
    ("/services/types", [T]),
    ("/services/types", []),
    ("/services/{serviceId}", SERVICE),
])
def test_valid_success(spec, path, instance):
    assert not spec.validate(path, 200, instance)


@pytest.mark.parametrize("field", ["id", "name", "type", "organization", "version", "url"])
def test_required_fields(spec, field):
    value = copy.deepcopy(SERVICE)
    value.pop(field)
    errors = spec.validate("/services/{serviceId}", 200, value)
    assert any(field in e.get("missing", []) for e in errors)


@pytest.mark.parametrize("field,bad", [
    ("url", "not a URI"),
    ("url", "/relative"),
    ("contactUrl", "bad contact"),
    ("createdAt", "2026-99-99T25:00:00Z"),
    ("createdAt", "2026-01-02T03:04:05"),
    ("type", {"group": "org.ga4gh", "artifact": "drs"}),
    ("organization", {"name": "Example"}),
    ("organization", {"name": "Example", "url": "relative"}),
    ("version", 1),
])
def test_invalid_fields(spec, field, bad):
    value = copy.deepcopy(SERVICE)
    value[field] = bad
    assert spec.validate("/services/{serviceId}", 200, value)


def test_permitted_extensions_and_non_semver(spec):
    value = copy.deepcopy(SERVICE)
    value["arbitraryExtension"] = {"nested": ["x"]}
    value["organization"]["shortName"] = "Example"
    value["environment"] = "custom"
    value["version"] = "2026-12-31"
    assert not spec.validate("/services/{serviceId}", 200, value)


def test_invalid_list_items(spec):
    assert spec.validate("/services", 200, {})
    assert spec.validate("/services", 200, [SERVICE, {}])
    assert spec.validate("/services/types", 200, [T, {"artifact":"drs"}])


@pytest.mark.parametrize("status", [401, 403, 404, 500, 418])
def test_error_schema(spec, status):
    assert not spec.validate("/services/{serviceId}", status, {"status":status,"title":"Error"})
    assert spec.validate("/services/{serviceId}", status, {"status":status,"error":"Error"})
    assert spec.validate("/services/{serviceId}", status, {"status":"404","title":"Error"})
    assert spec.validate("/services/{serviceId}", status, {"status":2**40,"title":"Error"})


def test_checksum_detects_replaced_spec(tmp_path):
    shutil.copytree(SPEC_DIR, tmp_path / "specs")
    p = tmp_path / "specs" / "service-info.yaml"
    p.write_bytes(p.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="checksum"):
        Specification(tmp_path / "specs")


def test_no_unpinned_ref(spec):
    with pytest.raises(ValueError, match="pinned"):
        spec._resolve({"$ref":"https://example.org/private.json#/schema"}, "service-registry.yaml")
