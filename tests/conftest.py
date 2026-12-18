import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Pescheng numbering of the desktop app / CLI goes to a temporary folder in tests
import tempfile
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="pescheng-test-")
