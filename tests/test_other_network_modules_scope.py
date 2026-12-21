from agent.modules.domain_admin_scan import module_domain_admin_scan
from agent.modules.ssh_check import module_ssh_check


def test_domain_admin_scan_rejects_private_ip_targets():
    result = module_domain_admin_scan("127.0.0.1")
    assert "public IP" in result["error"]


def test_ssh_check_rejects_private_targets_before_connecting():
    result = module_ssh_check("127.0.0.1")
    assert result["status"] == "error"
    assert "public IP" in result["error"]
