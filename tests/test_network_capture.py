"""Include the standalone capture package's tests in the repository suite."""
import importlib.util
from pathlib import Path
import sys
import unittest


PACKAGE_TESTS = Path(__file__).resolve().parents[1] / "plugins/network-capture/tests"


def load_tests(loader, standard_tests, pattern):
    suite = unittest.TestSuite()
    for name in ("test_capture_runtime", "test_network_capture_backend"):
        key = "network_capture_package_" + name
        spec = importlib.util.spec_from_file_location(key, PACKAGE_TESTS / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
        suite.addTests(loader.loadTestsFromModule(module))
    return suite
