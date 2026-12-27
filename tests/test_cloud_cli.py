"""``sponsio login`` / ``pull`` / ``push``.

These commands are the only place a user types a credential, so the tests
care most about the failure shapes: a key that does not work must never be
saved, and a command that needs a key must say which key it needs.
"""

from __future__ import annotations

import pytest
from click.testing import CliRunner

from sponsio.cli import cli
from sponsio.cloud.client import CloudError, PulledRulebook

YAML = "version: '1'\nagents:\n  quant:\n    contracts: []\n"


class FakeClient:
    def __init__(
        self, *, configured=True, identity=None, pulled=None, pushed=None, error=None
    ):
        self.url = "http://test"
        self.configured = configured
        self._identity = identity or {
            "tenant": {"name": "Acme"},
            "projects": ["default"],
        }
        self._pulled = pulled or PulledRulebook(YAML, versions="quant@v3")
        self._pushed = pushed or {
            "project": "default",
            "agents": {"quant": {"version": 3, "rules": 9, "unchanged": False}},
        }
        self._error = error
        self.calls: list[tuple] = []

    def whoami(self):
        self.calls.append(("whoami",))
        if self._error:
            raise self._error
        return self._identity

    def pull_rulebook(self, project, *, agent=None, version=None):
        self.calls.append(("pull", project, agent, version))
        if self._error:
            raise self._error
        return self._pulled

    def push_rulebook(self, project, text):
        self.calls.append(("push", project, len(text)))
        if self._error:
            raise self._error
        return self._pushed


@pytest.fixture
def runner():
    return CliRunner()


@pytest.fixture
def patched(monkeypatch):
    """Install a fake client and capture any credential write."""
    holder: dict = {}

    def install(**kwargs):
        client = FakeClient(**kwargs)
        holder["client"] = client
        monkeypatch.setattr("sponsio.cli.commands.cloud._client", lambda **_: client)
        return client

    written: dict = {}

    def fake_write(key, url=None, path=None):
        written["key"] = key
        return "/tmp/creds"

    monkeypatch.setattr("sponsio.cloud.client.write_api_key", fake_write)
    holder["written"] = written
    holder["install"] = install
    return holder


# -- login -----------------------------------------------------------------


def test_login_saves_a_key_that_verifies(runner, patched):
    patched["install"]()
    result = runner.invoke(cli, ["login", "--key", "sk_sp_v1_good"])

    assert result.exit_code == 0, result.output
    assert "logged in" in result.output and "Acme" in result.output
    assert patched["written"]["key"] == "sk_sp_v1_good"


def test_login_never_saves_a_rejected_key(runner, patched):
    """A saved-but-broken key becomes a confusing failure inside an agent
    run days later. Fail while the user is still looking at the terminal."""
    patched["install"](error=CloudError("key rejected", status=401))
    result = runner.invoke(cli, ["login", "--key", "sk_sp_v1_bad"])

    assert result.exit_code != 0
    assert "not accepted" in result.output
    assert "key" not in patched["written"]


def test_login_reads_a_piped_key(runner, patched):
    patched["install"]()
    result = runner.invoke(cli, ["login"], input="sk_sp_v1_piped\n")

    assert result.exit_code == 0, result.output
    assert patched["written"]["key"] == "sk_sp_v1_piped"


# -- pull ------------------------------------------------------------------


def test_pull_writes_to_stdout(runner, patched):
    patched["install"]()
    result = runner.invoke(cli, ["pull", "alpha"])

    assert result.exit_code == 0, result.output
    assert "agents:" in result.output


def test_pull_writes_to_a_file(runner, patched, tmp_path):
    patched["install"]()
    out = tmp_path / "sponsio.yaml"
    result = runner.invoke(cli, ["pull", "alpha", "-o", str(out)])

    assert result.exit_code == 0, result.output
    assert out.read_text() == YAML
    assert "quant@v3" in result.output


def test_pull_into_a_bucket_that_does_not_exist_yet(runner, patched, tmp_path):
    patched["install"]()
    out = tmp_path / "plugins" / "_host_claude_code" / "sponsio.yaml"
    result = runner.invoke(cli, ["pull", "alpha", "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert out.exists()


def test_pull_without_a_key_says_which_key(runner, patched):
    patched["install"](configured=False)
    result = runner.invoke(cli, ["pull", "alpha"])

    assert result.exit_code != 0
    assert "SPONSIO_API_KEY" in result.output and "sponsio login" in result.output


def test_pull_version_requires_agent(runner, patched):
    """Versions are per agent; a project-wide version would be a fiction."""
    patched["install"]()
    result = runner.invoke(cli, ["pull", "alpha", "--version", "3"])

    assert result.exit_code != 0
    assert "--version needs --agent" in result.output


def test_pull_passes_agent_and_version_through(runner, patched):
    client = patched["install"]()
    runner.invoke(cli, ["pull", "alpha", "--agent", "quant", "--version", "3"])

    assert client.calls[-1] == ("pull", "alpha", "quant", 3)


def test_pull_says_when_it_handed_out_a_draft(runner, patched, tmp_path):
    """A book nobody published still pulls, as its draft. Writing that into
    the file a guard loads without a word makes the review step invisible at
    the point it matters."""
    patched["install"](pulled=PulledRulebook(YAML, versions="1", channel="draft"))
    out = tmp_path / "sponsio.yaml"

    result = runner.invoke(cli, ["pull", "alpha", "-o", str(out)])

    assert result.exit_code == 0, result.output
    assert "DRAFT" in result.output


def test_pull_is_quiet_about_the_published_head(runner, patched, tmp_path):
    patched["install"](pulled=PulledRulebook(YAML, versions="3", channel="published"))
    out = tmp_path / "sponsio.yaml"

    result = runner.invoke(cli, ["pull", "alpha", "-o", str(out)])

    assert "DRAFT" not in result.output and "published" not in result.output


def test_pull_keeps_stdout_loadable(runner, patched):
    """``sponsio pull > sponsio.yaml`` must yield yaml. The draft notice goes
    to stderr or it corrupts the file it was meant to warn about."""
    patched["install"](pulled=PulledRulebook(YAML, versions="1", channel="draft"))
    try:
        split = CliRunner(mix_stderr=False)  # click < 8.2
    except TypeError:
        split = CliRunner()  # 8.2 dropped the flag and splits by default
    result = split.invoke(cli, ["pull", "alpha"])

    assert result.exit_code == 0, result.stderr
    assert result.stdout == YAML
    assert "DRAFT" in result.stderr


# -- push ------------------------------------------------------------------


def test_push_reports_each_agents_version(runner, patched, tmp_path):
    patched["install"]()
    config = tmp_path / "sponsio.yaml"
    config.write_text(YAML)

    result = runner.invoke(cli, ["push", str(config)])

    assert result.exit_code == 0, result.output
    assert "quant: v3" in result.output and "new version" in result.output


def test_push_says_plainly_when_nothing_moved(runner, patched, tmp_path):
    """Agents re-push on every start; without this the book looks like it
    keeps changing."""
    patched["install"](
        pushed={
            "project": "default",
            "agents": {"quant": {"version": 3, "rules": 9, "unchanged": True}},
        }
    )
    config = tmp_path / "sponsio.yaml"
    config.write_text(YAML)

    result = runner.invoke(cli, ["push", str(config)])

    assert "unchanged" in result.output
    # Nothing was uploaded, so there is no draft awaiting a human.
    assert "draft" not in result.output


def test_push_says_the_new_version_is_a_draft(runner, patched, tmp_path):
    """A bare "new version" reads as shipped. It is not: it sits unarmed
    until a human publishes it, and nothing else in the CLI says so."""
    patched["install"]()
    config = tmp_path / "sponsio.yaml"
    config.write_text(YAML)

    result = runner.invoke(cli, ["push", str(config)])

    assert "draft" in result.output and "publish" in result.output


def test_push_without_a_key_is_refused(runner, patched, tmp_path):
    patched["install"](configured=False)
    config = tmp_path / "sponsio.yaml"
    config.write_text(YAML)

    result = runner.invoke(cli, ["push", str(config)])

    assert result.exit_code != 0
    assert "sponsio login" in result.output


# -- signed books ----------------------------------------------------------


def _signed(body: bytes):
    """A pull the cloud signed, and the public key a daemon would pin."""
    import base64

    ed25519 = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
    from cryptography.hazmat.primitives import serialization

    private = ed25519.Ed25519PrivateKey.generate()
    public = base64.b64encode(
        private.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
    ).decode()
    pulled = PulledRulebook(
        body.decode(),
        versions="3",
        channel="published",
        body=body,
        signature=base64.b64encode(private.sign(body)).decode(),
        signing_key="k1",
    )
    return pulled, public


# Not ASCII on purpose: the signature covers the bytes served, so the file
# must be written from them and not re-encoded from text.
SIGNED_BODY = "version: '1'\nagents:\n  quant:\n    contracts: []  # — v3\n".encode()


def test_pull_writes_the_signature_a_daemon_checks(runner, patched, tmp_path):
    from sponsio.daemon.signing import verify_file

    pulled, public = _signed(SIGNED_BODY)
    patched["install"](pulled=pulled)
    out = tmp_path / "sponsio.yaml"

    result = runner.invoke(cli, ["pull", "alpha", "-o", str(out)])

    assert result.exit_code == 0, result.output
    assert out.read_bytes() == SIGNED_BODY
    assert verify_file(out, public) is None
    assert "signed (k1)" in result.output


def test_an_unsigned_pull_removes_a_stale_signature(runner, patched, tmp_path):
    """A .sig left from an earlier pull no longer matches; leaving it would
    only make the daemon's refusal harder to read."""
    patched["install"](pulled=PulledRulebook(YAML, versions="1", channel="draft"))
    out = tmp_path / "sponsio.yaml"
    (tmp_path / "sponsio.yaml.sig").write_text("stale\n")

    result = runner.invoke(cli, ["pull", "alpha", "-o", str(out)])

    assert result.exit_code == 0, result.output
    assert not (tmp_path / "sponsio.yaml.sig").exists()
    assert "not signed" in result.output


def test_pull_with_a_public_key_refuses_another_signer(runner, patched, tmp_path):
    pulled, _ = _signed(SIGNED_BODY)
    _, other = _signed(SIGNED_BODY)
    patched["install"](pulled=pulled)
    out = tmp_path / "sponsio.yaml"

    result = runner.invoke(
        cli, ["pull", "alpha", "-o", str(out), "--public-key", other]
    )

    assert result.exit_code != 0
    assert "signature check failed" in result.output
    assert not out.exists()


def test_pull_with_a_public_key_refuses_an_unsigned_book(runner, patched, tmp_path):
    _, public = _signed(SIGNED_BODY)
    patched["install"](pulled=PulledRulebook(YAML, versions="1", channel="draft"))
    out = tmp_path / "sponsio.yaml"

    result = runner.invoke(
        cli, ["pull", "alpha", "-o", str(out), "--public-key", public]
    )

    assert result.exit_code != 0
    assert "did not sign" in result.output
    assert not out.exists()


def test_pull_with_the_right_key_writes(runner, patched, tmp_path):
    pulled, public = _signed(SIGNED_BODY)
    patched["install"](pulled=pulled)
    out = tmp_path / "sponsio.yaml"

    result = runner.invoke(
        cli, ["pull", "alpha", "-o", str(out), "--public-key", public]
    )

    assert result.exit_code == 0, result.output
    assert (tmp_path / "sponsio.yaml.sig").exists()


def test_signing_key_prints_what_daemon_yaml_takes(runner, patched):
    client = patched["install"]()
    client.signing_key = lambda: {
        "key_id": "k1",
        "version": 2,
        "public_key": "AAAA",
        "daemon_yaml": 'signing:\n  public_key: "AAAA"\n  buckets: ["*"]\n',
    }

    result = runner.invoke(cli, ["signing-key"])

    assert result.exit_code == 0, result.output
    assert 'public_key: "AAAA"' in result.output
    assert "version 2" in result.output


def test_a_failed_signature_write_is_an_error_not_a_traceback(
    runner, patched, tmp_path, monkeypatch
):
    pulled, _ = _signed(SIGNED_BODY)
    patched["install"](pulled=pulled)
    out = tmp_path / "sponsio.yaml"
    import sponsio.cli.commands.cloud as cloud_cmd

    real = cloud_cmd._replace

    def flaky(path, data):
        if str(path).endswith(".sig"):
            raise OSError("disk full")
        return real(path, data)

    monkeypatch.setattr(cloud_cmd, "_replace", flaky)
    result = runner.invoke(cli, ["pull", "alpha", "-o", str(out)])
    assert result.exit_code != 0
    assert "could not write" in result.output


def test_a_key_is_not_sent_to_an_address_nobody_named(runner, monkeypatch):
    """There is no built-in address: login, a pull and doctor say so, and no
    request is made."""
    import urllib.request

    from sponsio.cloud.client import CloudClient, credentials_path
    from sponsio.doctor import check_cloud

    monkeypatch.setenv("SPONSIO_API_KEY", "sk-test-not-a-key")

    def refuse(*_args, **_kwargs):
        raise AssertionError("a request was made")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)

    assert CloudClient().url == ""
    with pytest.raises(CloudError, match="no API address"):
        CloudClient().whoami()

    result = runner.invoke(cli, ["login", "--key", "sk-test-not-a-key"])
    assert result.exit_code != 0 and "no API address" in result.output
    assert not credentials_path().exists()

    result = runner.invoke(cli, ["pull"])
    assert result.exit_code != 0 and "no API address" in result.output

    check = check_cloud()
    assert check.status == "warn" and "no API address" in check.detail
