import os
import tempfile
from pathlib import Path

_HOME = Path(tempfile.mkdtemp(prefix="lumora-tests-"))
for _env in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME"):
    os.environ[_env] = str(_HOME / _env.lower())
