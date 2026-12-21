from agent.modules.ip import module_ip


def test_ip_module_rejects_non_public_and_non_ip_targets():
    assert "public IP" in module_ip("127.0.0.1")["error"]
    assert "IP address" in module_ip("example.org")["error"]
