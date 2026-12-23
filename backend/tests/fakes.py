"""Test doubles. The implementations live in ``backend.infrastructure.in_memory``
so the app can run locally without importing from the tests package."""
from backend.infrastructure.in_memory import (  # noqa: F401
    FakeBlobStorage,
    FakeDatabase,
    FakeEventPublisher,
    FakeTaskQueue,
)
