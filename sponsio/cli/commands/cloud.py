"""``sponsio login`` / ``sponsio pull`` / ``sponsio push`` — the cloud path.

None of these are required to use Sponsio. Enforcement is local and free;
these three exist for the case where a rulebook is shared with a team or
tuned in the console rather than edited in the repo.

``pull`` in particular is a diagnostic, not a step: a guard configured with
``sponsio://project`` checks out on its own at construction. Running it by
hand is for seeing what the SDK would get.
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from sponsio.cli.app import cli


def _client(url: str | None = None, api_key: str | None = None):
    from sponsio.cloud.client import CloudClient

    return CloudClient(url=url, api_key=api_key)


@cli.command()
@click.option(
    "--key", "key", help="API key. Omitted means read it from stdin or prompt."
)
@click.option(
    "--url", "url", help="API base URL (default: $SPONSIO_API_URL, then the saved one)"
)
def login(key: str | None, url: str | None) -> None:
    """Save an API key after checking that it works."""
    from sponsio.cloud.client import NO_ADDRESS, CloudError, write_api_key

    if not key:
        # Piping (`pbpaste | sponsio login`) beats an echoing prompt for a
        # credential; fall back to a hidden prompt when there is a terminal.
        if not sys.stdin.isatty():
            key = sys.stdin.read().strip()
        else:
            key = click.prompt("API key", hide_input=True).strip()
    if not key:
        raise click.ClickException("no key given")

    client = _client(url=url, api_key=key)
    if not client.url:
        raise click.ClickException(NO_ADDRESS)
    try:
        identity = client.whoami()
    except CloudError as exc:
        # Never save a key we could not verify: a saved-but-broken key turns
        # into a confusing failure inside an agent run days later.
        raise click.ClickException(f"key not accepted by {client.url}: {exc}") from exc

    path = write_api_key(key, url=client.url)
    tenant = (identity.get("tenant") or {}).get("name") or "unknown"
    click.echo(f"logged in to {client.url} as {tenant}")
    click.echo(f"key saved to {path} (0600)")
    projects = identity.get("projects") or []
    if projects:
        click.echo("projects: " + ", ".join(projects))


@cli.command()
@click.argument("project", required=False)
@click.option(
    "--agent", "agent", help="Pull one agent's book instead of the whole project"
)
@click.option("--version", "version", type=int, help="Pin a version (requires --agent)")
@click.option(
    "-o", "--output", "output", type=click.Path(), help="Write here instead of stdout"
)
@click.option(
    "--public-key",
    "public_key",
    help="Refuse to write unless the book is signed by this key "
    "(the daemon's signing.public_key)",
)
@click.option("--url", "url", help="API base URL")
def pull(
    project: str | None,
    agent: str | None,
    version: int | None,
    output: str | None,
    public_key: str | None,
    url: str | None,
) -> None:
    """Download a project's rulebook as loadable yaml.

    A guard with ``config="sponsio://<project>"`` does this itself at
    construction. Use this to inspect what it would get.

    With ``-o FILE``, a published book the cloud signed also gets
    ``FILE.sig``, which a daemon with ``signing:`` in daemon.yaml needs
    before it runs the file. An unsigned pull removes a stale
    ``FILE.sig`` rather than leave one that no longer matches.
    """
    from sponsio.cloud.client import CloudError

    client = _client(url=url)
    if not client.configured:
        raise click.ClickException(
            "no API key: set SPONSIO_API_KEY or run `sponsio login`"
        )
    if version is not None and agent is None:
        raise click.ClickException("--version needs --agent: versions are per agent")

    try:
        pulled = client.pull_rulebook(
            project or "default", agent=agent, version=version
        )
    except CloudError as exc:
        raise click.ClickException(str(exc)) from exc

    # Say which head this is, the way a ``sponsio://`` checkout does. A book
    # that has never been published hands out its draft, and writing that
    # into the file a guard loads without a word hides the review step
    # (push uploads, a human publishes) at exactly the point it
    # matters. On stdout the notice goes to stderr so `pull > sponsio.yaml`
    # still yields loadable yaml.
    channel = getattr(pulled, "channel", None)
    head = (
        " · DRAFT (nothing published yet; publish it to pin what pull returns)"
        if channel == "draft"
        else (f" · {channel}" if channel and channel != "published" else "")
    )
    body = pulled.body if pulled.body is not None else pulled.yaml_text.encode()
    if public_key:
        _require_signed(pulled, body, public_key)
    if output:
        sig_path = Path(output + ".sig")
        try:
            # The bytes as served: a signature covers exactly these. Each
            # file is replaced whole, so a reader never sees half of one.
            # A bucket pulled for the first time has no directory yet.
            Path(output).parent.mkdir(parents=True, exist_ok=True)
            _replace(Path(output), body)
            if pulled.signature:
                _replace(sig_path, (pulled.signature + "\n").encode("ascii"))
                signed = (
                    f" · signed ({pulled.signing_key or '?'}), wrote {sig_path.name}"
                )
            else:
                sig_path.unlink(missing_ok=True)
                signed = " · not signed"
        except OSError as exc:
            raise click.ClickException(f"could not write {output}: {exc}") from exc
        click.echo(f"wrote {output} · {pulled.versions or '?'}{head}{signed}")
    else:
        if head:
            click.echo(f"# {pulled.versions or '?'}{head}", err=True)
        click.echo(pulled.yaml_text, nl=False)


def _replace(path: Path, data: bytes) -> None:
    import os
    import tempfile

    fd, tmp = tempfile.mkstemp(dir=path.parent or ".", prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _require_signed(pulled, body: bytes, public_key: str) -> None:
    """Refuse a pull that a daemon pinned to ``public_key`` would hold."""
    import tempfile

    from sponsio.daemon.signing import verify_file

    if not pulled.signature:
        raise click.ClickException(
            "the cloud did not sign this book (only published books are signed, "
            "and only when the account has signing configured)"
        )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "rules.yaml"
        Path(str(path) + ".sig").write_text(pulled.signature, encoding="ascii")
        problem = verify_file(path, public_key, content=body)
    if problem is not None:
        raise click.ClickException(f"signature check failed: {problem}")


@cli.command(name="signing-key")
@click.option("--url", "url", help="API base URL")
def signing_key(url: str | None) -> None:
    """Print the account's fleet signing key as daemon.yaml takes it.

    Published books pulled from the cloud are signed with this key. Pin
    it under ``signing:`` in daemon.yaml and the daemon runs only rule
    files that carry its signature.
    """
    from sponsio.cloud.client import CloudError

    client = _client(url=url)
    if not client.configured:
        raise click.ClickException(
            "no API key: set SPONSIO_API_KEY or run `sponsio login`"
        )
    try:
        info = client.signing_key()
    except CloudError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"# key {info.get('key_id')} (version {info.get('version')})")
    click.echo(info.get("daemon_yaml", "").rstrip("\n"))


@cli.command()
@click.argument("config_path", type=click.Path(exists=True))
@click.option("--project", "project", help="Project to publish into (created if new)")
@click.option("--url", "url", help="API base URL")
def push(config_path: str, project: str | None, url: str | None) -> None:
    """Upload a local sponsio.yaml as the next version of each agent's book.

    The version is a draft: it is not published and does not arm until a
    human publishes it in the console. An agent that could publish its own
    enforcement rules is one nobody can be held responsible for.
    """
    from sponsio.cloud.client import CloudError

    client = _client(url=url)
    if not client.configured:
        raise click.ClickException(
            "no API key: set SPONSIO_API_KEY or run `sponsio login`"
        )

    try:
        result = client.push_rulebook(
            project or "default", Path(config_path).read_text()
        )
    except CloudError as exc:
        raise click.ClickException(str(exc)) from exc

    click.echo(f"pushed to project '{result.get('project')}'")
    agents = result.get("agents") or {}
    for name, book in agents.items():
        # Say plainly when nothing moved. An agent that re-pushes on every
        # start would otherwise look like it keeps changing the book.
        state = "unchanged" if book.get("unchanged") else "new version"
        click.echo(
            f"  {name}: v{book.get('version')} · {book.get('rules')} rules · {state}"
        )
    # A push that says only "new version" reads as shipped. It is not: the
    # version sits unarmed until a human publishes it, and nothing else in
    # the CLI ever says so.
    if any(not book.get("unchanged") for book in agents.values()):
        click.echo("draft. publish it in the console to arm it")


@cli.command()
@click.option("--url", "url", help="API base URL")
def projects(url: str | None) -> None:
    """List the projects this key can reach.

    Without this, ``pull``'s default of ``default`` is undiscoverable: the
    only way to learn a project name was to already know it.
    """
    from sponsio.cloud.client import CloudError

    client = _client(url=url)
    if not client.configured:
        raise click.ClickException(
            "no API key: set SPONSIO_API_KEY or run `sponsio login`"
        )

    try:
        identity = client.whoami()
    except CloudError as exc:
        raise click.ClickException(str(exc)) from exc

    names = identity.get("projects") or []
    if not names:
        click.echo(
            "no projects yet. `sponsio push sponsio.yaml --project <name>` creates one"
        )
        return
    for name in names:
        click.echo(name)
    agents = identity.get("agents_with_rulebooks") or []
    if agents:
        # The field is agents_with_rulebook*s*, and a book with nothing but
        # drafts is in it. Calling that "published" claims a human reviewed
        # rules nobody has looked at; `sponsio pull --agent <name>` is what
        # says which head an agent actually has.
        click.echo("\nagents with a rulebook: " + ", ".join(agents))
