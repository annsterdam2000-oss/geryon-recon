from subprocess import CompletedProcess

from agent.modules import email_reg


def test_holehe_finder_uses_cross_platform_path_lookup(monkeypatch):
    monkeypatch.setattr(email_reg.shutil, "which", lambda _name: "/usr/bin/holehe")
    assert email_reg._find_holehe() == "/usr/bin/holehe"


def test_email_registration_rejects_oversized_input_before_running_cli(monkeypatch):
    monkeypatch.setattr(
        email_reg,
        "_find_holehe",
        lambda: (_ for _ in ()).throw(AssertionError("CLI lookup must not run")),
    )
    result = email_reg.module_email_reg("a" * 250 + "@example.org")
    assert result == {"error": "invalid email syntax"}


def test_holehe_output_parser_preserves_registered_not_registered_and_limited(monkeypatch):
    monkeypatch.setattr(email_reg, "_find_holehe", lambda: "/usr/bin/holehe")
    monkeypatch.setattr(
        email_reg.subprocess,
        "run",
        lambda *_args, **_kwargs: CompletedProcess(
            args=["holehe"],
            returncode=0,
            stdout="[+] github.com\n[-] example.net\n[x] rate.example\n3 websites checked",
            stderr="",
        ),
    )
    result = email_reg.module_email_reg("person@example.org")
    assert result["registered"] == ["github.com"]
    assert result["not_registered"] == ["example.net"]
    assert result["rate_limited"] == ["rate.example"]
    assert result["total_checked"] == 3
