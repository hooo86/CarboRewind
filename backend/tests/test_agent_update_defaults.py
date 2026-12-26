"""Agent updates are automatic unless turned off."""

from carborewind_api.agent_update import UpdateSettings


def test_automatic_by_default() -> None:
    assert UpdateSettings.from_json(None).auto is True
    assert UpdateSettings().auto is True
    assert UpdateSettings.from_json({"auto": False}).auto is False
