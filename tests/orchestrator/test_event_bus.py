"""事件总线单测。"""

from __future__ import annotations

from robo_scientist.orchestrator.events import EventBus, EventType


def test_subscribe_and_history() -> None:
    bus = EventBus()
    got: list[str] = []
    unsub = bus.subscribe(lambda e: got.append(e.message))
    bus.emit(EventType.AGENT_MESSAGE, message="hello")
    assert got == ["hello"]
    assert bus.history[0].type == EventType.AGENT_MESSAGE
    unsub()
    bus.emit(EventType.AGENT_MESSAGE, message="second")
    assert got == ["hello"]


def test_phase_transition_sequence() -> None:
    bus = EventBus()
    bus.phase("a", "b")
    bus.phase("b", "c")
    assert bus.phase_sequence() == ["b", "c"]
