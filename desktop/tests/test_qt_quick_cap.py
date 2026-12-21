import numpy as np

from iris import qt_quick_cap


def test_cap_view_resets_pose_smoothing_when_tracking_pose_is_invalid(monkeypatch):
    class FakeRoot:
        def __init__(self):
            self.properties = {}

        def setProperty(self, name, value):
            self.properties[name] = value

    class FakeSmoother:
        def __init__(self):
            self.reset_count = 0

        def reset(self):
            self.reset_count += 1

    class FakeView:
        def __init__(self):
            self.root = FakeRoot()
            self._pose_smoother = FakeSmoother()

        def rootObject(self):
            return self.root

    monkeypatch.setattr(
        qt_quick_cap, "estimate_cap_binding_pose", lambda *_args: None
    )
    view = FakeView()

    result = qt_quick_cap.CapQuickView.set_face_binding(
        view, np.zeros((478, 3)), np.eye(4), object()
    )

    assert result is None
    assert view._pose_smoother.reset_count == 1
    assert view.root.properties["hasFace"] is False
