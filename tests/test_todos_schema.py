"""Tests that the schema, the example, and the vocabularies agree.

Cites R-FMT-024 (the schema is checked), R-FMT-025 (the header), R-STATE-053, R-STATE-007, R-TODOS-009.
"""

import unittest
from pathlib import Path

from agent_fleet_lib import closed_lists, file_kinds, machine_tables, yaml_subset
from task_management import cli, models, settings, store, vocabulary

ASSETS = Path(__file__).resolve().parents[1] / "skills" / "task-management" / "assets"


class SchemaTests(unittest.TestCase):
    """The schema file and its example."""

    def test_the_example_is_a_valid_file(self):
        data = yaml_subset.loads((ASSETS / "todos-example.yaml").read_text(encoding="utf-8"))
        store.check_schema(data, "example")
        models.check_tree(data["todos"])

    def test_a_file_that_breaks_the_schema_names_the_failure(self):
        data = yaml_subset.loads((ASSETS / "todos-example.yaml").read_text(encoding="utf-8"))
        data["todos"][0]["priority"] = "huge"
        with self.assertRaises(Exception) as caught:
            store.check_schema(data, "example")
        self.assertEqual(caught.exception.code, "validation_failed")

    def test_the_schema_index_names_the_file_and_the_kind_is_listed(self):
        index = yaml_subset.loads((Path(file_kinds.__file__).resolve().parents[2] / "assets" / "schemas.yaml")
                                  .read_text(encoding="utf-8"))
        self.assertEqual(index["schema_files"]["agent-fleet-todo"], "skills/task-management/assets/todos-schema.yaml")
        self.assertTrue((Path(__file__).resolve().parents[1] / index["schema_files"]["agent-fleet-todo"]).is_file())
        self.assertEqual(store.SCHEMA["properties"]["kind"]["const"], "agent-fleet-todo")
        self.assertEqual(store.SCHEMA["properties"]["schema"]["const"], file_kinds.SCHEMA_VERSIONS["agent-fleet-todo"])

    def test_the_settings_file_has_its_own_kind_and_schema(self):
        path = ASSETS / "todos-settings-schema.yaml"
        schema = yaml_subset.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["kind"]["const"], settings.USER_KIND)
        self.assertEqual(settings.header(), {"schema": 1, "kind": "agent-fleet-todo-settings"})
        self.assertIn(settings.USER_KIND, file_kinds.KINDS)

    def test_every_closed_list_the_schema_names_exists(self):
        text = (ASSETS / "todos-schema.yaml").read_text(encoding="utf-8")
        for name in ("task_priorities", "file_operations", "tracker_types"):
            self.assertIn(f"closed-lists#/{name}", text)
            self.assertIn(name, closed_lists.ALL)

    def test_the_statuses_are_the_machine_states_and_open_is_four_of_them(self):
        self.assertEqual(vocabulary.STATUSES, machine_tables.TASK.states)
        self.assertEqual(len(models.OPEN_STATUSES), 4)
        self.assertEqual(vocabulary.fold_named("status", "In-Progress"), "in_progress")
        self.assertIsNone(vocabulary.fold_named("status", "wibble"))


class ExactFieldsTest(unittest.TestCase):
    """Ids, targets, and assignee names are never corrected to a near match (Q-DYM)."""

    def test_ids_targets_and_assignees_are_exact(self):
        wanted = {"remove": {"task_id"}, "move": {"task_id", "parent"}, "add": {"id", "parent", "assignee"},
                  "update": {"task_id", "new_id", "assignee"}}
        by_name = {command.spec.name: command.spec for command in cli.CLI.commands}
        for name, keys in wanted.items():
            exact = {item.name for item in by_name[name].fields if item.exact}
            self.assertLessEqual(keys, exact, name)
