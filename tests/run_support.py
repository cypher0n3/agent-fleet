"""What one command of a tool printed, and whether a process is gone: shared by the test supports of the skills."""

import time
from pathlib import Path

from agent_fleet_lib import yaml_subset


def gone(pid, seconds=10):
    """Whether the process is gone, or only a zombie, within `seconds`."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            if " Z " in Path(f"/proc/{pid}/stat").read_text(encoding="utf-8"):
                return True
        except (FileNotFoundError, ProcessLookupError):
            return True
        time.sleep(0.05)
    return False


class Run:
    """What one command printed and its exit status."""

    def __init__(self, status, out, err):
        self.status, self.out, self.err = status, out, err

    @property
    def doc(self):
        """The YAML document on standard output."""
        return yaml_subset.loads(self.out)

    @property
    def notes(self):
        """The note records of the document."""
        return self.doc.get("notes", [])

    @property
    def error(self):
        """The error record of the document."""
        return self.doc["error"]
