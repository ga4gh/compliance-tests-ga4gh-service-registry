# Public GA4GH registry observation — 2026-12-31 (UTC)

A bounded read-only run against the public Planet API root used Service Registry 1.0.0 and Service Info 1.0.0, pinned to their released commits. No genomic data or raw registry response is included in this repository.

Reproduce from the repository root:

```sh
python -m registry_compliance --base-url https://registry.ga4gh.org/v1 \
  --profile planet --max-lookups 5 \
  --output report.json --junit report.xml
```

The [JSON result](planet-2026-12-31.json) and [JUnit result](planet-2026-12-31.xml) record the actual command outcome (exit 1). Repeated schema failures are not independent defects. The 12 metadata requests identified three principal classes of observations:

1. **URI format:** six invalid optional URI fields across five service records in the unfiltered list, involving contact/documentation metadata. Four contacts appeared as bare email addresses, one documentation value lacked an absolute URI scheme, and one failed URI validation. The earlier structural-only pilot did not enforce these formats. A sampled lookup and filtered response reproduced some format errors.
2. **Type coverage:** 36 services, 36 distinct IDs, 10 observed standard type tuples versus 13 advertised tuples. DRS 1.1.0, htsget 1.2.0 and refget 1.0.0 were advertised only, in two consecutive list/type pairs. Planet may intentionally advertise types with no currently exposed services; maintainers should interpret this result against the deployment's intended semantics.
3. **Error schema:** a normal lookup for a randomly generated, absent ID returned HTTP 404, with an error object lacking the required `title` property. One sampled known ID had a path-segment/reserved-route issue and was deliberately not queried by this initial implementation.

The optional Planet filtering check returned the exact expected service-ID sets in both cases despite a format finding on one filtered response. These observations are implementation-specific at the given snapshot; they are not a security finding, full site certification or comprehensive inventory of all possible deviations.
