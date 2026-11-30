from app.infra import export


def test_compress_export_is_exposed():
    assert callable(export.compress_export)
