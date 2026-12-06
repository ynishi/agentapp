"""Entry script of the viewpoint sample app: ``python3 -I python/viewpoint/manage.py <command>``.

Run it from the project root: the state is kept in ``.agentapp/`` under the
current directory. ``-I`` leaves the script's directory off ``sys.path``, so
this puts ``python/`` there itself.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentapp.management import execute_from_command_line  # noqa: E402

if __name__ == "__main__":
    execute_from_command_line(sys.argv, app="viewpoint")
