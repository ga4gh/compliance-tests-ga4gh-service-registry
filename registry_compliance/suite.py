"""Core specification checks plus separately classified advisory/Planet checks."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from urllib.parse import quote, urlencode
import uuid

from . import __version__
from .specification import Specification
from .transport import Unavailable

REGISTRY_TYPE = ("org.ga4gh", "service-registry", "1.0.0")


def now():
    return datetime.now(timezone.utc).isoformat()


def type_key(item):
    return tuple(item[field] for field in ("group", "artifact", "version"))


def unique_ids(services):
    return {item["id"] for item in services}


def service_types(services):
    return {type_key(item["type"]) for item in services}


@dataclass
class Check:
    id: str
    category: str
    status: str
    detail: str
    evidence: dict


class Suite:
    def __init__(self, transport, *, max_lookups=3, planet=False, direct=True,
                 missing_id=None, specification=None):
        if not 1 <= max_lookups <= 20:
            raise ValueError("max_lookups must be between 1 and 20")
        self.transport = transport
        self.spec = specification or Specification()
        self.max_lookups, self.planet, self.direct = max_lookups, planet, direct
        self.missing_id = missing_id or "org.ga4gh.conformance.missing." + uuid.uuid4().hex
        self.checks = []

    def add(self, id, status, detail, category="core", **evidence):
        self.checks.append(Check(id, category, status, detail, evidence))

    def fetch(self, id, path, template=None, expected=200, category="core"):
        """Return parsed and schema-valid JSON, else None; record transport/contract separately."""
        template = template or path
        try:
            response = self.transport.get(path)
        except Unavailable as exc:
            self.add(id, "UNAVAILABLE", str(exc), category)
            return None
        ev = {"http_status": response.status}
        if response.status in (401, 403):
            self.add(id, "SKIP", "Authorization required or access forbidden", category, **ev)
            return None
        if 300 <= response.status < 400:
            self.add(id, "UNAVAILABLE", "Redirect not followed", category, **ev)
            return None
        if response.status >= 500 or response.status == 429:
            self.add(id, "UNAVAILABLE", "Service unavailable or rate-limited", category, **ev)
            return None
        if response.status != expected:
            self.add(id, "FAIL", f"Expected HTTP {expected}", category, **ev)
            return None
        if response.content_type.split(";", 1)[0].strip().lower() != "application/json":
            self.add(id, "FAIL", "Expected application/json", category, **ev)
            return None
        try:
            data = response.json()
        except (ValueError, UnicodeError, RecursionError):
            self.add(id, "FAIL", "Invalid UTF-8 JSON", category, **ev)
            return None
        errors = self.spec.validate(template, response.status, data)
        if errors:
            self.add(id, "FAIL", "Response violates pinned schema", category,
                     errors=errors, **ev)
            # URI/date-time format violations do not make IDs and type tuples unusable.
            # Continue independent checks only when every structural constraint passed.
            if expected == 200 and all(error["constraint"] == "format" for error in errors):
                return data
            return None
        if expected >= 400 and data["status"] != response.status:
            self.add(id, "FAIL", "Error status does not match HTTP status", category, **ev)
            return None
        self.add(id, "PASS", "HTTP status and response schema conform", category, **ev)
        return data

    def run(self):
        start = now()
        info = self.fetch("service_info.schema", "/service-info")
        services = self.fetch("services.schema", "/services")
        types = self.fetch("types.schema", "/services/types")

        if info is None:
            self.add("service_info.type", "SKIP", "Service information unavailable")
        elif self.direct:
            self.add("service_info.type", "PASS" if type_key(info["type"]) == REGISTRY_TYPE else "FAIL",
                     "Direct registry service type must be org.ga4gh:service-registry:1.0.0")
        else:
            self.add("service_info.type", "SKIP", "Extended registry profile selected", "advisory")

        if services is None:
            self.add("services.unique_ids", "SKIP", "Service list unavailable")
            self.add("lookup.sample", "SKIP", "No valid service list available")
        else:
            ids = unique_ids(services)
            self.add("services.unique_ids", "PASS" if len(ids) == len(services) else "FAIL",
                     "Service identifiers must be unique", services=len(services), unique_ids=len(ids))
            selected = sorted(ids)
            # Prioritize the registry's own record if it is present, then stable lexical order.
            if info is not None and info["id"] in selected:
                selected.remove(info["id"])
                selected.insert(0, info["id"])
            if not selected:
                self.add("lookup.sample", "SKIP", "Empty registry; no known ID to sample")
            by_id = {item["id"]: item for item in services}
            for index, service_id in enumerate(selected[:self.max_lookups]):
                if service_id in ("", ".", "..", "types") or "/" in service_id or "\\" in service_id:
                    self.add(f"lookup.{index}", "SKIP",
                             "ID conflicts with a path segment or reserved route")
                    continue
                path = "/services/" + quote(service_id, safe="")
                result = self.fetch(f"lookup.{index}.schema", path, "/services/{serviceId}")
                if result is not None:
                    self.add(f"lookup.{index}.identity",
                             "PASS" if result["id"] == service_id else "FAIL",
                             "Lookup must return the requested service ID")
                    self.add(f"lookup.{index}.type_consistency",
                             "PASS" if type_key(result["type"]) == type_key(by_id[service_id]["type"]) else "FAIL",
                             "Lookup and list type should agree; concurrent updates may explain drift",
                             "advisory")

        if types is None:
            self.add("types.distinct", "SKIP", "Service type list unavailable")
        else:
            keys = {type_key(t) for t in types}
            self.add("types.distinct", "PASS" if len(keys) == len(types) else "FAIL",
                     "Advertised service types must be distinct",
                     advertised=len(types), distinct=len(keys))

        if services is None or types is None:
            self.add("types.coverage", "SKIP", "Cross-endpoint comparison requires both responses")
        else:
            observed, advertised = service_types(services), {type_key(t) for t in types}
            if observed == advertised:
                self.add("types.coverage", "PASS", "Advertised types match exposed services",
                         observed=len(observed), advertised=len(advertised))
            else:
                # Bracket this inconsistency with a second observation to reduce race false positives.
                next_services = self.fetch("types.repeat.services", "/services")
                next_types = self.fetch("types.repeat.types", "/services/types")
                if (
                    next_services is None or next_types is None
                    or service_types(next_services) != observed
                    or {type_key(t) for t in next_types} != advertised
                ):
                    self.add("types.coverage", "UNAVAILABLE",
                             "Mismatch not stable across two snapshots; inconclusive")
                else:
                    # Only public GA4GH standard identifiers are written to the report.
                    def standard_types(values):
                        return [list(t) for t in sorted(values) if t[0] == "org.ga4gh"]
                    self.add("types.coverage", "FAIL",
                             "Stable mismatch: advertised types differ from exposed services",
                             observed=len(observed), advertised=len(advertised),
                             advertised_only_count=len(advertised - observed),
                             observed_only_count=len(observed - advertised),
                             advertised_only_ga4gh=standard_types(advertised - observed),
                             observed_only_ga4gh=standard_types(observed - advertised))

        missing_id = self.missing_id
        if services is None:
            self.add("missing_id.schema", "SKIP", "No list available to establish absence")
        elif missing_id in unique_ids(services):
            self.add("missing_id.schema", "SKIP", "Candidate already exists")
        elif not missing_id or missing_id in (".", "..", "types") or any(c in missing_id for c in "/\\"):
            self.add("missing_id.schema", "SKIP", "Candidate ID cannot be safely encoded")
        else:
            self.fetch("missing_id.schema", "/services/" + quote(missing_id, safe=""),
                       "/services/{serviceId}", expected=404)

        if self.planet:
            if services is None or types is None:
                self.add("planet.filter", "SKIP", "Both lists required for filtering", "extension")
            else:
                seen = service_types(services)
                extra = {type_key(t) for t in types} - seen
                # One represented type and, when available, one advertised-only type.
                cases = sorted(seen)[:1] + sorted(extra)[:1]
                if not cases:
                    self.add("planet.filter", "SKIP", "No available types", "extension")
                for index, key in enumerate(cases):
                    data = self.fetch(
                        f"planet.filter.{index}.schema",
                        "/services?" + urlencode({"type": ":".join(key)}),
                        "/services", category="extension",
                    )
                    if data is not None:
                        expected = {x["id"] for x in services if type_key(x["type"]) == key}
                        actual = unique_ids(data)
                        matches = expected == actual and len(actual) == len(data) and all(type_key(x["type"]) == key for x in data)
                        self.add(f"planet.filter.{index}.matches", "PASS" if matches else "FAIL",
                                 "Filtered IDs/types match the unfiltered snapshot", "extension",
                                 expected=len(expected), actual=len(data))

        counts = {
            c: {s: sum(x.category == c and x.status == s for x in self.checks)
                for s in ("PASS", "FAIL", "SKIP", "UNAVAILABLE")}
            for c in ("core", "advisory", "extension")
        }
        core = counts["core"]
        outcome = "FAIL" if core["FAIL"] else "INCOMPLETE" if core["SKIP"] or core["UNAVAILABLE"] else "PASS"
        return {
            "report_version": 1, "tool_version": __version__, "started_at": start,
            "finished_at": now(), "profile": "planet" if self.planet else "core",
            "direct_registry": self.direct, "max_lookups": self.max_lookups,
            "requests": self.transport.count, "specifications": self.spec.manifest,
            "outcome": outcome, "counts": counts,
            "checks": [asdict(check) for check in self.checks],
        }
