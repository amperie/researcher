import pytest

from core.graph.nodes.methods import _check, _signature


def test_repair_feedback_identifies_invalid_bound_call():
    signatures = dict(map(_signature, ["fit(self, context)", "train(self, rows)"]))
    code = "def fit(self, context):\n    return self.train(context, context)"
    with pytest.raises(ValueError, match=r"expected self\.train\(rows\), got self\.train\(context, context\)"):
        _check(code, "fit", signatures, "")
    _check(code.replace("context, context", "context"), "fit", signatures, "")
