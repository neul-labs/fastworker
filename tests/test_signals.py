"""install_signal_handlers falls back when the loop refuses signal handlers."""

from fastworker.utils.signals import install_signal_handlers


def test_fallback_on_windows_like_loop(monkeypatch):
    import signal

    calls = []

    class Loop:
        def add_signal_handler(self, *args):
            raise NotImplementedError

        def call_soon_threadsafe(self, *args):
            calls.append(args)

    monkeypatch.setattr(signal, "signal", lambda sig, fn: calls.append((sig, fn)))
    install_signal_handlers(Loop(), lambda sig: None)
    assert any(isinstance(c[0], signal.Signals) for c in calls)
