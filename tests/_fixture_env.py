"""Temporary, child-visible environment changes for integration tests."""
from contextlib import contextmanager
import os


@contextmanager
def fixture_env(values):
    # patch.dict clears and rewrites *every* key on exit. On Windows this
    # drops inherited empty values (notably GIT_CONFIG_VALUE_n) for children.
    previous = {key: os.environ.get(key) for key in values}
    try:
        os.environ.update(values)
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
