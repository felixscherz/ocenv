"""Typer CLI: a thin layer over the ocenv library functions."""

from __future__ import annotations

import json
import shlex
from dataclasses import dataclass
from pathlib import Path

import typer

from . import doctor, launch, loader, schema
from .doctor import Status
from .loader import ConfigError

app = typer.Typer(
    help="Run layered opencode configs side by side via declarative profiles.",
    no_args_is_help=True,
)


def _get_version() -> str:
    try:
        from importlib.metadata import PackageNotFoundError, version

        return version("ocenv")
    except PackageNotFoundError:
        pass
    try:
        from ._version import __version__

        return __version__
    except ImportError:
        return "unknown"


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"ocenv {_get_version()}")
        raise typer.Exit()


@dataclass
class State:
    profile: str | None
    config_path: Path | None


@app.callback()
def main(
    ctx: typer.Context,
    profile: str | None = typer.Option(
        None, "--profile", "-p", envvar="OCENV_PROFILE", help="Profile to use."
    ),
    config: Path | None = typer.Option(
        None, "--config", help="Path to ocenv.toml (overrides discovery)."
    ),
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the ocenv version and exit.",
    ),
) -> None:
    ctx.obj = State(profile=profile, config_path=config)


def _load(ctx: typer.Context) -> loader.Config:
    try:
        return loader.load_config(ctx.obj.config_path)
    except ConfigError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc


def _require_profile(ctx: typer.Context) -> str:
    profile = ctx.obj.profile
    if not profile:
        typer.secho(
            "no profile selected: pass --profile <name> or set OCENV_PROFILE",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(1)
    return profile


@app.command(
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    help="Set up the isolated env, compose the config, and exec opencode.",
)
def opencode(ctx: typer.Context) -> None:
    config = _load(ctx)
    profile = _require_profile(ctx)
    try:
        launch.launch(config, profile, ctx.args)
    except ConfigError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc


@app.command(
    name="exec",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    help="Set up the isolated env and exec an arbitrary command (after --).",
)
def exec_(ctx: typer.Context) -> None:
    config = _load(ctx)
    profile = _require_profile(ctx)
    try:
        launch.exec_command(config, profile, ctx.args)
    except ConfigError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc


@app.command(help="Print the effective composed config as JSON.")
def show(
    ctx: typer.Context,
    validate: bool = typer.Option(
        False, "--validate", help="Validate against opencode's JSON schema."
    ),
    refresh_schema: bool = typer.Option(
        False, "--refresh-schema", help="Re-fetch the cached opencode schema."
    ),
) -> None:
    config = _load(ctx)
    profile = _require_profile(ctx)
    try:
        composed = launch.compose_profile(config, profile)
    except ConfigError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    typer.echo(json.dumps(composed, indent=2))
    if validate or refresh_schema:
        try:
            errors = schema.validate(composed, refresh=refresh_schema)
        except ConfigError as exc:
            typer.secho(str(exc), fg=typer.colors.RED, err=True)
            raise typer.Exit(1) from exc
        if errors:
            typer.secho(
                f"config does not match opencode's schema ({len(errors)} error(s)):",
                fg=typer.colors.RED,
                err=True,
            )
            for err in errors:
                typer.secho(f"  {err}", fg=typer.colors.RED, err=True)
            raise typer.Exit(1)
        typer.secho("config matches opencode's schema", fg=typer.colors.GREEN, err=True)


@app.command(
    help="Print the resolved environment as shell export lines. Values sourced from "
    "env_file/env_command (secrets) are printed in plaintext unless --redact is given."
)
def env(
    ctx: typer.Context,
    redact: bool = typer.Option(
        False,
        "--redact",
        help="Mask values sourced from env_file/env_command with ***.",
    ),
) -> None:
    config = _load(ctx)
    profile = _require_profile(ctx)
    try:
        plan = launch.prepare(config, profile)
    except ConfigError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    launch.warn_on_clobber(plan)
    # The ocenv-managed delta: composed layer/profile env, with managed vars pinned last.
    delta = launch.managed_delta(plan.user_env, plan.dirs)
    for key, value in sorted(delta.items()):
        if redact and key in plan.secret_keys:
            value = "***"
        typer.echo(f"export {key}={shlex.quote(value)}")
    for var in sorted(launch.SCRUBBED_ENV_VARS):
        if var not in delta:
            typer.echo(f"unset {var}")


_STATUS_STYLE = {
    Status.OK: ("ok  ", typer.colors.GREEN),
    Status.WARN: ("warn", typer.colors.YELLOW),
    Status.ERROR: ("fail", typer.colors.RED),
}


_INIT_TEMPLATE = """\
# ocenv configuration. See https://github.com/felixscherz/opencode-env for details.

# Layers -------------------------------------------------------------------
# A layer's config payload has one source: an inline `.config` table or a `file`
# reference (never both). `env` is independent, so a layer may also be env-only.

[layers.personal-base.config]
model = "anthropic/claude-opus-4-8"

# [layers.company-providers]
# file = "~/workspaces/acme/.opencode/providers.json"

# [layers.company-secrets.env]
# JIRA_URL = "https://jira.acme.example"

# Identities ---------------------------------------------------------------
# An isolated opencode footprint. `root` defaults to a managed path if omitted.

[identities.personal]
# isolate_config = true   # optional: also suppress the shared ~/.config/opencode

# Profiles -----------------------------------------------------------------
# The launchable unit: an identity + ordered layers (later wins) + env + cwd.

[profiles.personal]
identity = "personal"
layers = ["personal-base"]
"""


@app.command(help="Write a starter ocenv.toml (does not overwrite unless --force).")
def init(
    ctx: typer.Context,
    force: bool = typer.Option(
        False, "--force", "-f", help="Overwrite an existing config file."
    ),
) -> None:
    target = ctx.obj.config_path or loader.default_config_path()
    if target.exists() and not force:
        typer.secho(
            f"config already exists: {target} (use --force to overwrite)",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(1)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_INIT_TEMPLATE)
    typer.echo(f"wrote starter config to {target}")


@app.command(
    name="doctor",
    help="Check opencode is installed and referenced paths/auth exist. "
    "Scoped to --profile when set, otherwise checks everything.",
)
def doctor_(
    ctx: typer.Context,
    validate: bool = typer.Option(
        False,
        "--validate",
        help="Also validate each profile's composed config against opencode's "
        "JSON schema (requires the 'validate' extra).",
    ),
    refresh_schema: bool = typer.Option(
        False, "--refresh-schema", help="Re-fetch the cached opencode schema."
    ),
) -> None:
    config = _load(ctx)
    checks = doctor.run(
        config,
        ctx.obj.profile,
        validate=validate or refresh_schema,
        refresh_schema=refresh_schema,
    )
    for check in checks:
        label, color = _STATUS_STYLE[check.status]
        typer.secho(f"[{label}] ", fg=color, nl=False)
        typer.echo(check.message)
    if any(c.status is Status.ERROR for c in checks):
        raise typer.Exit(1)


@app.command(name="list", help="List profiles and identities.")
def list_(ctx: typer.Context) -> None:
    config = _load(ctx)
    typer.echo("Identities:")
    for name in sorted(config.identities):
        typer.echo(f"  {name}")
    typer.echo("Profiles:")
    for name, profile in sorted(config.profiles.items()):
        layers = ", ".join(profile.layers) or "-"
        typer.echo(f"  {name} (identity={profile.identity}, layers=[{layers}])")


if __name__ == "__main__":
    app()
