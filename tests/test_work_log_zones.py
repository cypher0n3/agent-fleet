"""Tests for time zones, their codes, and the table made from CLDR (R-WORKLOG-007)."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from agent_fleet_lib.errors import FleetError
from work_log_lib import cldr, zones

TYPES = """<key name="tz">
<type name="usnyc" alias="America/New_York US/Eastern"/>
<type name="inccu" alias="Asia/Calcutta Asia/Kolkata" iana="Asia/Kolkata"/>
<type name="gone" deprecated="true"/>
</key>"""


class ZoneTest(unittest.TestCase):
    """Zones, their codes, and the table made from CLDR."""

    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def put(self, name: str, text: str) -> Path:
        """Write a file and return its path."""
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_shipped_table(self) -> None:
        table = zones.ZoneTable.load()
        self.assertEqual((table.code("US/Eastern"), table.main_name("usnyc")), ("usnyc", "America/New_York"))
        self.assertEqual((table.main_name("inccu"), table.main_name("nowhere")), ("Asia/Kolkata", None))
        self.assertEqual((table.spelled("america/new_york"), table.spelled("Mars/Base")),
                         ("America/New_York", "Mars/Base"))
        with self.assertRaises(FleetError) as caught:
            table.code("Mars/Base")
        self.assertEqual(caught.exception.code, "timezone_unknown")

    def test_table_with_an_unusable_code(self) -> None:
        with self.assertRaises(FleetError) as caught:
            zones.ZoneTable.load(self.put("table.yaml", "zones:\n  Mars/Base: Mars-1\ncanonical: {}\n"))
        self.assertEqual(caught.exception.code, "zone_code_invalid")

    def test_zone_names(self) -> None:
        self.assertEqual(zones.load_zone("Asia/Tokyo").key, "Asia/Tokyo")
        for name in ("Mars/Base", "../x"):
            with self.subTest(name=name), self.assertRaises(FleetError):
                zones.load_zone(name)

    def test_host_zone(self) -> None:
        link = self.folder / "localtime"
        link.symlink_to("/usr/share/zoneinfo/Asia/Tokyo")
        self.assertEqual(zones.host_zone({"TZ": ":Europe/Paris"}, link), "Europe/Paris")
        for env in ({}, {"TZ": "EST5EDT4"}):
            with self.subTest(env=env):
                self.assertEqual(zones.host_zone(env, link), "Asia/Tokyo")
        self.assertIsNone(zones.host_zone({}, self.folder / "none"))

    def test_table_from_cldr(self) -> None:
        text = f'<ldmlBCP47><cldrVersion version="50"/>{TYPES}</ldmlBCP47>'
        self.assertEqual(cldr.read_table(self.put("timezone.xml", text)), {"cldr_version": "50", "zones": {
            "America/New_York": "usnyc", "US/Eastern": "usnyc", "Asia/Kolkata": "inccu", "Asia/Calcutta": "inccu"},
            "canonical": {"usnyc": "America/New_York", "inccu": "Asia/Kolkata"}})

    def test_version_from_the_dtd(self) -> None:
        path = self.put("bcp47/timezone.xml", f'<!DOCTYPE ldmlBCP47 SYSTEM "../dtd/l.dtd">\n{TYPES}')
        with self.assertRaises(FleetError):
            cldr.read_table(path)
        self.put("dtd/l.dtd", '<!ATTLIST version cldrVersion CDATA #FIXED "49" >')
        self.assertEqual(cldr.read_table(path)["cldr_version"], "49")
        with self.assertRaises(FleetError):
            cldr.read_table(self.put("bcp47/plain.xml", TYPES))

    def test_unusable_cldr_files(self) -> None:
        for text in ("<key/>", '<type name="A-1" alias="Mars/Base"/>', '<type alias="Mars/Base"/>',
                     '<type name="a" alias="Mars/Base"/><type name="b" alias="Mars/Base"/>'):
            with self.subTest(text=text), self.assertRaises(FleetError):
                cldr.read_table(self.put("timezone.xml", text))


if __name__ == "__main__":
    unittest.main()
