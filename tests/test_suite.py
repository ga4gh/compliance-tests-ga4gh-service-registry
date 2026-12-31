import copy
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from registry_compliance.suite import Suite
from registry_compliance.transport import Response, Unavailable
from test_specification import SERVICE, INFO, T

EXTRA = {"group":"org.ga4gh","artifact":"htsget","version":"1.2.0"}


def response(obj, status=200, content_type="application/json"):
    return Response(status, content_type, json.dumps(obj).encode())


class Fixture:
    """Synthetic offline controls: no external network or private data."""
    def __init__(self, overrides=None):
        self.count = 0
        self.paths = []
        self.overrides = overrides or {}
        self.base_url = "https://example.org/registry"

    def get(self, path):
        self.count += 1
        self.paths.append(path)
        if path in self.overrides:
            value = self.overrides[path]
            if isinstance(value, list):
                value = value.pop(0)
            if isinstance(value, Exception):
                raise value
            return value
        parsed = urlsplit(path)
        if path == "/service-info":
            return response(INFO)
        if parsed.path == "/services":
            if parsed.query:
                filters = parse_qs(parsed.query).get("type", [])
                return response([SERVICE] if filters == ["org.ga4gh:drs:1.2.0"] else [])
            return response([SERVICE])
        if path == "/services/types":
            return response([T])
        if path == "/services/org.example.drs":
            return response(SERVICE)
        if path == "/services/org.example.missing":
            return response({"status":404,"title":"Not found"}, 404)
        raise AssertionError("Unexpected path " + path)


def run(fixture=None, **kwargs):
    return Suite(fixture or Fixture(), missing_id="org.example.missing", **kwargs).run()


def checks(report):
    return {x["id"]: x for x in report["checks"]}


def test_positive_controls():
    r = run()
    assert r["outcome"] == "PASS"
    assert r["counts"]["core"]["FAIL"] == 0
    assert checks(r)["missing_id.schema"]["status"] == "PASS"
    assert checks(r)["lookup.0.identity"]["status"] == "PASS"
    assert r["requests"] == 5


def test_implicit_planet_extension_not_queried():
    t = Fixture()
    run(t)
    assert not any("?" in p for p in t.paths)


def test_duplicate_services():
    r = run(Fixture({"/services":response([SERVICE, SERVICE])}))
    assert r["outcome"] == "FAIL"
    assert checks(r)["services.unique_ids"]["status"] == "FAIL"


def test_duplicate_types():
    r = run(Fixture({"/services/types":response([T,T])}))
    assert checks(r)["types.distinct"]["status"] == "FAIL"


def test_stable_advertised_only_types():
    r = run(Fixture({"/services/types":response([T, EXTRA])}))
    c = checks(r)["types.coverage"]
    assert c["status"] == "FAIL"
    assert c["evidence"]["advertised_only_ga4gh"] == [["org.ga4gh","htsget","1.2.0"]]
    assert r["requests"] == 7


def test_stable_missing_type():
    r = run(Fixture({"/services/types":response([])}))
    assert checks(r)["types.coverage"]["evidence"]["observed_only_count"] == 1


def test_snapshot_race_is_not_failure():
    r = run(Fixture({"/services/types":[response([T,EXTRA]), response([T])]}))
    assert checks(r)["types.coverage"]["status"] == "UNAVAILABLE"
    assert r["outcome"] == "INCOMPLETE"


def test_planet_error_shape_regression():
    r = run(Fixture({"/services/org.example.missing":response({"status":404,"error":"Not Found"},404)}))
    e = checks(r)["missing_id.schema"]
    assert e["status"] == "FAIL"
    assert e["evidence"]["errors"][0]["missing"] == ["title"]


def test_error_status_mismatch_regression():
    r = run(Fixture({"/services/org.example.missing":response({"status":400,"title":"Oops"},404)}))
    assert checks(r)["missing_id.schema"]["status"] == "FAIL"


def test_wrong_lookup_identity_detected():
    r = run(Fixture({"/services/org.example.drs":response({**SERVICE, "id":"different"})}))
    assert checks(r)["lookup.0.identity"]["status"] == "FAIL"


def test_direct_and_extended_distinction():
    t = Fixture({"/service-info":response({**INFO,"type":T})})
    assert checks(run(t))["service_info.type"]["status"] == "FAIL"
    assert run(t,direct=False)["outcome"] == "PASS"


def test_empty_registry_no_false_pass():
    r = run(Fixture({"/services":response([]),"/services/types":response([])}))
    assert checks(r)["lookup.sample"]["status"] == "SKIP"
    assert r["outcome"] == "INCOMPLETE"


@pytest.mark.parametrize("result,status", [
    (Unavailable("No response"),"UNAVAILABLE"),
    (response({},401),"SKIP"),
    (response({},403),"SKIP"),
    (response({},503),"UNAVAILABLE"),
    (response({},429),"UNAVAILABLE"),
    (response({},302),"UNAVAILABLE"),
    (response({},404),"FAIL"),
    (response({},200,"text/html"),"FAIL"),
    (Response(200,"application/json",b"{not valid"),"FAIL"),
    (Response(200,"application/json",b'[{"x":1,"x":2}]'),"FAIL"),
    (Response(200,"application/json",b'[NaN]'),"FAIL"),
])
def test_unavailable_invalid_and_auth_distinct(result, status):
    r = run(Fixture({"/services":result}))
    assert checks(r)["services.schema"]["status"] == status
    assert r["outcome"] != "PASS"


def test_planet_filter_correct():
    r = run(planet=True)
    assert checks(r)["planet.filter.0.matches"]["status"] == "PASS"
    assert checks(r)["planet.filter.0.matches"]["category"] == "extension"


def test_planet_filter_failure_not_core_failure():
    t = Fixture({"/services?type=org.ga4gh%3Adrs%3A1.2.0":response([])})
    r = run(t,planet=True)
    assert checks(r)["planet.filter.0.matches"]["status"] == "FAIL"
    assert r["outcome"] == "PASS"


def test_no_leaked_instance_values():
    bad = copy.deepcopy(SERVICE)
    bad["url"] = "TOP_SECRET_INVALID"
    r = run(Fixture({"/services":response([bad])}))
    assert "TOP_SECRET_INVALID" not in json.dumps(r)


def test_format_failure_does_not_block_independent_checks():
    bad = copy.deepcopy(SERVICE)
    bad["contactUrl"] = "not-a-uri"
    r = run(Fixture({"/services":response([bad])}))
    cs = checks(r)
    assert cs["services.schema"]["status"] == "FAIL"
    assert cs["services.schema"]["evidence"]["errors"][0]["format"] == "uri"
    assert cs["services.unique_ids"]["status"] == "PASS"
    assert cs["types.coverage"]["status"] == "PASS"
    assert cs["missing_id.schema"]["status"] == "PASS"
    assert r["outcome"] == "FAIL"
