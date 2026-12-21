from agent.modules import telegram


def test_telegram_does_not_follow_redirects(monkeypatch):
    monkeypatch.setattr(
        telegram,
        "request_public_http",
        lambda *_args, **_kwargs: {
            "status_code": 302,
            "headers": {"location": "http://127.0.0.1/"},
            "body": b"",
            "too_large": False,
        },
    )
    result = telegram.module_telegram("valid_user")
    assert result["exists"] is None
    assert result["error"] == "redirect not followed"


def test_telegram_rejects_invalid_username_before_network_call(monkeypatch):
    monkeypatch.setattr(
        telegram,
        "request_public_http",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("network must not run")),
    )
    result = telegram.module_telegram("https://t.me/user?next=http://127.0.0.1")
    assert "invalid telegram username" in result["error"]
