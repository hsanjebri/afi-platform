import pytest

from modules.admin_console import contract


@pytest.mark.parametrize("name", ["nope", "", "../etc", "PROC_OR"])
def test_detail_rejects_names_outside_the_registry(name):
    with pytest.raises(contract.UnknownModule):
        contract.module_detail(name)


def test_set_level_rejects_names_outside_the_registry():
    with pytest.raises(contract.UnknownModule):
        contract.set_log_level("nope", "DEBUG")
