from app.core.task_manager import parseReadOnly


def test_parse_read_only_accepts_only_explicit_true():
    assert parseReadOnly(True) is True
    assert parseReadOnly("true") is True
    assert parseReadOnly(" TRUE ") is True
    assert parseReadOnly("1") is True


def test_parse_read_only_rejects_false_like_values():
    assert parseReadOnly(False) is False
    assert parseReadOnly("false") is False
    assert parseReadOnly("0") is False
    assert parseReadOnly(None) is False
    assert parseReadOnly(1) is False
