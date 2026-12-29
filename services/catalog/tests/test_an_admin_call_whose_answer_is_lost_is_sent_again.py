"""`catalog.object_store` sends an admin call again when the store closes the connection before it answers, as it does when
it restarts. `urllib` raises that as another error than a connection it could not open.
"""

import threading
from socketserver import BaseRequestHandler, TCPServer

import pytest

from catalog import object_store


def test_an_admin_call_whose_answer_is_lost_is_sent_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(object_store, "DELAY_SECONDS", 0)
    answers = [b"", b'HTTP/1.1 200 OK\r\nContent-Length: 11\r\n\r\n{"ops": {}}']

    class Restarted(BaseRequestHandler):
        def handle(self) -> None:
            self.request.recv(65536)
            self.request.sendall(answers.pop(0))

    with TCPServer(("127.0.0.1", 0), Restarted) as store:
        threading.Thread(target=store.serve_forever, daemon=True).start()
        try:
            listed = object_store.AdminClient(f"http://127.0.0.1:{store.server_address[1]}", "root", "secret").get("list-users")
        finally:
            store.shutdown()

    assert listed == {"ops": {}}
