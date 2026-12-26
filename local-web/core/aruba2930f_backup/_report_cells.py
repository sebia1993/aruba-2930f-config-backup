"""Load the shared helper from this source tree or this portable distribution."""

import sys
from importlib.util import find_spec
from pathlib import Path

_core = Path(__file__).resolve().parents[1]
_web = _core.parent
# The build script is deliberately excluded from distributions. Never search
# above an extracted application, even if its packaged helper has gone missing.
if not (_web / "runtime").exists() and (_web / "tools" / "build_release.py").is_file():
    _root = _web.parent / "shared" / "src"
    sys.path.insert(0, str(_root))
else:
    _root = _core

for _module, _filename in (
    ("aruba2930f_shared", "__init__.py"),
    ("aruba2930f_shared.excel", "excel.py"),
):
    _expected = _root / "aruba2930f_shared" / _filename
    if not _expected.is_file() or _expected.resolve() != _expected:
        raise ImportError(f"Missing or indirect local web package file: {_filename}")
    _spec = find_spec(_module)
    if not _spec or not _spec.origin or Path(_spec.origin).resolve() != _expected:
        raise ImportError(f"Unexpected local web package origin: {_module}")


from aruba2930f_shared.excel import neutralize_excel_text as neutralize_excel_text  # noqa: E402
