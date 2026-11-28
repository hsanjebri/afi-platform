"""ocr implementation: stub until the pipeline is built."""
from kernel.health import ModuleHealth, stub_health
from modules.ocr.contract import SCHEMA, OcrResult, ScanRequest


def read_scan(request: ScanRequest) -> OcrResult:
    raise NotImplementedError("ocr.read_scan is planned, not built yet")


def health() -> ModuleHealth:
    return stub_health("ocr", SCHEMA, ["read_scan"])
