"""Orçamento por fonte. Fora da coleta, o transporte mantém a política original."""
import time
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    pages: int = 2
    products: int = 500
    requests: int = 20
    interval: float = 0.5
    seconds: int = 90

    def errors(self):
        return [f"COLLECT_{name.upper()} fora do intervalo" for name, low, high in (
            ("pages", 1, 20), ("products", 1, 10000), ("requests", 1, 100),
            ("interval", 0, 60), ("seconds", 1, 600)) if not low <= getattr(self, name) <= high]


active = ContextVar("collection_budget", default=None)


class Exhausted(TimeoutError):
    pass


class Budget:
    def __init__(self, policy, clock=time.monotonic, sleep=time.sleep):
        self.policy = policy
        self.clock = clock
        self.sleep = sleep
        self.end = clock() + policy.seconds
        self.requests = 0
        self.keys = set()
        self.resume = 0
        self.truncated = False

    def check(self):
        if self.clock() >= self.end:
            raise Exhausted()

    def request(self):
        if self.requests >= self.policy.requests:
            raise Exhausted()
        delay = max(self.policy.interval if self.requests else 0, self.resume - self.clock())
        if self.clock() + delay >= self.end:
            raise Exhausted()
        if delay:
            self.sleep(delay)
        self.check()
        self.requests += 1

    def accept(self, key):
        if self.clock() >= self.end or (key not in self.keys and len(self.keys) >= self.policy.products):
            self.truncated = True
            return False
        self.keys.add(key)
        return True
