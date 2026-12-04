"""plain: a wire DTO as JSON values."""

import unittest
from dataclasses import dataclass, field
from types import MappingProxyType

from agentapp.domain.plain import WIRE, plain


@dataclass(frozen=True)
class Move:
    subject: str
    from_state: str | None = field(metadata={WIRE: "from"})
    to_state: str = field(metadata={WIRE: "to"})


@dataclass(frozen=True)
class Tagged:
    name: str
    kind: str = field(default="tagged", init=False)


@dataclass(frozen=True)
class Outer:
    moves: tuple[Move, ...]
    tags: list[Tagged]
    extra: dict[str, object]


class PlainTest(unittest.TestCase):
    def test_a_field_is_written_under_its_metadata_key_else_its_name(self) -> None:
        self.assertEqual(
            plain(Move("P-1", None, "draft")), {"subject": "P-1", "from": None, "to": "draft"}
        )

    def test_an_init_false_tag_is_written_and_cannot_be_passed(self) -> None:
        self.assertEqual(plain(Tagged("a")), {"name": "a", "kind": "tagged"})
        with self.assertRaises(TypeError):
            Tagged("a", "other")  # type: ignore[call-arg]

    def test_tuples_become_lists_and_nested_values_are_made_plain(self) -> None:
        value = Outer(
            (Move("P-1", "a", "b"),), [Tagged("t")], {"inner": (Tagged("u"), 1), "n": None}
        )
        self.assertEqual(plain(value), {
            "moves": [{"subject": "P-1", "from": "a", "to": "b"}],
            "tags": [{"name": "t", "kind": "tagged"}],
            "extra": {"inner": [{"name": "u", "kind": "tagged"}, 1], "n": None},
        })

    def test_a_dict_is_copied_and_scalars_are_kept(self) -> None:
        given = {"a": [1, 2.5, True, None, "x"]}
        result = plain(given)
        self.assertEqual(result, given)
        self.assertIsNot(result, given)
        self.assertIsNot(result["a"], given["a"])

    def test_only_a_dict_is_handled_of_the_mappings(self) -> None:
        proxy = MappingProxyType({"a": (1,)})
        self.assertIs(plain(proxy), proxy)

    def test_a_dataclass_type_is_not_a_dto(self) -> None:
        self.assertIs(plain(Move), Move)


if __name__ == "__main__":
    unittest.main()
