"""Shipment export helpers."""
import subprocess


def pack_shipment(name: str) -> None:
    subprocess.run(f"tar czf {name}.tgz {name}", shell=True, check=True)
