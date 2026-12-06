"""Registry of investigation task profiles."""

from app.agents.tasks.ask import AskTask
from app.agents.tasks.base import TaskProfile
from app.agents.tasks.debug import DebugTask
from app.agents.tasks.review import ReviewTask
from app.agents.tasks.testgen import TestGenTask

TASKS: dict[str, TaskProfile] = {
    "ask": AskTask(),
    "debug": DebugTask(),
    "review": ReviewTask(),
    "testgen": TestGenTask(),
}
