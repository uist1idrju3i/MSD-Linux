#!/usr/bin/env python3
"""Offline fixtures for the NVD API synchronizer."""

import gzip
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("fetch_nvd", ROOT / ".github/scripts/fetch-nvd.py")
fetch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch)
NOW = 1_800_000_000


def cpe(product):
    return "cpe:2.3:a:vendor:" + product + ":*:*:*:*:*:*:*:*"


def cve(cve_id, product=None, modified="2027-01-02T03:04:05.000Z"):
    value = {
        "id": cve_id,
        "published": "2027-01-01T00:00:00.000Z",
        "lastModified": modified,
        "descriptions": [{"lang": "en", "value": "fixture"}],
    }
    if product:
        value["configurations"] = [{
            "nodes": [{
                "operator": "OR",
                "cpeMatch": [{"vulnerable": True, "criteria": cpe(product)}],
            }],
        }]
    return value


class Response(io.BytesIO):
    status = 200

    def __init__(self, data, headers=None):
        super().__init__(data)
        self.headers = headers or {}


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / "current"
        self.boot_rows = [cve("CVE-1999-0001", "busybox"), cve("CVE-2003-0001")]
        self.delta_rows = []
        self.queries = []
        self.mutate_response = None

    def envelope(self, rows, start_index=0, results_per_page=None, total=None):
        return {
            "format": "NVD_CVE",
            "version": "2.0",
            "resultsPerPage": fetch.API_RESULTS_PER_PAGE if results_per_page is None else results_per_page,
            "startIndex": start_index,
            "totalResults": len(rows) if total is None else total,
            "vulnerabilities": [{"cve": row} for row in rows],
        }

    def api_payload(self, params):
        if self.mutate_response is not None:
            return self.mutate_response(params)
        if "lastModStartDate" in params:
            return self.envelope(self.delta_rows, int(params.get("startIndex", "0")),
                                 results_per_page=len(self.delta_rows))
        return self.envelope(self.boot_rows, int(params.get("startIndex", "0")))

    def open_api(self, request, timeout):
        self.assertEqual(timeout, 120)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)
        params = {key: values[0] for key, values in query.items()}
        self.queries.append(params)
        return Response(json.dumps(self.api_payload(params)).encode())

    def client(self):
        return fetch.ApiClient(api_key=None, delay=0, opener=self.open_api, sleeper=lambda _seconds: None)

    def refresh(self, now=NOW):
        return fetch.refresh(self.output, now=now, client=self.client())

    def test_missing_cache_bootstraps_and_writes_buildroot_layout(self):
        result = self.refresh()
        self.assertEqual(result["mode"], "bootstrap")
        self.assertEqual(result["count"], 2)
        self.assertEqual(len(json.loads((self.output / fetch.INDEX_FILE).read_text())["entries"]), 2)
        entry = json.loads(fetch.entry_path(self.output, "CVE-1999-0001").read_text())
        self.assertEqual(entry["id"], "CVE-1999-0001")
        self.assertTrue(self.output.is_symlink())
        self.assertTrue(any("lastModStartDate" in query for query in self.queries))

    def test_gzip_response_is_decompressed(self):
        payload = self.envelope(self.boot_rows)

        def open_compressed(_request, timeout):
            self.assertEqual(timeout, 120)
            return Response(gzip.compress(json.dumps(payload).encode()), {"Content-Encoding": "gzip"})

        client = fetch.ApiClient(api_key=None, delay=0, opener=open_compressed, sleeper=lambda _seconds: None)
        self.assertEqual(client.get({"cveId": "CVE-1999-0001"})["totalResults"], 2)

    def test_incremental_empty_diff_keeps_content_and_uses_hardlinks(self):
        original = self.refresh()
        first_snapshot = self.output.resolve()
        first_inode = fetch.entry_path(first_snapshot, "CVE-1999-0001").stat().st_ino
        self.queries.clear()
        updated = self.refresh(now=NOW + 3600)
        self.assertEqual(updated["snapshot_id"], original["snapshot_id"])
        self.assertEqual(updated["mode"], "incremental")
        self.assertEqual(updated["synced_at"], NOW + 3600)
        self.assertEqual(updated["updated_count"], 0)
        self.assertTrue(all("lastModStartDate" in query for query in self.queries))
        second_entry = fetch.entry_path(self.output.resolve(), "CVE-1999-0001")
        self.assertEqual(first_inode, second_entry.stat().st_ino)

    def test_incremental_upserts_and_preserves_old_entries(self):
        self.refresh()
        self.delta_rows = [cve("CVE-2003-0002", "openssl")]
        result = self.refresh(now=NOW + 3600)
        self.assertEqual(result["count"], 3)
        self.assertTrue(fetch.entry_path(self.output, "CVE-1999-0001").exists())
        self.assertTrue(fetch.entry_path(self.output, "CVE-2003-0002").exists())

    def test_incremental_sync_preserves_cached_data_when_configurations_are_unknown(self):
        cve_id = "CVE-1999-0001"

        def refresh(now):
            return fetch.refresh(self.output, now=now, client=self.client(),
                                 coverage_products={"busybox"})

        original = refresh(NOW)
        entry = fetch.entry_path(self.output, cve_id)
        previous = entry.read_bytes()
        omitted = cve(cve_id, modified="2027-01-03T00:00:00Z")
        omitted["vulnStatus"] = "Awaiting Analysis"
        for response in (
            omitted,
            dict(omitted, configurations=None),
            dict(omitted, configurations={}),
            dict(omitted, configurations=[{"nodes": [{"cpeMatch": [None]}]}]),
        ):
            with self.subTest(response=response):
                self.delta_rows = [response]
                result = refresh(NOW + 3600)
                self.assertEqual(result["snapshot_id"], original["snapshot_id"])
                self.assertEqual(entry.read_bytes(), previous)
                self.assertEqual(result["updated_count"], 0)

        self.delta_rows = [dict(omitted, configurations=[])]
        self.assertEqual(refresh(NOW + 7200)["count"], 0)
        self.assertFalse(entry.exists())

    def test_paginated_bootstrap_reads_all_pages(self):
        self.boot_rows = [cve("CVE-2003-0001"), cve("CVE-2003-0002"), cve("CVE-2003-0003")]

        def paginated(params):
            if "lastModStartDate" in params:
                return self.envelope([], int(params.get("startIndex", "0")))
            start = int(params.get("startIndex", "0"))
            rows = self.boot_rows[start:start + 2]
            return self.envelope(rows, start, results_per_page=len(rows), total=3)

        self.mutate_response = paginated
        original_page_size = fetch.API_RESULTS_PER_PAGE
        fetch.API_RESULTS_PER_PAGE = 2
        try:
            result = self.refresh()
        finally:
            fetch.API_RESULTS_PER_PAGE = original_page_size
        self.assertEqual(result["count"], 3)
        self.assertTrue(fetch.entry_path(self.output, "CVE-2003-0003").exists())

    def test_incremental_window_splits_at_120_days(self):
        self.refresh()
        self.queries.clear()
        self.refresh(now=NOW + 121 * 86400)
        starts = sorted(query["lastModStartDate"] for query in self.queries if "lastModStartDate" in query)
        self.assertEqual(len(starts), 2)
        self.assertNotEqual(starts[0], starts[1])

    def test_incremental_page_shift_never_promotes_partial_window(self):
        self.refresh()
        before = self.output.resolve()
        first = cve("CVE-2003-0002")
        last = cve("CVE-2003-0004")

        for later, total, error in (
            (last, 2, "total changed"),
            (first, 3, "repeated a CVE across pages"),
        ):
            def shifted(params):
                start = int(params["startIndex"])
                return self.envelope([later] if start else [first], start, 1, total if start else 3)

            self.mutate_response = shifted
            with self.subTest(error=error), patch.object(fetch, "API_RESULTS_PER_PAGE", 1):
                with self.assertRaisesRegex(ValueError, error):
                    self.refresh(now=NOW + 3600)
                self.assertEqual(self.output.resolve(), before)
                self.assertFalse(fetch.entry_path(self.output, first["id"]).exists())

    def test_cache_archive_preserves_relative_snapshot_link(self):
        original = self.refresh()
        archive = Path(self.temp.name) / "cache.tar"
        with tarfile.open(archive, "w") as stream:
            stream.add(self.output, arcname="current")
            stream.add(self.output.resolve(), arcname=self.output.resolve().name)
        restored = Path(self.temp.name) / "restored"
        with tarfile.open(archive) as stream:
            stream.extractall(restored, filter="data")
        result = fetch.refresh(restored / "current", now=NOW + 3600, client=self.client())
        self.assertEqual(result["snapshot_id"], original["snapshot_id"])

    def test_rate_limit_retries_then_succeeds(self):
        attempts = []

        def flaky(request, timeout):
            attempts.append(request.full_url)
            if len(attempts) < 3:
                raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {}, None)
            return self.open_api(request, timeout)

        client = fetch.ApiClient(api_key=None, delay=0, opener=flaky, sleeper=lambda _seconds: None)
        payload = client.get({"cveId": "CVE-1999-0001"})
        self.assertEqual(payload["format"], "NVD_CVE")
        self.assertEqual(len(attempts), 3)
        self.assertEqual(client.retries, 2)

    def test_nvd_timestamps_without_zone_are_utc(self):
        self.assertEqual(fetch.parse_nvd_timestamp("2027-01-02T03:04:05.000"),
                         fetch.parse_nvd_timestamp("2027-01-02T03:04:05.000Z"))

    def test_keyed_request_does_not_follow_redirect(self):
        request = urllib.request.Request(fetch.API_URL, headers={"apiKey": "fixture"})
        with self.assertRaisesRegex(urllib.error.HTTPError, "unexpected NVD API redirect"):
            fetch.NoRedirect().redirect_request(request, None, 302, "", {}, "https://other.invalid/")

    def test_retry_after_invalid_values_use_backoff(self):
        for value in ("-20", "nan", "inf"):
            waits = []

            def flaky(request, timeout):
                if not waits:
                    raise urllib.error.HTTPError(request.full_url, 429, "", {"Retry-After": value}, None)
                return self.open_api(request, timeout)

            client = fetch.ApiClient(delay=0, opener=flaky, sleeper=waits.append)
            client.get({})
            self.assertEqual(waits, [2.0])

    def test_bootstrap_rejects_duplicate_across_pages(self):
        self.mutate_response = lambda params: self.envelope(
            [self.boot_rows[0]], int(params["startIndex"]), results_per_page=1, total=2)
        with patch.object(fetch, "API_RESULTS_PER_PAGE", 1):
            with self.assertRaisesRegex(ValueError, "repeated a CVE across pages"):
                self.refresh()
        self.assertFalse(self.output.exists())

    def test_duplicate_cve_ids_in_one_page_are_rejected(self):
        self.boot_rows = [cve("CVE-2003-0001"), cve("CVE-2003-0001")]
        with self.assertRaisesRegex(ValueError, "duplicate CVE"):
            self.refresh()
        self.assertFalse(self.output.exists())

    def test_short_non_final_page_is_rejected(self):
        rows = [cve("CVE-2003-0001"), cve("CVE-2003-0002"), cve("CVE-2003-0003")]

        def truncated(params):
            if "lastModStartDate" in params:
                return self.envelope([])
            return self.envelope(rows[:1], 0, results_per_page=fetch.API_RESULTS_PER_PAGE, total=3)

        self.mutate_response = truncated
        with self.assertRaisesRegex(ValueError, "truncated page"):
            self.refresh()
        self.assertFalse(self.output.exists())

    def test_unrequested_page_size_is_rejected(self):
        payload = self.envelope(self.boot_rows, results_per_page=1)
        with self.assertRaisesRegex(ValueError, "unexpected page size"):
            fetch.ApiClient.validate_page(payload, {"startIndex": 0, "resultsPerPage": fetch.API_RESULTS_PER_PAGE})

    def test_zero_page_size_with_results_is_rejected(self):
        def invalid(params):
            if "lastModStartDate" in params:
                return self.envelope([])
            return self.envelope([], 0, results_per_page=0, total=1)

        self.mutate_response = invalid
        with self.assertRaisesRegex(ValueError, "non-positive page size"):
            self.refresh()
        self.assertFalse(self.output.exists())

    def test_invalid_page_never_promotes(self):
        self.refresh()
        before = self.output.resolve()

        def invalid(params):
            return self.envelope([], int(params.get("startIndex", "0")) + 1)

        self.mutate_response = invalid
        with self.assertRaisesRegex(ValueError, "unexpected page"):
            self.refresh(now=NOW + 3600)
        self.assertEqual(self.output.resolve(), before)
        self.assertEqual(len(list(self.output.parent.glob("snapshot-*"))), 1)

    def test_invalid_cve_id_never_promotes(self):
        self.delta_rows = [{"id": "../../escape", "lastModified": "2027-01-01T00:00:00Z"}]
        with self.assertRaisesRegex(ValueError, "invalid CVE object"):
            self.refresh()
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.output.parent.glob("snapshot-*")))

    def test_scoped_cache_stores_relevant_products_and_input_vulnerabilities(self):
        self.boot_rows = [
            cve("CVE-1999-0001", "busybox"),
            cve("CVE-2003-0001", "openssl"),
            cve("CVE-2003-0002"),
        ]
        result = fetch.refresh(
            self.output, now=NOW, client=self.client(),
            coverage_products={"busybox"}, coverage_vulnerability_ids={"CVE-2003-0002"},
        )
        self.assertEqual(result["count"], 2)
        self.assertTrue(fetch.entry_path(self.output, "CVE-1999-0001").exists())
        self.assertTrue(fetch.entry_path(self.output, "CVE-2003-0002").exists())
        self.assertFalse(fetch.entry_path(self.output, "CVE-2003-0001").exists())
        self.assertEqual(result["coverage_products"], ["busybox"])

    def test_incremental_sync_evicts_an_entry_that_loses_product_coverage(self):
        def refresh(now):
            return fetch.refresh(self.output, now=now, client=self.client(),
                                 coverage_products={"busybox"},
                                 coverage_vulnerability_ids={"CVE-2003-0001"})

        refresh(NOW)
        self.delta_rows = [cve("CVE-1999-0001", "openssl"), cve("CVE-2003-0001", "openssl")]
        result = refresh(NOW + 3600)
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["updated_count"], 2)
        self.assertFalse(fetch.entry_path(self.output, "CVE-1999-0001").exists())
        self.assertTrue(fetch.entry_path(self.output, "CVE-2003-0001").exists())
        sbom = self.output.parent / "sbom.json"
        sbom.write_text(json.dumps({"components": [{"cpe": cpe("busybox"), "version": "1"}]}))
        self.assertEqual(fetch.filter_mirror(self.output, sbom, self.output.parent / "filtered"), 0)

    def test_new_sbom_product_rebootstraps_scoped_cache(self):
        self.boot_rows = [cve("CVE-1999-0001", "busybox"), cve("CVE-2003-0001", "openssl")]
        fetch.refresh(
            self.output, now=NOW, client=self.client(),
            coverage_products={"busybox"}, coverage_vulnerability_ids=set(),
        )
        result = fetch.refresh(
            self.output, now=NOW + 3600, client=self.client(),
            coverage_products={"busybox", "openssl"}, coverage_vulnerability_ids=set(),
        )
        self.assertEqual(result["mode"], "bootstrap")
        self.assertTrue(fetch.entry_path(self.output, "CVE-1999-0001").exists())
        self.assertTrue(fetch.entry_path(self.output, "CVE-2003-0001").exists())
        self.assertEqual(result["coverage_products"], ["busybox", "openssl"])

    def test_fresh_cache_can_be_reused_without_an_api_request(self):
        first = self.refresh()
        query_count = len(self.queries)
        client = self.client()
        result = fetch.refresh(
            self.output, now=NOW + 60, client=client,
            coverage_products={"busybox"}, coverage_vulnerability_ids=set(),
            reuse_fresh_seconds=7200,
        )
        self.assertEqual(result["snapshot_id"], first["snapshot_id"])
        self.assertEqual(client.requests, 0)
        self.assertEqual(len(self.queries), query_count)

    def test_unscoped_cache_covers_a_scoped_sbom(self):
        self.refresh()
        self.delta_rows = [cve("CVE-2004-0001", "busybox")]
        result = fetch.refresh(
            self.output, now=NOW + 3600, client=self.client(),
            coverage_products={"busybox"}, coverage_vulnerability_ids=set(),
        )
        self.assertEqual(result["mode"], "incremental")
        self.assertIsNone(result["coverage_products"])
        self.assertTrue(fetch.entry_path(self.output, "CVE-2004-0001").exists())

    def test_corrupted_index_is_not_silently_accepted(self):
        self.refresh()
        index_path = self.output / fetch.INDEX_FILE
        index_path.write_text('{"schema":1,"entries":{}}')
        with self.assertRaisesRegex(ValueError, "count does not match"):
            self.refresh(now=NOW + 3600)

    def test_mismatched_snapshot_id_is_not_silently_accepted(self):
        self.refresh()
        manifest_path = self.output / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["snapshot_id"] = "0" * 64
        manifest_path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "snapshot ID does not match"):
            self.refresh(now=NOW + 3600)

    def test_non_finite_sync_window_is_not_silently_accepted(self):
        self.refresh()
        manifest_path = self.output / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["synced_through"] = float("nan")
        manifest_path.write_text(json.dumps(manifest, allow_nan=True))
        with self.assertRaisesRegex(ValueError, "invalid sync window"):
            self.refresh(now=NOW + 3600)

    def test_corrupted_product_index_is_not_silently_accepted(self):
        self.refresh()
        index_path = self.output / fetch.INDEX_FILE
        index = json.loads(index_path.read_text())
        index["entries"]["CVE-1999-0001"]["products"] = []
        index_path.write_text(json.dumps(index))
        with self.assertRaisesRegex(ValueError, "snapshot ID does not match"):
            self.refresh(now=NOW + 3600)

    def test_filter_selects_sbom_product_and_input_vulnerability(self):
        self.boot_rows = [
            cve("CVE-1999-0001", "busybox"),
            cve("CVE-2003-0001", "openssl"),
            cve("CVE-2003-0002"),
        ]
        self.refresh()
        sbom = {
            "components": [{"cpe": cpe("busybox"), "version": "1.36.1"}],
            "vulnerabilities": [{"id": "CVE-2003-0002"}],
        }
        sbom_path = Path(self.temp.name) / "sbom.json"
        sbom_path.write_text(json.dumps(sbom))
        filtered = Path(self.temp.name) / "filtered"
        count = fetch.filter_mirror(self.output, sbom_path, filtered)
        self.assertEqual(count, 2)
        self.assertTrue(fetch.entry_path(filtered, "CVE-1999-0001").exists())
        self.assertTrue(fetch.entry_path(filtered, "CVE-2003-0002").exists())
        self.assertFalse(fetch.entry_path(filtered, "CVE-2003-0001").exists())

    def test_filter_rejects_output_overlapping_the_mirror(self):
        self.refresh()
        sbom_path = Path(self.temp.name) / "sbom.json"
        sbom_path.write_text(json.dumps({"components": []}))
        for output in (self.output, self.output / "filtered"):
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, "must not overlap"):
                fetch.filter_mirror(self.output, sbom_path, output)

    def test_filter_rejects_product_outside_recorded_coverage(self):
        fetch.refresh(self.output, now=NOW, client=self.client(), coverage_products={"busybox"})
        sbom = {"components": [{"cpe": cpe("openssl"), "version": "3.0.0"}]}
        sbom_path = Path(self.temp.name) / "sbom.json"
        sbom_path.write_text(json.dumps(sbom))
        with self.assertRaisesRegex(ValueError, "lacks product coverage"):
            fetch.filter_mirror(self.output, sbom_path, Path(self.temp.name) / "filtered")

    def test_filter_rejects_indexed_entry_hash_mismatch(self):
        self.refresh()
        fetch.entry_path(self.output, "CVE-1999-0001").write_text(json.dumps(cve("CVE-1999-0001", "openssl")))
        sbom = {"components": [{"cpe": cpe("busybox"), "version": "1.36.1"}]}
        sbom_path = Path(self.temp.name) / "sbom.json"
        sbom_path.write_text(json.dumps(sbom))
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            fetch.filter_mirror(self.output, sbom_path, Path(self.temp.name) / "filtered")


if __name__ == "__main__":
    unittest.main()
