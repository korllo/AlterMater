"""Read back a published release using the TF-X1 0.4.1 download protocol."""
import argparse
import hashlib
import http.client
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


def verify(origin, candidate):
    url = urlsplit(origin)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.path not in ("", "/") or url.query or url.fragment):
        raise ValueError("expected a bare HTTPS origin")
    size, digest = candidate["size"], candidate["sha256"]
    if (type(size) is not int or not 0 < size <= 0x330000 or not re.fullmatch("[0-9a-f]{64}", digest)
            or candidate["url"] != f"/firmware/{digest}.bin"):
        raise ValueError("invalid candidate manifest")
    conn = http.client.HTTPSConnection(url.hostname, url.port, timeout=20)
    headers = {"User-Agent": "ESP32HTTPClient",
               "Accept-Encoding": "identity;q=1,chunked;q=0.1,*;q=0"}

    def fetch(path, status, limit, content_range=None):
        for attempt in range(3):
            try:
                conn.request("GET", path, headers=headers)
                response = conn.getresponse()
                length = int(response.getheader("Content-Length", "-1"))
                if (response.status != status or not 0 < length <= limit
                        or response.getheader("Transfer-Encoding")
                        or response.getheader("Content-Encoding", "identity") != "identity"
                        or response.getheader("Content-Range") != content_range
                        or (content_range and length != limit)):
                    raise ValueError(f"incompatible response to {path}: HTTP {response.status}, length {length}")
                return response.read()
            except (OSError, http.client.HTTPException):
                conn.close()
                if attempt == 2:
                    raise

    try:
        published = json.loads(fetch("/firmware/manifest.json", 200, 4096))
        if any(published.get(k) != candidate[k] for k in ("version", "url", "size", "sha256")):
            raise ValueError("public release differs from the validated candidate")
        result = hashlib.sha256()
        for start in range(0, size, 65536):
            end = min(start + 65536, size) - 1
            result.update(fetch(f"{candidate['url']}?r={start}-{end}", 206, end - start + 1,
                                f"bytes {start}-{end}/{size}"))
        if result.hexdigest() != digest:
            raise ValueError("downloaded image digest differs from the candidate")
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("manifest", type=Path, help="manifest from local prepare_ota.py")
    args = parser.parse_args()
    candidate = json.loads(args.manifest.read_text(encoding="utf-8"))
    verify(args.origin, candidate)
    print(f"Verified {candidate['version']} ({candidate['size']} bytes), SHA-256 {candidate['sha256']}")
