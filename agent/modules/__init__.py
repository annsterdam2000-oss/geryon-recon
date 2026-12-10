# agent/modules/__init__.py
from .email import module_email
from .email_reg import module_email_reg
from .domain import module_domain
from .domain_admin_scan import module_domain_admin_scan
from .ssh_check import module_ssh_check
from .http_check import module_http_check
from .ip import module_ip
from .phone import module_phone
from .person import module_person
from .telegram import module_telegram
from .geo import module_geo
from .exif import module_exif


MODULE_FUNCS = {
    "email": module_email,
    "email_reg": module_email_reg,
    "domain": module_domain,
    "domain_admin_scan": module_domain_admin_scan,
    "ssh_check": module_ssh_check,
    "http_check": module_http_check,
    "ip": module_ip,
    "phone": module_phone,
    "person": module_person,
    "telegram": module_telegram,
    "geo": module_geo,
    "exif": module_exif,
}
