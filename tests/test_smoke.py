def test_app_imports_without_recognizer():
    import app.main  # noqa: F401  must not require torch/card_recognizer
