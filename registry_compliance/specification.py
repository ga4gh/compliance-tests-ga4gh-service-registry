"""Resolve the pinned specification locally, with no remote JSON Schema retrieval."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json

from jsonschema import Draft4Validator, FormatChecker
from rfc3339_validator import validate_rfc3339
from rfc3986_validator import validate_rfc3986
import yaml

SPEC_DIR = Path(__file__).with_name("specs")
SERVICE_INFO_REF = (
    "https://raw.githubusercontent.com/ga4gh-discovery/"
    "ga4gh-service-info/v1.0.0/service-info.yaml"
)
REQUIRED_FILES = {
    "service-registry.yaml", "service-info.yaml",
    "service-registry.LICENSE", "service-info.LICENSE",
}
FORMATS = FormatChecker()


@FORMATS.checks("uri")
def uri(value):
    return not isinstance(value, str) or bool(validate_rfc3986(value, rule="URI"))


@FORMATS.checks("date-time")
def timestamp(value):
    return not isinstance(value, str) or bool(validate_rfc3339(value))


@FORMATS.checks("int32")
def int32(value):
    return not isinstance(value, int) or -(2**31) <= value < 2**31


def pointer(doc, fragment):
    if not fragment.startswith("/"):
        raise ValueError("Unsupported schema reference")
    for part in fragment[1:].split("/"):
        doc = doc[part.replace("~1", "/").replace("~0", "~")]
    return doc


class Specification:
    def __init__(self, directory=SPEC_DIR):
        directory = Path(directory)
        self.manifest = json.loads((directory / "manifest.json").read_text())
        if set(self.manifest) != REQUIRED_FILES:
            raise ValueError("Unexpected vendored specification manifest")
        for name, metadata in self.manifest.items():
            if sha256((directory / name).read_bytes()).hexdigest() != metadata["sha256"]:
                raise ValueError(f"Specification checksum mismatch: {name}")
        self.docs = {
            name: yaml.safe_load((directory / name).read_bytes())
            for name in ("service-registry.yaml", "service-info.yaml")
        }
        for doc in self.docs.values():
            if doc["info"]["version"] != "1.0.0" or doc["openapi"] != "3.0.2":
                raise ValueError("Unsupported specification version")

    def _resolve(self, value, source, stack=()):
        if isinstance(value, list):
            return [self._resolve(item, source, stack) for item in value]
        if not isinstance(value, dict):
            return value
        if "$ref" in value:
            ref = value["$ref"]
            path, separator, fragment = ref.partition("#")
            if not separator:
                raise ValueError("Reference without fragment")
            if path == SERVICE_INFO_REF:
                target = "service-info.yaml"
            elif not path:
                target = source
            else:
                raise ValueError("Reference not in pinned specification set")
            reference = (target, fragment)
            if reference in stack:
                raise ValueError("Unexpected recursive schema")
            return self._resolve(
                pointer(self.docs[target], fragment), target, (*stack, reference)
            )
        return {k: self._resolve(v, source, stack) for k, v in value.items()}

    def response_schema(self, path, status):
        source = "service-registry.yaml"
        responses = self.docs[source]["paths"][path]["get"]["responses"]
        response = responses.get(str(status), responses.get("default"))
        if response is None:
            raise ValueError("Response is not defined")
        resolved = self._resolve(deepcopy(response), source)
        schema = resolved["content"]["application/json"]["schema"]
        Draft4Validator.check_schema(schema)
        return schema

    def validate(self, path, status, instance):
        schema = self.response_schema(path, status)
        errors = Draft4Validator(schema, format_checker=FORMATS).iter_errors(instance)
        # Do not serialize messages or instance values; registries can be private.
        entries = [
                {
                    "path": "/" + "/".join(
                        str(k).replace("~", "~0").replace("/", "~1")
                        for k in error.absolute_path
                    ),
                    "constraint": str(error.validator),
                    "schema_path": "/" + "/".join(str(k) for k in error.absolute_schema_path),
                    **({"format": str(error.validator_value)} if error.validator == "format" else {}),
                    **(
                        {"missing": sorted(set(error.validator_value) - set(error.instance))}
                        if error.validator == "required" and isinstance(error.instance, dict)
                        else {}
                    ),
                }
                for error in errors
            ]
        unique = {json.dumps(item, sort_keys=True): item for item in entries}
        return sorted(unique.values(), key=lambda x: (x["path"], x["schema_path"]))
