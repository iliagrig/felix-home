"""Arguments read from a phrase. See docs/architecture/intents.md#arguments."""

from collections.abc import Iterable, Mapping, Sequence
from typing import Final, Protocol, runtime_checkable

from pydantic import JsonValue

from felix_protocol import CommandSpec, JsonSchema


class Parser(Protocol):
    """Reads one kind of value, such as a duration, from a phrase."""

    def read(self, text: str, language: str) -> JsonValue | None:
        """The value as the argument's JSON Schema has it; None if the phrase holds none."""
        ...


PLACEHOLDER: Final = "X"


@runtime_checkable
class Masked(Protocol):
    """A parser whose values the matcher hears as X: else they outweigh the question, and examples
    with «Токио» miss «который час в Лондоне»."""

    def where(self, text: str, language: str) -> Sequence[tuple[int, int]]:
        """Where in `text` the value is said, `text[start:end]`, in order: a part each."""
        ...


@runtime_checkable
class HeardAs(Protocol):
    """A `Masked` parser whose values the matcher hears as one of them, not as X: «сделай свет X»
    would sound like «включи свет в X»."""

    def heard_as(self, language: str) -> str:
        """The value every other one is heard as: «синий» for «красным»."""
        ...


class Arguments:
    """Picks a parser for each argument by its JSON Schema `format`."""

    def __init__(self, parsers: Mapping[str, Parser]) -> None:
        self._parsers = parsers

    def readable(self, spec: CommandSpec) -> bool:
        """Whether a parser reads every argument the command requires."""
        properties = _properties(spec.args_schema)
        return all(self._parser(properties.get(name)) for name in _required(spec.args_schema))

    def masked(self, text: str, languages: Iterable[str]) -> str:
        """`text` as the matcher hears it: what `Masked` parsers find in it, as X or as they're
        `HeardAs`."""
        for parser in self._parsers.values():
            if isinstance(parser, Masked):
                for language in languages:
                    heard = (
                        parser.heard_as(language) if isinstance(parser, HeardAs) else PLACEHOLDER
                    )
                    for start, end in reversed(parser.where(text, language)):
                        text = text[:start] + heard + text[end:]
        return text

    def read(self, text: str, spec: CommandSpec, language: str) -> dict[str, JsonValue] | None:
        """Those found in `text`; None if a required one isn't there, or fewer are than the
        schema's `minProperties`: «сделай X» names no shade."""
        args: dict[str, JsonValue] = {}
        for name, schema in _properties(spec.args_schema).items():
            parser = self._parser(schema)
            if parser and (value := parser.read(text, language)) is not None:
                args[name] = value
        fewest = (spec.args_schema or {}).get("minProperties")
        if isinstance(fewest, int) and len(args) < fewest:
            return None
        return args if set(_required(spec.args_schema)) <= args.keys() else None

    def _parser(self, schema: JsonValue) -> Parser | None:
        """For a plain property, or an optional one: `anyOf` with `null`."""
        if not isinstance(schema, dict):
            return None
        options = schema.get("anyOf")
        for option in options if isinstance(options, list) else [schema]:
            if isinstance(option, dict) and isinstance(format_ := option.get("format"), str):
                return self._parsers.get(format_)
        return None


def _properties(schema: JsonSchema | None) -> dict[str, JsonValue]:
    properties = (schema or {}).get("properties")
    return properties if isinstance(properties, dict) else {}


def _required(schema: JsonSchema | None) -> list[str]:
    required = (schema or {}).get("required")
    return (
        [name for name in required if isinstance(name, str)] if isinstance(required, list) else []
    )
