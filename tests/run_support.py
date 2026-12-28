"""What one command of a tool printed: shared by the test supports of the skills."""

from agent_fleet_lib import yaml_subset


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
