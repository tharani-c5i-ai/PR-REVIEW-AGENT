"""Shipment export helpers."""
import subprocess


def pack_shipment(name: str) -> None:
    subprocess.run(["tar", "czf", f"{name}.tgz", name], check=True)
