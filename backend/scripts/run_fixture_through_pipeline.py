"""Dev-only tool: uploads a real sample PDF to the running backend, polls
until the job reaches a terminal status, and prints a full evidence report
(fields, confidence, validations, decisions, audit trail). Used for Phase 7
fixture verification -- not part of the app.

Run: venv/Scripts/python.exe scripts/run_fixture_through_pipeline.py <path-to-pdf>
"""
import json
import sys
import time
from pathlib import Path

import httpx

BASE_URL = "http://127.0.0.1:8000"


def main():
    pdf_path = Path(sys.argv[1])
    print(f"=== {pdf_path.name} ===")

    with open(pdf_path, "rb") as f:
        response = httpx.post(f"{BASE_URL}/api/upload", files={"file": (pdf_path.name, f, "application/pdf")})
    response.raise_for_status()
    job_id = response.json()["job_id"]
    print(f"job_id: {job_id}")

    for _ in range(40):
        job = httpx.get(f"{BASE_URL}/api/jobs/{job_id}").json()
        if job["status"] in ("decided", "error"):
            break
        time.sleep(2)
    else:
        print("TIMED OUT waiting for job to reach a terminal status")
        return

    print(f"status: {job['status']}")
    if job["error_message"]:
        print(f"error_message: {job['error_message']}")
        return

    print(f"\ntrust_check: {json.dumps(job['trust_check'], indent=2)}")

    print("\n--- fields ---")
    for f in job["fields"]:
        print(
            f"{f['name']:30s} present={str(f['present']):5s} value={f['value']!r:20s} "
            f"confidence={f['confidence']!s:20s} decision={f['decision']!s:14s} reason={f['reason']}"
        )

    print("\n--- validations ---")
    for v in job["validations"]:
        touched = ",".join(v["fields_touched"]) if v["fields_touched"] else "-"
        print(f"{v['rule_id']:24s} severity={v['severity']:4s} result={v['result']:8s} touched=[{touched}]")
        if v["reason"]:
            print(f"    reason: {v['reason']}")

    print(f"\n(job_id for further inspection: {job_id})")


if __name__ == "__main__":
    main()
