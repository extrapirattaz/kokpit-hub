"""The built page's files never import each other in a loop: one evaluated first would read the other's values too early
(vite.config.ts groups the files, which can create such a loop)."""
import re
from graphlib import TopologicalSorter
from pathlib import Path

import pytest

ASSETS = Path(__file__).resolve().parents[2] / "web" / "dist" / "assets"
STATIC = re.compile(r'(?:^|[;}\s])(?:import|export)\s*(?:[\w$*{},\s]*?from\s*)?"\./([^"]+\.js)"')


@pytest.mark.skipif(not ASSETS.is_dir(), reason="the page is not built here")
def test_no_loop_between_the_files_of_the_page():
    graph = {f.name: set(STATIC.findall(f.read_text(encoding="utf-8"))) for f in ASSETS.glob("*.js")}
    assert sum(map(len, graph.values())) > 100      # the imports are still read
    TopologicalSorter(graph).prepare()              # CycleError names the files
