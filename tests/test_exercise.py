import unittest

from scripts import exercise


class Exercises(unittest.TestCase):
    def test_editor_copies_only_complete_relevant_python(self):
        first = "result = old_fields <= new_fields"
        second = "result = len(old_fields - new_fields)"
        answer = (
            f'Explanation.\n```python ["result"]\n{first}\n```\n'
            f"New request.\n```python\n{second}\n```"
        )
        self.assertEqual(exercise.example(answer, 0), first)
        self.assertEqual(exercise.example(answer, 1), second)
        self.assertEqual(exercise.example(f"```python\r\n{first}\r\n```", 0), first)
        for unusable in (
            first,
            f"```python\n{first}",
            f"```text\n{first}\n```",
            f"```python\n{second}\n```",
            f"```python\n{first}\nrun()\n```",
        ):
            with self.subTest(unusable=unusable):
                self.assertEqual(exercise.example(unusable, 0), "")

    def test_both_forms_and_a_complete_example(self):
        for source in exercise.BASE:
            first = exercise.validate("result = " + source, 0, None)
            for replacement in exercise.COUNT:
                self.assertTrue(exercise.validate("result = " + replacement, 1, first))
        boilerplate = "old_fields = {'name', 'id'}\nnew_fields = {'id','status'}\n"
        before = exercise.validate(
            boilerplate + "result=old_fields <= new_fields\nprint(result)", 0, None
        )
        after = exercise.validate(
            boilerplate
            + "missing = old_fields - new_fields\nresult = len(missing)\nprint(result)",
            1,
            before,
        )
        self.assertNotEqual(before, after)
        self.assertEqual(
            before,
            exercise.validate(
                "missing=old_fields-new_fields\nresult=not missing", 0, None
            ),
        )

    def test_blank_repeat_wrong_or_unrelated_input_is_rejected(self):
        previous = exercise.validate("result=old_fields<=new_fields", 0, None)
        for source in (
            "result = old_fields <= new_fields  # whitespace",
            "result = True",
            "result = 1",
            "result = len(new_fields-old_fields)",
            "result = len(old_fields)",
            "result = len(old_fields-new_fields)\nrun()",
            "new_fields={'name'}\nresult=len(old_fields-new_fields)",
            "result = len(old_fields-new_fields)\nresult = 1",
            "missing = len(old_fields)\nresult = len(missing)",
            "for i in old_fields:\n  pass",
            "result='not closed",
            "()",
            None,
            [],
            {},
            42,
            " ",
            "\0",
            ")" * 2049,
        ):
            with self.subTest(source=str(source)[:40]), self.assertRaises(ValueError):
                exercise.validate(source, 1, previous)
        with self.assertRaises(ValueError):
            exercise.validate("result=len(old_fields-new_fields)", 0, None)
