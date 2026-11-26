"""Download the UCI incident event log into data/raw/.

Source: Amaral, Fantinato & Peres, "Incident management process enriched event log",
UCI Machine Learning Repository, 2018, https://doi.org/10.24432/C57S4H (CC BY 4.0).
"""
import hashlib
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

URL = "https://archive.ics.uci.edu/static/public/498/incident+management+process+enriched+event+log.zip"
SHA256 = "fd184bbfd62329cfe093e99da2ea7071905f2ead91900b448eb2635870821bef"
TARGET = Path(__file__).resolve().parents[1] / "data" / "raw" / "incident_event_log.csv"


def main():
    if TARGET.exists():
        print(f"{TARGET} already exists")
        return 0
    print(f"downloading {URL}")
    with urllib.request.urlopen(URL, timeout=120) as resp:
        archive = zipfile.ZipFile(io.BytesIO(resp.read()))
    data = archive.read("incident_event_log.csv")
    if hashlib.sha256(data).hexdigest() != SHA256:
        print("checksum mismatch - the published file has changed", file=sys.stderr)
        return 1
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_bytes(data)
    print(f"saved {len(data):,} bytes to {TARGET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
