import json
from pathlib import Path


LABS = Path(__file__).resolve().parents[1]


def code_cell(notebook, marker):
    cells = json.loads(notebook.read_text(encoding="utf-8"))["cells"]
    matches = []
    for cell in cells:
        source = "".join(cell["source"])
        if cell["cell_type"] == "code" and marker in source:
            matches.append(source)
    if len(matches) != 1:
        raise AssertionError(f"{notebook.name} 中有 {len(matches)} 个单元含 {marker}")
    return compile(matches[0], str(notebook), "exec")
