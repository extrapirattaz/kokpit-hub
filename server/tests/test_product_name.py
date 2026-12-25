"""The product is called Kokpit where people read its name (scripts/product_name.py): a merge brings the old one back."""
import subprocess
import sys
from pathlib import Path


def test_no_text_calls_the_product_by_its_old_name():
    script = Path(__file__).resolve().parents[2] / "scripts" / "product_name.py"
    r = subprocess.run([sys.executable, str(script)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
