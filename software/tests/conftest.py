import os
import sys

# make `import shuffy` work when pytest runs from the software/ folder or elsewhere
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

