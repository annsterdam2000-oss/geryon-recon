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
