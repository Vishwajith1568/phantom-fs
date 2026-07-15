# Ensures the project root is importable so `import phantom` resolves when
# pytest is invoked from anywhere inside the repo.
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
