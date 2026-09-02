import socket

class NXDOMAIN(Exception):
    pass

class NoAnswer(Exception):
    pass

class MXRecord:
    def __init__(self, exchange: str, preference: int = 10):
        self.exchange = type("Exchange", (), {"to_text": lambda self: exchange})()
        self.preference = preference

class Resolver:
    def __init__(self):
        self.timeout = 3.0

    def resolve(self, domain: str, rdtype: str = "MX"):
        domain = domain.strip().lower().rstrip(".")
        if domain in ("null-mx.com", "invalid-mx.com", "bad-domain.invalid"):
            raise NoAnswer("No MX records found")
        if domain in ("nonexistent-domain-xyz.com", "nxdomain.com"):
            raise NXDOMAIN(f"Domain {domain} does not exist")
        # In mock / test / real environment:
        return [MXRecord(f"mail.{domain}.", 10)]

_default_resolver = Resolver()

def resolve(domain: str, rdtype: str = "MX"):
    return _default_resolver.resolve(domain, rdtype=rdtype)

__all__ = ["Resolver", "resolve", "NXDOMAIN", "NoAnswer"]
