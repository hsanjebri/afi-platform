"""Every launch path imports this package before any `modules.<m>` module: contract tracing is installed here,
so each `contract.py` is wrapped the moment it finishes loading and no other module binds an unwrapped name."""
from kernel.telemetry import install_contract_tracing

install_contract_tracing()
