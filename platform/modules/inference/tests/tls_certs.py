"""Throwaway self-signed certificates for TLS tests, generated at test time with the `openssl` command.

Nothing is committed. A missing `openssl` is a clear failure, not a skip.
"""
import itertools
import shutil
import subprocess
from pathlib import Path

_counter = itertools.count()


def make_cert(tmp_path: Path, *, dns: tuple[str, ...] = (), ips: tuple[str, ...] = ()) -> tuple[Path, Path]:
    """Return (certfile, keyfile) of a one-day self-signed certificate valid for the given names."""
    openssl = shutil.which("openssl")
    if openssl is None:
        raise RuntimeError("openssl is not available: the TLS tests need the `openssl` command")
    directory = Path(tmp_path) / f"cert-{next(_counter)}"
    directory.mkdir(parents=True, exist_ok=True)
    certfile, keyfile = directory / "cert.pem", directory / "key.pem"
    command = [openssl, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
               "-days", "1", "-subj", "/CN=test", "-keyout", str(keyfile), "-out", str(certfile)]
    alt = [f"DNS:{name}" for name in dns] + [f"IP:{ip}" for ip in ips]
    if alt:
        command += ["-addext", "subjectAltName=" + ",".join(alt)]
    result = subprocess.run(command, capture_output=True, timeout=30, check=False)
    if result.returncode != 0:
        raise RuntimeError("openssl could not generate the test certificate")
    return certfile, keyfile
