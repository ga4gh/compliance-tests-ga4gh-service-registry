"""Command-line runner; reports contain checks and counts, not raw services or secrets."""

import argparse
import json
import os
from pathlib import Path
import tempfile
import sys
import xml.etree.ElementTree as ET

from .suite import Suite
from .transport import Transport


def atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(text)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def junit(report):
    """Encode core FAIL as failures; core unavailable/skip as skipped; advisory/extension informative."""
    checks = report["checks"]
    root = ET.Element("testsuites")
    for cat in ("core", "advisory", "extension"):
        selected = [x for x in checks if x["category"] == cat]
        # Non-core findings never fail the normative CI gate.
        failures = sum(x["status"] == "FAIL" and cat == "core" for x in selected)
        skipped = sum(x["status"] in ("SKIP", "UNAVAILABLE") or
                      (cat != "core" and x["status"] == "FAIL") for x in selected)
        tests = ET.SubElement(root, "testsuite", name=cat, tests=str(len(selected)),
                              failures=str(failures), skipped=str(skipped), errors="0")
        for check in selected:
            case = ET.SubElement(tests, "testcase", classname=cat, name=check["id"])
            if check["status"] == "FAIL" and cat == "core":
                ET.SubElement(case, "failure", message=check["detail"]).text = json.dumps(check["evidence"])
            elif check["status"] != "PASS":
                ET.SubElement(case, "skipped", message=check["status"] + ": " + check["detail"])
            ET.SubElement(case, "system-out").text = json.dumps(check, sort_keys=True)
    return ET.tostring(root, encoding="unicode", xml_declaration=True) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="Registry API root, including version path")
    parser.add_argument("--profile", choices=("core", "planet"), default="core")
    parser.add_argument("--extended-registry", action="store_true",
                        help="Do not require the direct Registry service-info type")
    parser.add_argument("--max-lookups", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=10)
    parser.add_argument("--max-requests", type=int, default=25)
    parser.add_argument("--max-bytes", type=int, default=5_000_000)
    parser.add_argument("--output", type=Path, help="JSON output path (stdout by default)")
    parser.add_argument("--junit", type=Path, help="Optional JUnit output path")
    args = parser.parse_args(argv)
    if args.output and args.junit and args.output.resolve() == args.junit.resolve():
        parser.error("JSON and JUnit output paths must differ")
    try:
        transport = Transport(args.base_url, args.timeout, args.max_requests,
                              args.max_bytes, os.environ.get("GA4GH_REGISTRY_TOKEN"))
        report = Suite(transport, max_lookups=args.max_lookups,
                       planet=args.profile == "planet", direct=not args.extended_registry).run()
    except (ValueError, OSError, KeyError) as exc:
        print("Configuration/specification error: " + type(exc).__name__, file=sys.stderr)
        return 2
    report["base_url"] = transport.base_url
    report["transport"] = {
        "socket_timeout_seconds": args.timeout, "max_requests": args.max_requests,
        "max_response_bytes": args.max_bytes, "authenticated": "Authorization" in transport.headers,
    }
    body = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        atomic_write(args.output, body)
    else:
        print(body, end="")
    if args.junit:
        atomic_write(args.junit, junit(report))
    print("Core conformance: " + report["outcome"], file=sys.stderr)
    return {"PASS": 0, "FAIL": 1, "INCOMPLETE": 2}[report["outcome"]]


if __name__ == "__main__":
    raise SystemExit(main())
