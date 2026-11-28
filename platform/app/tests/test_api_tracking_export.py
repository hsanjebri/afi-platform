"""The tracking export route through the real app: access, headers, refusals and no parameters."""
from io import BytesIO

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.access import api_routes
from app.api import app
from modules.identity.contract import ROLES
from modules.identity.testing import signed_in_client
from modules.proc_contracts.tests.helpers import lot
from modules.proc_importers import service
from modules.proc_importers.adapters.http import router as importers_router
from modules.proc_importers.adapters import tracking_xlsx

ROUTE = "/exports/tracking"
ALLOWED = ("procurement_officer", "director_general")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PLANTED = "OBJET-PLANTE-CONFIDENTIEL"


@pytest.mark.parametrize("role", ALLOWED)
def test_allowed_roles_get_the_workbook(monkeypatch, role):
    client, _ = signed_in_client(app, monkeypatch, [role])
    response = client.get(ROUTE)
    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX
    assert response.headers["content-disposition"] == 'attachment; filename="suivi_ao_rassed_2026-11-27.xlsx"'
    assert response.headers["cache-control"] == "no-store"
    wb = openpyxl.load_workbook(BytesIO(response.content))
    assert tracking_xlsx.SHEET in wb.sheetnames


@pytest.mark.parametrize("role", [r for r in ROLES if r not in ALLOWED])
def test_other_roles_are_refused(monkeypatch, role):
    client, _ = signed_in_client(app, monkeypatch, [role])
    response = client.get(ROUTE)
    assert response.status_code == 403
    assert response.json() == {"detail": "Accès refusé pour votre rôle."}
    assert not response.content.startswith(b"PK")


def test_no_session_is_refused():
    client = TestClient(app, base_url="https://testserver")
    assert client.get(ROUTE).status_code == 401


@pytest.mark.parametrize("case", ["empty", "too_many"])
def test_refusals_are_409_without_content(monkeypatch, case):
    lots = [] if case == "empty" else [
        lot(i, "opened", object=PLANTED) for i in range(1, tracking_xlsx.MAX_LOTS + 2)]
    monkeypatch.setattr(service.contracts, "list_tenders", lambda *a, **k: lots)
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    response = client.get(ROUTE)
    assert response.status_code == 409
    assert PLANTED not in response.text
    assert not response.content.startswith(b"PK")


def test_route_takes_no_parameters():
    assert ("GET", ROUTE) in api_routes(app.routes)  # mounted in the real app
    route = next(r for r in importers_router.routes if r.path == ROUTE)
    assert route.dependant.query_params == []
    assert route.dependant.path_params == []
