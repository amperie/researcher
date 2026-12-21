"""Capability-aware bridge for the optional graph and queue."""
from .sdk import Plugin


class Remote:
    def __init__(self, manifest, prefix="", config=None, context=None):
        self.plugin = Plugin(manifest)
        self.prefix = prefix
        self.config = config or {}
        self.context = context

    def __getattr__(self, name):
        method = self.prefix + name
        if method not in self.plugin.methods:
            raise AttributeError(name)

        def invoke(*args, **kwargs):
            return self.plugin.call(method, args=args, kwargs=kwargs, config=self.config,
                                    context=self.context() if self.context else {})
        return invoke
