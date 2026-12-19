"""One schema from a role's own settings and every plugin's. See docs/architecture/config.md."""

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model
from pydantic.json_schema import models_json_schema

from felix_sdk import DeviceDriver, Plugin
from felix_sdk.providers import PORTS
from felix_sdk.settings import secret_env

VERSION = 1
CHOSEN = tuple(port for port in PORTS if port is not DeviceDriver)
"""Ports `[providers]` picks one plugin for; every enabled driver runs."""


@dataclass(frozen=True, kw_only=True)
class Config:
    """Which plugins run, with which settings. A role's config adds its own tables."""

    providers: Mapping[str, Sequence[str]]
    """Plugins in order of preference, per port: `embedder`."""
    plugins: Mapping[str, BaseModel | None]
    """Enabled plugins and their settings; None for a plugin without settings."""
    off: Mapping[str, str] = field(default_factory=dict)
    """Enabled plugins that can't run on this machine, and what to do: set a missing key."""


class ConfigError(Exception):
    """Every problem found, one per line, so a user fixes them in one go."""

    def __init__(self, problems: Sequence[str], source: str | None = None) -> None:
        self.problems = tuple(problems)
        prefix = f"{source}: " if source else ""
        super().__init__("\n".join(prefix + problem for problem in problems))


def port_key(port: type) -> str:
    """The port's key in `[providers]`: LanguageDetector → language_detector."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", port.__name__).lower()


def load[S: BaseModel](  # noqa: PLR0913 - the file, its reader, and the reader's own tables
    plugins: Sequence[Plugin],
    data: Mapping[str, Any],
    env: Mapping[str, str],
    *,
    role: str,
    tables: type[S],
    elsewhere: Collection[str] = (),
    context: Mapping[str, object] | None = None,
) -> tuple[S, Config]:
    """Checks the file's `data` against the schema; secrets come from `env`.

    `tables` models the `role`'s own tables, such as `[hub]`; `context` reaches their validators.
    `elsewhere` names the installed plugins another role runs.
    """
    problems: list[str] = []
    data = dict(data)
    version = data.pop("version", VERSION)
    if version != VERSION:
        problems.append(f"version: this {role} reads version {VERSION}, not {version!r}")
    plugin_tables = _table(data.pop("plugins", {}), "plugins", problems)
    provider_table = _table(data.pop("providers", {}), "providers", problems)
    own = _validate(tables, data, "", problems, context=context)
    installed = {plugin.name: plugin for plugin in plugins}
    for name in sorted(plugin_tables.keys() - installed):
        why = f"the {role} doesn't run it" if name in elsewhere else "no such plugin installed"
        problems.append(f"plugins.{name}: {why}")

    settings: dict[str, BaseModel | None] = {}
    off: dict[str, str] = {}
    for plugin in plugins:
        table = _table(plugin_tables.get(plugin.name, {}), f"plugins.{plugin.name}", problems)
        # A driver on two roles would reach the same devices twice: it runs where it's named.
        enabled = table.pop("enabled", plugin.name in plugin_tables or not _is_driver(plugin))
        if enabled is True:
            missing = _missing_keys(plugin, env)
            config = _settings(plugin, table, env, problems)
            if missing:
                off[plugin.name] = f"set {', '.join(missing)} in the environment or .env"
            else:
                settings[plugin.name] = config
        elif enabled is not False:
            problems.append(f"plugins.{plugin.name}.enabled: true or false")

    providers = _providers(provider_table, plugins, settings.keys() | off.keys(), problems)
    if problems or own is None:
        raise ConfigError(problems)
    return own, Config(providers=providers, plugins=settings, off=off)


def json_schema(plugins: Sequence[Plugin], tables: type[BaseModel]) -> dict[str, Any]:
    """The file's schema, for editors: secrets aren't in it, as they can't be in the file."""
    own = {name: _model(name, setting.annotation) for name, setting in tables.model_fields.items()}
    plugin_models = {plugin.name: _file_model(plugin) for plugin in plugins}
    models = [*own.values(), *plugin_models.values()]
    refs, defs = models_json_schema([(model, "validation") for model in models])
    ports = {
        port_key(port): {"type": "array", "items": {"enum": names}}
        for port in CHOSEN
        if (names := [plugin.name for plugin in plugins if port in plugin.providers])
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Felix Home config",
        **_table_schema(
            {
                "version": {"const": VERSION, "default": VERSION},
                **{name: refs[model, "validation"] for name, model in own.items()},
                "providers": _table_schema(ports),
                "plugins": _table_schema(
                    {name: refs[model, "validation"] for name, model in plugin_models.items()}
                ),
            }
        ),
        **defs,
    }


def _model(name: str, annotation: object) -> type[BaseModel]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    raise TypeError(f"table {name!r} must be a pydantic model")


def _table_schema(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "additionalProperties": False}


def _settings(
    plugin: Plugin, table: dict[str, Any], env: Mapping[str, str], problems: list[str]
) -> BaseModel | None:
    where = f"plugins.{plugin.name}"
    model = plugin.config_model
    fields = model.model_fields if model else {}
    problems += [f"{where}.{key}: unknown setting" for key in table if key not in fields]
    values = {key: value for key, value in table.items() if key in fields}
    missing: set[str] = set()
    for name, setting in fields.items():
        if (variable := secret_env(setting)) is None:
            continue
        if name in values:
            problems.append(f"{where}.{name}: secrets go in the environment or .env, as {variable}")
            del values[name]
        if variable in env:
            values[name] = env[variable]
        else:
            missing.add(name)
    if model is None:
        return None
    return _validate(model, values, where, problems, skip=missing)


def _is_driver(plugin: Plugin) -> bool:
    return DeviceDriver in plugin.providers


def _missing_keys(plugin: Plugin, env: Mapping[str, str]) -> list[str]:
    """The environment variables of its secrets that aren't set."""
    fields = plugin.config_model.model_fields if plugin.config_model else {}
    variables = (secret_env(setting) for setting in fields.values())
    return [variable for variable in variables if variable is not None and variable not in env]


def _providers(
    table: dict[str, Any],
    plugins: Sequence[Plugin],
    enabled: Collection[str],
    problems: list[str],
) -> dict[str, tuple[str, ...]]:
    ports = {port_key(port): port for port in CHOSEN}
    order = {}
    for key, names in table.items():
        port = ports.get(key)
        if port is None:
            problems.append(f"providers.{key}: unknown port; known: {', '.join(ports)}")
        elif not (isinstance(names, list) and all(isinstance(name, str) for name in names)):
            problems.append(f"providers.{key}: a list of plugin names")
        else:
            offers = {p.name for p in plugins if p.name in enabled and port in p.providers}
            problems += [
                f"providers.{key}: {name} isn't an enabled plugin providing {port.__name__}"
                for name in names
                if name not in offers
            ]
            order[key] = tuple(names)
    return order


def _validate[M: BaseModel](  # noqa: PLR0913 - the value, where it is, and how to report it
    model: type[M],
    values: object,
    where: str,
    problems: list[str],
    *,
    skip: Collection[str] = (),
    context: Mapping[str, object] | None = None,
) -> M | None:
    try:
        return model.model_validate(values, context=context)
    except ValidationError as error:
        for problem in error.errors():
            if problem["loc"] and problem["loc"][0] in skip:
                continue
            path = ".".join(str(part) for part in (where, *problem["loc"]) if part != "")
            problems.append(f"{path}: {_reason(problem['type'], problem['msg'])}")
        return None


def _reason(kind: str, message: str) -> str:
    if kind == "value_error":
        message = message.removeprefix("Value error, ")
    return {"missing": "required", "extra_forbidden": "unknown setting"}.get(
        kind, message[:1].lower() + message[1:]
    )


def _table(value: object, where: str, problems: list[str]) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    problems.append(f"{where}: a table")
    return {}


def _file_model(plugin: Plugin) -> type[BaseModel]:
    """A plugin's table as the file holds it: its settings without secrets, plus `enabled`."""
    model = plugin.config_model
    fields: dict[str, Any] = {
        name: (setting.annotation, setting)
        for name, setting in (model.model_fields.items() if model else ())
        if secret_env(setting) is None
    }
    enabled = Field(default=True, description="false turns the plugin off")
    return create_model(
        f"{plugin.name}_settings",
        __config__=ConfigDict(extra="forbid"),
        enabled=(bool, enabled),
        **fields,
    )
