"""End-to-end smoke test: drives the running dev server through a full happy-path flow.

Usage: python smoke.py   (dev server must be running on 127.0.0.1:5000)
"""
from __future__ import annotations

import mimetypes
import re
import sys
import urllib.request
import urllib.parse
import uuid
from http.cookiejar import CookieJar
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = "http://127.0.0.1:5000"

cj = CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def get(path: str) -> tuple[int, str, str]:
    r = opener.open(BASE + path)
    return r.status, r.geturl(), r.read().decode("utf-8", errors="replace")


def post_form(path: str, fields: dict[str, str]) -> tuple[int, str, str]:
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(BASE + path, data=data, method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    r = opener.open(req)
    return r.status, r.geturl(), r.read().decode("utf-8", errors="replace")


def post_multipart(path: str, fields: dict[str, str], file_field: str | None, file_path: Path | None) -> tuple[int, str, str]:
    boundary = uuid.uuid4().hex
    body: list[bytes] = []
    for k, v in fields.items():
        body.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    if file_field and file_path:
        content_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        body.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{file_path.name}\"\r\n"
            f"Content-Type: {content_type}\r\n\r\n".encode()
        )
        body.append(file_path.read_bytes())
        body.append(b"\r\n")
    body.append(f"--{boundary}--\r\n".encode())
    payload = b"".join(body)
    req = urllib.request.Request(BASE + path, data=payload, method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    r = opener.open(req)
    return r.status, r.geturl(), r.read().decode("utf-8", errors="replace")


def extract(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text)
    return m.group(1) if m else None


def main() -> int:
    print("== 1. basic GETs ==")
    for path in ("/", "/projects/", "/inventory/", "/orders/"):
        status, final, _ = get(path)
        print(f"  {path:<15} → {status}  (final: {final})")

    print("\n== 2. Create project ==")
    status, final, _ = post_form("/projects/", {"name": "DersReflow_smoke", "notes": "e2e test"})
    project_id = extract(r"/projects/(\d+)", final)
    print(f"  POST /projects/ → {status}  final: {final}  project_id={project_id}")
    assert project_id, "could not parse project id from redirect"

    print("\n== 3. Upload DersReflow .kicad_sch ==")
    sch = Path(r"C:\Users\ander\Documents\KiCAD\Projects\DersReflowController\DersReflowController\DersReflowController.kicad_sch")
    status, final, body = post_multipart(f"/projects/{project_id}/upload",
                                          {"bom_name": "DersReflow_v1"}, "bom_file", sch)
    bom_id = extract(r"/bom/(\d+)", final)
    lines = extract(r"(\d+) lines total", body)
    print(f"  upload → {status}  final: {final}  bom_id={bom_id}  lines_total={lines}")
    assert bom_id, "could not parse bom id"

    print("\n== 4. Upload DK snapshot ==")
    dk = Path(r"C:\Users\ander\Documents\KiCAD\DK_PRODUCTS_96445987.csv")
    status, final, body = post_multipart("/inventory/import",
                                          {"mode": ""}, "dk_file", dk)
    applied = extract(r"(\d+) applied", body)
    print(f"  DK import → {status}  applied={applied}")

    print("\n== 5. Generate order ==")
    status, final, body = post_multipart(f"/orders/generate/bom/{bom_id}", {}, None, None)
    order_id = extract(r"/orders/(\d+)", final)
    print(f"  generate → {status}  final: {final}  order_id={order_id}")

    print("\n== 6. Order detail + CSV export ==")
    status, _, detail = get(f"/orders/{order_id}")
    line_count = detail.count('data-field="quantity"')
    print(f"  GET order detail → {status}  lines_in_table={line_count}")
    status, _, csv = get(f"/orders/{order_id}/export.csv")
    print(f"  GET export.csv  → {status}")
    print("  CSV preview:")
    for line in csv.splitlines()[:4]:
        print("    " + line)

    print("\n== 7. Inline edit sanity (PATCH qty) ==")
    # find a BOMLine id to patch from the BOM page
    _, _, bom_html = get(f"/projects/{project_id}/bom/{bom_id}")
    line_id = extract(r"/bom_line/(\d+)", bom_html)
    if line_id:
        req = urllib.request.Request(BASE + f"/projects/bom_line/{line_id}",
                                      data=b'{"quantity": 99}', method="PATCH")
        req.add_header("Content-Type", "application/json")
        r = opener.open(req)
        print(f"  PATCH /projects/bom_line/{line_id} → {r.status}  {r.read().decode()}")

    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"\nFAILED: {e}", file=sys.stderr)
        raise
