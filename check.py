import run, unittest
from pathlib import Path

suite = unittest.defaultTestLoader.discover(str(Path(__file__).parent / "tests"))
raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
