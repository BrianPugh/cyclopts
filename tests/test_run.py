import sys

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


def test_run_version_describes_caller(monkeypatch: MonkeyPatch, capsys):
    """``--version`` reports the version of the package calling ``run``, not of Cyclopts."""

    def main():
        raise NotImplementedError

    monkeypatch.setattr(sys.modules[__name__], "__version__", "1.2.3", raising=False)
    monkeypatch.setattr(sys, "argv", ["my-script", "--version"])

    run(main, result_action="return_value")
    assert capsys.readouterr().out == "1.2.3\n"
