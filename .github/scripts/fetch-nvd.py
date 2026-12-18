#!/usr/bin/env python3
"""Synchronize the NVD CVE API into a Buildroot-compatible local mirror."""

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
from http.client import IncompleteRead
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request


API_URL = "https://services.nvd.nist.gov/rest/json/cves/2.0"
CVE_ID = re.compile(r"CVE-([0-9]{4})-([0-9]{4,})")
MAX_RESPONSE = 256 * 1024 * 1024
MAX_RANGE_SECONDS = 120 * 86400
API_RESULTS_PER_PAGE = 2000
INCREMENTAL_OVERLAP_SECONDS = 300
ANONYMOUS_DELAY = 7.0
API_KEY_DELAY = 1.0
MAX_ATTEMPTS = 8
INDEX_FILE = "entry-index.json"
MAX_SYNC_PAGES = 10000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "unexpected NVD API redirect", headers, fp)


def utc_iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def utc_text(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_nvd_timestamp(value):
    if not isinstance(value, str):
        raise ValueError("NVD timestamp is not a string")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.timestamp()


def entry_path(root, cve_id):
    match = CVE_ID.fullmatch(cve_id)
    if match is None:
        raise ValueError("invalid CVE ID")
    year, number = match.groups()
    return root / "git" / f"CVE-{year}" / f"CVE-{year}-{number[:-2]}xx" / f"{cve_id}.json"


def canonical_bytes(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def write_json_atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical_bytes(value))
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def cpe_product(criteria):
    if not isinstance(criteria, str):
        return None
    parts = criteria.split(":")
    if len(parts) < 5 or parts[:2] != ["cpe", "2.3"]:
        return None
    return parts[4] or None


def iter_cpe_matches(node):
    matches = node.get("cpeMatch", [])
    if isinstance(matches, list):
        yield from (match for match in matches if isinstance(match, dict))
    children = node.get("children", [])
    if isinstance(children, list):
        for child in children:
            if isinstance(child, dict):
                yield from iter_cpe_matches(child)


def affected_products(cve):
    products = set()
    configurations = cve.get("configurations", [])
    if not isinstance(configurations, list):
        return products
    for configuration in configurations:
        if not isinstance(configuration, dict):
            continue
        nodes = configuration.get("nodes", [])
        if not isinstance(nodes, list):
            continue
        for node in nodes:
            if not isinstance(node, dict):
                continue
            for match in iter_cpe_matches(node):
                product = cpe_product(match.get("criteria"))
                if product and product not in {"*", "-"}:
                    products.add(product)
    return products


def matches_coverage(cve, products, vulnerability_ids):
    if products is None:
        return True
    if cve["id"].upper() in vulnerability_ids:
        return True
    return bool(products.intersection(affected_products(cve)))


def entry_metadata(cve):
    data = canonical_bytes(cve)
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "lastModified": cve.get("lastModified", ""),
        "products": sorted(affected_products(cve)),
    }


def snapshot_id(index_entries):
    digest = hashlib.sha256()
    for cve_id in sorted(index_entries):
        item = index_entries[cve_id]
        digest.update(cve_id.encode("ascii") + b"\0")
        digest.update(bytes.fromhex(item["sha256"]))
        digest.update(canonical_bytes({
            "lastModified": item["lastModified"],
            "products": item["products"],
        }) + b"\0")
    return digest.hexdigest()


def load_json_object(path, description):
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"invalid {description}: expected an object")
    return value


def validate_index(value):
    if value.get("schema") != 1 or not isinstance(value.get("entries"), dict):
        raise ValueError("invalid NVD entry index")
    entries = value["entries"]
    for cve_id, item in entries.items():
        if not CVE_ID.fullmatch(cve_id) or not isinstance(item, dict):
            raise ValueError("invalid NVD entry index item")
        if not re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", ""))):
            raise ValueError("invalid NVD entry index hash")
        if (not isinstance(item.get("lastModified"), str) or not isinstance(item.get("products"), list)
                or not all(isinstance(product, str) for product in item["products"])
                or item["products"] != sorted(item["products"])):
            raise ValueError("invalid NVD entry index metadata")
    return entries


def load_cache(previous, now):
    manifest = load_json_object(previous / "manifest.json", "cached NVD manifest")
    if manifest.get("schema") != 2 or manifest.get("source") != API_URL:
        raise ValueError("cached NVD manifest is not an API schema 2 manifest")
    synced_through = manifest.get("synced_through")
    if (not isinstance(synced_through, (int, float)) or not math.isfinite(synced_through)
            or synced_through > now + 300 or synced_through <= 0):
        raise ValueError("cached NVD manifest has an invalid sync window")
    for field in ("synced_at", "modified_at", "retrieved_at"):
        if type(manifest.get(field)) is not int or manifest[field] <= 0:
            raise ValueError("cached NVD manifest has an invalid timestamp")
    entries = validate_index(load_json_object(previous / INDEX_FILE, "cached NVD entry index"))
    if manifest.get("count") != len(entries):
        raise ValueError("cached NVD manifest count does not match its index")
    if (not re.fullmatch(r"[0-9a-f]{64}", str(manifest.get("snapshot_id", "")))
            or manifest["snapshot_id"] != snapshot_id(entries)):
        raise ValueError("cached NVD manifest snapshot ID does not match its index")
    coverage_products = manifest.get("coverage_products")
    if coverage_products is not None and (
            not isinstance(coverage_products, list)
            or not all(isinstance(item, str) and item for item in coverage_products)):
        raise ValueError("cached NVD manifest has invalid product coverage")
    coverage_inputs = manifest.get("coverage_input_vulnerabilities", [])
    if (not isinstance(coverage_inputs, list)
            or not all(isinstance(item, str) and CVE_ID.fullmatch(item) for item in coverage_inputs)):
        raise ValueError("cached NVD manifest has invalid input vulnerability coverage")
    return manifest, entries


class ApiClient:
    def __init__(self, api_key=None, delay=None, opener=None, sleeper=time.sleep, monotonic=time.monotonic):
        self.api_key = api_key or os.environ.get("NVD_API_KEY") or None
        self.delay = (API_KEY_DELAY if self.api_key else ANONYMOUS_DELAY) if delay is None else delay
        self.opener = opener or urllib.request.build_opener(NoRedirect()).open
        self.sleeper = sleeper
        self.monotonic = monotonic
        self.last_request = None
        self.requests = 0
        self.retries = 0

    def get(self, params):
        query = urllib.parse.urlencode(params)
        url = API_URL + "?" + query
        headers = {
            "User-Agent": "MSD-Linux-NVD-API/2",
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
        }
        if self.api_key:
            headers["apiKey"] = self.api_key
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if self.last_request is not None:
                wait = self.delay - (self.monotonic() - self.last_request)
                if wait > 0:
                    self.sleeper(wait)
            started = self.monotonic()
            try:
                request = urllib.request.Request(url, headers=headers)
                with self.opener(request, timeout=120) as response:
                    status = getattr(response, "status", 200)
                    if status != 200:
                        raise ValueError(f"NVD API returned HTTP {status}")
                    compressed = getattr(response, "headers", {}).get("Content-Encoding", "").lower() == "gzip"
                    data = response.read(MAX_RESPONSE + 1)
                self.last_request = started
                self.requests += 1
                if len(data) > MAX_RESPONSE:
                    raise ValueError("NVD API response is too large")
                if compressed:
                    data = gzip.GzipFile(fileobj=io.BytesIO(data)).read(MAX_RESPONSE + 1)
                    if len(data) > MAX_RESPONSE:
                        raise ValueError("NVD API response is too large")
                payload = json.loads(data)
                self.validate_page(payload, params)
                return payload
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ConnectionError,
                    IncompleteRead, EOFError,
                    json.JSONDecodeError) as error:
                self.last_request = started
                self.retries += 1
                if attempt == MAX_ATTEMPTS or not self.retryable(error):
                    raise ValueError(f"NVD API request failed after {attempt} attempts: {error}") from error
                retry_after = getattr(getattr(error, "headers", None), "get", lambda _name, _default=None: None)(
                    "Retry-After")
                try:
                    wait = float(retry_after)
                    if not math.isfinite(wait) or wait < 0:
                        raise ValueError("invalid Retry-After")
                    wait = min(300.0, wait)
                except (TypeError, ValueError):
                    wait = min(300.0, 2.0 ** attempt)
                self.sleeper(wait)
        raise AssertionError("unreachable")

    @staticmethod
    def retryable(error):
        if isinstance(error, urllib.error.HTTPError):
            return error.code == 429 or 500 <= error.code < 600
        return isinstance(error, (urllib.error.URLError, TimeoutError, ConnectionError,
                                  IncompleteRead, EOFError, json.JSONDecodeError))

    @staticmethod
    def validate_page(payload, params):
        if not isinstance(payload, dict) or payload.get("format") != "NVD_CVE" or payload.get("version") != "2.0":
            raise ValueError("invalid NVD API response envelope")
        for field in ("resultsPerPage", "startIndex", "totalResults"):
            if type(payload.get(field)) is not int or payload[field] < 0:
                raise ValueError("invalid NVD API pagination metadata")
        requested_start = int(params.get("startIndex", 0))
        requested_size = params.get("resultsPerPage")
        if payload["startIndex"] != requested_start or payload["resultsPerPage"] < 0:
            raise ValueError("NVD API returned an unexpected page")
        if payload["startIndex"] > payload["totalResults"]:
            raise ValueError("NVD API pagination exceeds totalResults")
        vulnerabilities = payload.get("vulnerabilities")
        if not isinstance(vulnerabilities, list):
            raise ValueError("NVD API response has no vulnerabilities list")
        if payload["resultsPerPage"] <= 0 and payload["totalResults"] > 0:
            raise ValueError("NVD API returned a non-positive page size")
        if requested_size is not None:
            limit = int(requested_size)
            expected = min(limit, payload["totalResults"] - requested_start)
            if payload["resultsPerPage"] not in (limit, expected):
                raise ValueError("NVD API returned an unexpected page size")
            if len(vulnerabilities) < expected:
                raise ValueError("NVD API returned a truncated page")
        if len(vulnerabilities) > min(payload["resultsPerPage"], payload["totalResults"] - requested_start):
            raise ValueError("NVD API returned more rows than resultsPerPage")
        if (len(vulnerabilities) < payload["resultsPerPage"]
                and payload["startIndex"] + len(vulnerabilities) < payload["totalResults"]):
            raise ValueError("NVD API returned a truncated page")
        if not vulnerabilities and payload["startIndex"] < payload["totalResults"]:
            raise ValueError("NVD API returned an empty non-final page")
        ids = []
        for row in vulnerabilities:
            cve = row.get("cve") if isinstance(row, dict) else None
            if not isinstance(cve, dict) or not CVE_ID.fullmatch(str(cve.get("id", ""))):
                raise ValueError("NVD API returned an invalid CVE object")
            ids.append(cve["id"])
            if "lastModified" not in cve:
                raise ValueError("NVD API returned a CVE without lastModified")
            parse_nvd_timestamp(cve["lastModified"])
        if len(ids) != len(set(ids)):
            raise ValueError("NVD API returned duplicate CVE IDs in one page")


class MirrorWriter:
    def __init__(self, root):
        self.root = root
        self.written = 0

    def write(self, cve):
        path = entry_path(self.root, cve["id"])
        write_json_atomic(path, cve)
        self.written += 1

    def remove(self, cve_id):
        entry_path(self.root, cve_id).unlink()


def linktree(source, destination):
    for directory, dirnames, filenames in os.walk(source):
        relative = Path(directory).relative_to(source)
        target_directory = destination / relative
        target_directory.mkdir(parents=True, exist_ok=True)
        for dirname in dirnames:
            (target_directory / dirname).mkdir(exist_ok=True)
        for filename in filenames:
            src = Path(directory) / filename
            dst = target_directory / filename
            try:
                os.link(src, dst)
            except FileExistsError:
                raise ValueError(f"hardlink destination already exists: {dst}") from None
            except OSError:
                shutil.copy2(src, dst)


def copy_mirror_structure(previous, stage):
    source_git = previous / "git"
    if source_git.is_dir():
        linktree(source_git, stage / "git")


def collect_page_entries(payload):
    return [row["cve"] for row in payload["vulnerabilities"]]


def has_complete_configurations(cve):
    def valid_node(node):
        if not isinstance(node, dict):
            return False
        matches = node.get("cpeMatch", [])
        children = node.get("children", [])
        return (("cpeMatch" in node or "children" in node)
                and isinstance(matches, list)
                and all(isinstance(match, dict) and cpe_product(match.get("criteria"))
                        for match in matches)
                and isinstance(children, list) and all(valid_node(child) for child in children))

    configurations = cve.get("configurations")
    return isinstance(configurations, list) and all(
        isinstance(config, dict) and isinstance(config.get("nodes"), list)
        and all(valid_node(node) for node in config["nodes"])
        for config in configurations
    )


def update_mirror_entry(writer, entries, cve, products, vulnerability_ids):
    cve_id = cve["id"]
    if cve_id in entries and entries[cve_id]["products"] and not has_complete_configurations(cve):
        return 0
    if matches_coverage(cve, products, vulnerability_ids):
        writer.write(cve)
        entries[cve_id] = entry_metadata(cve)
    elif cve_id in entries:
        writer.remove(cve_id)
        del entries[cve_id]
    else:
        return 0
    return 1


def sync_window(client, writer, entries, start, end,
                  coverage_products=None, coverage_vulnerability_ids=frozenset()):
    updated = 0
    pages = 0
    cursor = start
    while cursor < end:
        chunk_end = min(end, cursor + MAX_RANGE_SECONDS - 1)
        start_index = 0
        total = None
        seen = set()
        while True:
            if pages >= MAX_SYNC_PAGES:
                raise ValueError("NVD API incremental sync exceeded the page safety limit")
            payload = client.get({
                "lastModStartDate": utc_iso(cursor),
                "lastModEndDate": utc_iso(chunk_end),
                "startIndex": start_index,
                "resultsPerPage": API_RESULTS_PER_PAGE,
            })
            rows = collect_page_entries(payload)
            pages += 1
            if total is not None and payload["totalResults"] != total:
                raise ValueError("NVD API incremental total changed during pagination; retry the sync")
            total = payload["totalResults"]
            if pages % 25 == 0:
                print(f"incremental progress: pages={pages} entries={updated}", flush=True)
            for cve in rows:
                if cve["id"] in seen:
                    raise ValueError("NVD API incremental sync repeated a CVE across pages")
                seen.add(cve["id"])
                updated += update_mirror_entry(writer, entries, cve, coverage_products,
                                               coverage_vulnerability_ids)
            if len(rows) < payload["resultsPerPage"] or start_index + len(rows) >= payload["totalResults"]:
                break
            start_index += payload["resultsPerPage"]
        cursor = chunk_end
    return {"updated": updated, "pages": pages}


def bootstrap(client, writer, entries, started, finish,
                coverage_products=None, coverage_vulnerability_ids=frozenset()):
    start_index = 0
    updated = 0
    seen = set()
    total = None
    pages = 0
    while True:
        if pages >= MAX_SYNC_PAGES:
            raise ValueError("NVD API bootstrap exceeded the page safety limit")
        payload = client.get({
            "startIndex": start_index,
            "resultsPerPage": API_RESULTS_PER_PAGE,
        })
        rows = collect_page_entries(payload)
        pages += 1
        if total is not None and payload["totalResults"] < total:
            raise ValueError("NVD API bootstrap total decreased during pagination")
        total = payload["totalResults"]
        for cve in rows:
            if cve["id"] in seen:
                raise ValueError("NVD API bootstrap repeated a CVE across pages")
            seen.add(cve["id"])
            updated += update_mirror_entry(writer, entries, cve, coverage_products,
                                           coverage_vulnerability_ids)
        if pages % 25 == 0:
            print(f"bootstrap progress: pages={pages} entries={updated}", flush=True)
        if len(rows) < payload["resultsPerPage"] or start_index + len(rows) >= payload["totalResults"]:
            break
        start_index += payload["resultsPerPage"]
    if not seen:
        raise ValueError("NVD API bootstrap returned zero CVEs")
    # Close the small gap created by changes during bootstrap. The overlap makes duplicates harmless.
    finish = time.time() if finish is None else finish
    gap = sync_window(client, writer, entries, started - INCREMENTAL_OVERLAP_SECONDS, finish,
                      coverage_products=coverage_products,
                      coverage_vulnerability_ids=coverage_vulnerability_ids)
    return {"updated": updated + gap["updated"], "pages": pages + gap["pages"],
            "bootstrap_updated": updated, "finish": finish}


def publish(stage, output, previous):
    link = output.parent / (stage.name + ".link")
    link.symlink_to(stage.name, target_is_directory=True)
    os.replace(link, output)
    if previous is not None and previous.parent == output.parent and previous.name.startswith("snapshot-"):
        shutil.rmtree(previous)


def refresh(output, now=None, client=None, coverage_products=None, coverage_vulnerability_ids=None,
              reuse_fresh_seconds=0):
    realtime = now is None
    now = time.time() if now is None else now
    output = Path(output).absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and not output.is_symlink():
        raise ValueError("--nvd-path must be a snapshot symlink, not an existing directory")
    previous = output.resolve() if output.exists() else None
    entries = {}
    cached_manifest = None
    coverage_vulnerability_ids = frozenset(coverage_vulnerability_ids or ())
    if coverage_products is not None:
        coverage_products = frozenset(coverage_products)
    compatible = True
    if previous is not None:
        cached_manifest, entries = load_cache(previous, now)
        cached_products = cached_manifest.get("coverage_products")
        compatible = cached_products is None if coverage_products is None else (
            cached_products is None or (
                isinstance(cached_products, list) and coverage_products.issubset(set(cached_products))
            )
        )
        if compatible and coverage_vulnerability_ids:
            compatible = coverage_vulnerability_ids.issubset(entries.keys())
        if not compatible:
            print("cached NVD snapshot does not cover the current SBOM products; bootstrapping", flush=True)
    bootstrap_required = cached_manifest is None or not compatible
    if cached_manifest is not None and compatible and reuse_fresh_seconds > 0:
        retrieved_at = cached_manifest.get("retrieved_at", cached_manifest["synced_through"])
        if type(retrieved_at) in (int, float) and 0 <= now - retrieved_at < reuse_fresh_seconds:
            print(f"reusing fresh NVD snapshot {cached_manifest['snapshot_id']}", flush=True)
            return cached_manifest
    storage_products = coverage_products
    storage_vulnerability_ids = coverage_vulnerability_ids
    if cached_manifest is not None and coverage_products is not None:
        cached_products = cached_manifest.get("coverage_products")
        storage_products = None if cached_products is None else coverage_products.union(cached_products)
        storage_vulnerability_ids = coverage_vulnerability_ids.union(
            cached_manifest.get("coverage_input_vulnerabilities", []))
    client = client or ApiClient()
    stage = Path(tempfile.mkdtemp(prefix="snapshot-", dir=output.parent))
    promoted = False
    started_monotonic = time.monotonic()
    sync_start = now
    try:
        mode = "bootstrap" if bootstrap_required else "incremental"
        if cached_manifest is not None:
            copy_mirror_structure(previous, stage)
        writer = MirrorWriter(stage)
        sync_end = time.time() if realtime else now
        if bootstrap_required:
            window_start = max(0, sync_start - INCREMENTAL_OVERLAP_SECONDS)
            stats = bootstrap(client, writer, entries, sync_start, None if realtime else sync_end,
                                  storage_products, storage_vulnerability_ids)
            synced_through = stats["finish"]
        else:
            start = max(0, float(cached_manifest["synced_through"]) - INCREMENTAL_OVERLAP_SECONDS)
            window_start = start
            end = sync_end
            if end <= start:
                stats = {"updated": 0, "pages": 0}
            else:
                stats = sync_window(client, writer, entries, start, end,
                                    coverage_products=storage_products,
                                    coverage_vulnerability_ids=storage_vulnerability_ids)
            synced_through = end
        count = len(entries)
        if count == 0 and coverage_products is None and not coverage_vulnerability_ids:
            raise ValueError("NVD mirror has zero CVEs")
        index = {"schema": 1, "entries": dict(sorted(entries.items()))}
        snap = snapshot_id(entries)
        finished = time.time() if realtime else now
        manifest = {
            "schema": 2,
            "source": API_URL,
            "snapshot_id": snap,
            "synced_at": int(finished),
            "synced_through": synced_through,
            "modified_at": int(synced_through),
            "retrieved_at": int(now),
            "count": count,
            "mode": mode,
            "updated_count": stats["updated"],
            "pages": stats["pages"],
            "api_requests": client.requests,
            "api_retries": client.retries,
            "api_key_used": bool(client.api_key),
            "request_delay_seconds": client.delay,
            "sync_window": {
                "start": utc_text(window_start),
                "end": utc_text(synced_through),
            },
            "coverage_products": None if storage_products is None else sorted(storage_products),
            "coverage_input_vulnerabilities": sorted(storage_vulnerability_ids),
        }
        write_json_atomic(stage / INDEX_FILE, index)
        write_json_atomic(stage / "manifest.json", manifest)
        link = output.parent / (stage.name + ".link")
        try:
            publish(stage, output, previous)
            promoted = True
        finally:
            link.unlink(missing_ok=True)
        print(
            f"snapshot={snap} count={count} mode={mode} updated={stats['updated']} "
            f"pages={stats['pages']} requests={client.requests} seconds={time.monotonic() - started_monotonic:.3f}",
            flush=True,
        )
        return manifest
    finally:
        if not promoted:
            shutil.rmtree(stage, ignore_errors=True)


def sbom_products_and_vulnerabilities(sbom):
    components = sbom.get("components")
    if not isinstance(components, list):
        raise ValueError("SBOM has no components list")
    products = set()
    for component in components:
        if not isinstance(component, dict) or not component.get("version"):
            continue
        product = cpe_product(component.get("cpe"))
        if product and product not in {"*", "-"}:
            products.add(product)
    vulnerabilities = set()
    for vulnerability in sbom.get("vulnerabilities", []):
        if isinstance(vulnerability, dict) and CVE_ID.fullmatch(str(vulnerability.get("id", ""))):
            vulnerabilities.add(vulnerability["id"].upper())
    return products, vulnerabilities


def coverage_key(products, vulnerability_ids):
    value = {
        "products": sorted(products),
        "input_vulnerabilities": sorted(vulnerability_ids),
    }
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def verify_indexed_entry(root, relpath, expected):
    path = root / relpath
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected["sha256"]:
        raise ValueError(f"indexed NVD entry hash mismatch: {relpath}")
    cve = json.loads(data)
    if entry_path(root, cve["id"]) != path:
        raise ValueError(f"indexed NVD entry path does not match its ID: {relpath}")
    metadata = entry_metadata(cve)
    if metadata["lastModified"] != expected["lastModified"] or metadata["products"] != expected["products"]:
        raise ValueError(f"indexed NVD entry metadata mismatch: {relpath}")
    return path


def filter_mirror(nvd_path, sbom_path, output):
    nvd_path = Path(nvd_path).resolve()
    output = Path(output).absolute()
    output_resolved = output.resolve()
    for candidate in (output, output_resolved):
        if candidate == nvd_path or candidate.is_relative_to(nvd_path) or nvd_path.is_relative_to(candidate):
            raise ValueError("filter output must not overlap the NVD mirror")
    sbom = load_json_object(Path(sbom_path), "SBOM")
    products, vulnerability_ids = sbom_products_and_vulnerabilities(sbom)
    manifest = load_json_object(nvd_path / "manifest.json", "NVD manifest")
    if manifest.get("schema") != 2 or manifest.get("source") != API_URL:
        raise ValueError("NVD manifest is not an API schema 2 manifest")
    covered_products = manifest.get("coverage_products")
    if covered_products is not None:
        if not isinstance(covered_products, list) or not all(isinstance(item, str) for item in covered_products):
            raise ValueError("NVD manifest has invalid product coverage")
        missing_products = sorted(products - set(covered_products))
        if missing_products:
            raise ValueError("NVD mirror lacks product coverage: " + ",".join(missing_products[:10]))
    index = validate_index(load_json_object(nvd_path / INDEX_FILE, "NVD entry index"))
    missing_inputs = sorted(vulnerability_ids - index.keys())
    if missing_inputs:
        raise ValueError("NVD mirror lacks input vulnerability entries: " + ",".join(missing_inputs[:10]))
    selected = []
    for cve_id, item in sorted(index.items()):
        if cve_id in vulnerability_ids or products.intersection(item["products"]):
            selected.append((cve_id, item))
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() or output.is_symlink():
        if output.is_symlink() or output.is_file():
            output.unlink()
        else:
            shutil.rmtree(output)
    stage = Path(tempfile.mkdtemp(prefix=output.name + "-", dir=output.parent))
    try:
        linked = 0
        for cve_id, item in selected:
            source = verify_indexed_entry(nvd_path, entry_path(nvd_path, cve_id).relative_to(nvd_path), item)
            destination = entry_path(stage, cve_id)
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(source, destination)
            except OSError:
                shutil.copy2(source, destination)
            linked += 1
        metadata = {
            "schema": 1,
            "source_nvd_path": str(nvd_path),
            "products": sorted(products),
            "input_vulnerabilities": sorted(vulnerability_ids),
            "selected": linked,
        }
        write_json_atomic(stage / "filter-manifest.json", metadata)
        os.replace(stage, output)
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
    print(f"filtered={len(selected)} products={len(products)} vulnerabilities={len(vulnerability_ids)}", flush=True)
    return len(selected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nvd-path", type=Path)
    parser.add_argument("--github-output", type=Path)
    parser.add_argument("--filter-only", action="store_true")
    parser.add_argument("--sbom", type=Path)
    parser.add_argument("--coverage-sbom", type=Path, action="append")
    parser.add_argument("--filter-output", type=Path)
    parser.add_argument("--print-coverage-key", action="store_true")
    parser.add_argument("--reuse-fresh-seconds", type=float, default=7200)
    args = parser.parse_args()
    try:
        if args.print_coverage_key:
            coverage_paths = args.coverage_sbom or ([args.sbom] if args.sbom is not None else [])
            if not coverage_paths:
                raise ValueError("--print-coverage-key requires --sbom or --coverage-sbom")
            products = set()
            vulnerability_ids = set()
            for coverage_path in coverage_paths:
                path_products, path_vulnerability_ids = sbom_products_and_vulnerabilities(
                    load_json_object(coverage_path, "SBOM"))
                products.update(path_products)
                vulnerability_ids.update(path_vulnerability_ids)
            print(coverage_key(products, vulnerability_ids))
            return 0
        if args.nvd_path is None:
            raise ValueError("--nvd-path is required")
        if args.filter_only:
            if args.sbom is None or args.filter_output is None:
                raise ValueError("--filter-only requires --sbom and --filter-output")
            filter_mirror(args.nvd_path, args.sbom, args.filter_output)
            return 0
        if args.sbom is not None or args.filter_output is not None:
            if args.sbom is None or args.filter_output is None:
                raise ValueError("--sbom and --filter-output must be used together")
        coverage_paths = args.coverage_sbom or ([args.sbom] if args.sbom is not None else [])
        if coverage_paths:
            coverage_products = set()
            coverage_vulnerability_ids = set()
            for coverage_path in coverage_paths:
                products, vulnerability_ids = sbom_products_and_vulnerabilities(
                    load_json_object(coverage_path, "SBOM"))
                coverage_products.update(products)
                coverage_vulnerability_ids.update(vulnerability_ids)
        else:
            coverage_products, coverage_vulnerability_ids = None, frozenset()
        manifest = refresh(args.nvd_path, coverage_products=coverage_products,
                           coverage_vulnerability_ids=coverage_vulnerability_ids,
                           reuse_fresh_seconds=args.reuse_fresh_seconds)
        if args.sbom is not None:
            filter_mirror(args.nvd_path, args.sbom, args.filter_output)
        if args.github_output:
            with args.github_output.open("a") as stream:
                stream.write(f"snapshot={manifest['snapshot_id']}\n")
                stream.write(f"synced-at={manifest['synced_at']}\n")
                stream.write(f"cache-date={datetime.fromtimestamp(manifest['synced_at'], timezone.utc):%Y%m%d}\n")
        return 0
    except (OSError, ValueError, KeyError, TypeError, EOFError, json.JSONDecodeError) as error:
        print(f"fetch-nvd: 監視不能: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
