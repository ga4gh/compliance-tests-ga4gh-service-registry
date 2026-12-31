# GA4GH Service Registry compliance tests

Read-only, version-pinned conformance checks for the GA4GH Service Registry API. This proposal implements the core of [issue #1](https://github.com/ga4gh/compliance-tests-ga4gh-service-registry/issues/1) for the [GIF AI Agents milestone](https://github.com/ga4gh/gif-project-ai-agents/issues/18).

The suite validates the four standardized metadata endpoints, independent cross-endpoint consistency, and normal error handling. It never follows registered service URLs, performs writes, retrieves genomic data, or intentionally induces server errors.

## Quick start

Python 3.11 or 3.12:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt -c constraints.txt
python -m registry_compliance \
  --base-url https://registry.ga4gh.org/v1 \
  --profile planet \
  --output report.json --junit report.xml
```

Replace the example API root with a registry you are permitted to validate, including its path prefix. Without `--profile planet`, the runner checks the core API only. The optional Planet profile evaluates the documented `type` filter as an extension, not a mandatory part of the core specification. Specify `--extended-registry` for an implementation that extends the registry standard and declares a different service type. For authenticated deployments, set `GA4GH_REGISTRY_TOKEN` in the environment; it is never accepted on the command line, transmitted over cleartext HTTP, or included in reports. Do not publish reports for private registries without reviewing them.

The default limits are 25 GET requests, 3 lookup samples, 10-second socket timeout, and 5 MB maximum per response. All redirects are refused. The CLI exposes bounded overrides with `--help`. It does not call advertised external service URLs or attempt authentication bypass. Use modest limits appropriate to each site's policy.

## Scope and interpretation

| Check | Basis | Category |
|---|---|---|
| `GET /service-info` success schema and direct registry type | Service Registry / Service Info 1.0.0 | Core |
| `GET /services` success schema, required fields and URI/date-time formats, unique IDs | Service Registry / Service Info 1.0.0 | Core |
| `GET /services/types` distinct values and cross-list coverage | Service Registry 1.0.0 | Core |
| Sampled `GET /services/{serviceId}` schema and requested ID | Service Registry 1.0.0 | Core |
| Lookup/list type agreement | Independent snapshot consistency | Advisory |
| Absent service ID: HTTP 404, error schema, body status matches HTTP | Service Registry 1.0.0 | Core |
| Filtered list agrees with initial unfiltered snapshot | Planet API documented extension | Extension |

The exact release OpenAPI 3.0.2 sources are included under `registry_compliance/specs` with upstream Apache-2.0 license files, commit identifiers, tags, and SHA-256 hashes. The runner checks their hashes, resolves local and known Service Info references offline, and validates the pinned schema subset using JSON Schema Draft 4 with explicit URI (RFC 3986), date-time (RFC 3339) and int32 format checks. This is not a general-purpose OpenAPI validator; it does not impose constraints absent from these released schemas. The RFC 3339 library does not accept leap-second timestamps; projects that expose such timestamps should review that edge case. Nonstandard but allowed fields, custom service types and non-semver service implementation versions are accepted.

For a mismatch between the observed service-type tuples and advertised distinct tuples, the runner repeats the two lists once. A changed result is inconclusive rather than a persistent violation; a stable mismatch is reported. It can still be caused by intentional registry extensions or filtering semantics, so owners should investigate rather than interpret a failure as certification or a security issue. Comparisons use the standard group/artifact/version triple, not arbitrary extension fields. Success schemas and semantic checks are separate: format-only violations do not prevent independent identity/coverage checks; structural faults do. Non-JSON, malformed UTF-8, duplicate object keys, and nonfinite JSON literals are rejected.

The absent-ID check chooses an unpredictable, syntactically ordinary identifier and checks that the candidate isn't in the current list. It is one ordinary GET. The runner does not force 401/403/500 responses against production; their schema contracts are tested offline. Normal authorization denial is SKIP, unavailable servers, rate limits, redirects, network errors and exhausted budgets are UNAVAILABLE; status codes and schema violations on expected responses are FAIL. Empty lists can be valid but cannot establish positive known-ID lookup behavior, so the outcome remains incomplete. Identity lookups are sampled, not exhaustive. If a service ID cannot safely be encoded as a distinct path segment, the lookup is skipped rather than changing the request target.

## Reports

JSON records timestamps, target base URL, specification file provenance, configured request budgets, result categories, check IDs, outcomes, and bounded diagnostic paths/counts. It does not store response bodies, service identifiers, access tokens, or instance values; public GA4GH type tuples are reported to help diagnose coverage mismatch. Output files are atomically replaced. Optional JUnit output preserves separate core/advisory/extension suites; non-core failures are informative, not CI-gating failures.

- **PASS (exit 0):** no failed or incomplete core checks.
- **FAIL (exit 1):** one or more core failures; advisory and extension results are separate.
- **INCOMPLETE (exit 2):** no core failures, but one or more core checks could not be established due to skip/unavailability. Configuration and specification integrity errors also exit 2.

The public-registry example in [reports](reports/) is a dated, read-only observation, not an official certification. Results may change as the deployment changes. The first preliminary pilot validated structural fields only; the full suite additionally enforces URI and date-time formats.

## Offline regression suite

```sh
python -m pip install -r requirements-dev.txt -c constraints.txt
python -m pytest -q
```

Tests use synthetic positive/negative control records and a loopback server, not the public registry. They cover malformed schemas, valid extensions, schema hash tampering, incorrect types/IDs, unstable snapshots, malformed error responses, independent checks despite format violations, response limits, no redirects, authorization outcomes, CLI and JUnit behavior. The GitHub Actions workflow runs these tests without making live registry requests. It installs dependencies before executing the offline tests.

## Provenance and licensing

The upstream Service Registry and Service Info specification snapshots are distributed under their respective included Apache-2.0 licenses. See their manifest for exact immutable source URLs.

The compliance repository did not contain a project-level license at the time of the initial proposal. Confirm the intended license for the new implementation with its maintainers before merging. Development was AI-assisted; source, test outcomes and limitations should be reviewed by the contributor.
