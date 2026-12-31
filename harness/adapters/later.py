"""Stands where the builder, flags and release parts will be, until phase 4.

Stopping what does not exist works. Starting it is an error, so a mistake
elsewhere cannot pass for a build.
"""


class NotBuiltYet(Exception):
    pass


class Later:
    def cancel(self, key: str) -> None: ...
    def all_off(self) -> None: ...
    def off(self, flag: str) -> None: ...

    def __getattr__(self, name):
        def refuse(*args, **kwargs):
            raise NotBuiltYet(name)
        return refuse
