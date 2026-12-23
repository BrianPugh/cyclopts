from pytest import MonkeyPatch

from cyclopts import App, run


def test_run(monkeypatch: MonkeyPatch):
    def main(input: int) -> int:
        return input * 2

    class TestApp(App):
        def __call__(self, tokens=None, **kwargs):
            return super().__call__("2", **kwargs)

    monkeypatch.setitem(run.__globals__, "App", TestApp)

    assert run(main, result_action="return_value") == 4


def test_run_version_describes_caller(monkeypatch: MonkeyPatch):
    """The app is attributed to the module calling ``run``, so ``--version`` reports that package's version."""
    apps = []

    class TestApp(App):
        def __call__(self, tokens=None, **kwargs):
            apps.append(self)

    monkeypatch.setitem(run.__globals__, "App", TestApp)

    # Call from a module other than this one, so that only the immediate caller is correct.
    exec("run(main)", {"__name__": "calling_module", "run": run, "main": lambda: None})

    assert apps[0]._instantiating_module_name == "calling_module"
