import invoicing


def test_invoicing_package_import_exposes_expected_name() -> None:
    assert invoicing.__name__ == "invoicing"
