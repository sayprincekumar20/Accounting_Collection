"""Tiny in-memory stand-in for the Redis commands the engine uses (tests only)."""
import time


class FakeRedis:
    def __init__(self):
        self.d, self.exp, self.lists = {}, {}, {}

    def _alive(self, k):
        if k in self.exp and self.exp[k] < time.time():
            self.d.pop(k, None)
            self.exp.pop(k, None)
        return k in self.d

    def set(self, k, v, nx=False, ex=None):
        if nx and self._alive(k):
            return None
        self.d[k] = v
        if ex:
            self.exp[k] = time.time() + ex
        return True

    def get(self, k):
        return self.d.get(k) if self._alive(k) else None

    def delete(self, *ks):
        for k in ks:
            self.d.pop(k, None)
            self.exp.pop(k, None)

    def expire(self, k, s):
        if self._alive(k):
            self.exp[k] = time.time() + s
        return True

    def llen(self, k):
        return len(self.lists.get(k, []))
