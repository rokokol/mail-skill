"""A call that hears nothing has to know which silence it met.

A service that takes the connection and writes nothing looks the same from here whether it
is working through a folder of messages, has lost its mail server, or has stopped
answering at all. The client asks, and each answer has its own way out: more patience, a
wait for the server, or a restart. Every call here is bounded by the test, so a check that
hangs never stands in for one that fails.
"""

import socket
import threading

import pytest

import agentsock
import mail
from mail_agentd import client


def silent_service(path):
    """A socket that accepts one connection and answers nothing on it."""
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    listener.listen(4)
    accepted = []

    def accept():
        try:
            connection, _ = listener.accept()
        except OSError:
            return
        accepted.append(connection)

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    return listener, accepted


def scripted_service(path, answers):
    """A socket that answers its connections in order: a line each, or None for silence."""
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    listener.listen(4)
    accepted = []

    def serve():
        for answer in answers:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            accepted.append(connection)
            if answer is not None:
                connection.sendall(answer)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return listener, accepted


def within(seconds, call):
    """Answer with what `call` answered, or fail saying it never came back."""
    box = {"value": None, "failed": None}

    def run():
        try:
            box["value"] = call()
        except BaseException as failure:  # the caller decides what one means
            box["failed"] = failure

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        raise AssertionError(
            f"the call had no deadline of its own: nothing came back in {seconds}s"
        )
    if box["failed"] is not None:
        raise box["failed"]
    return box["value"]


PING_IMAP_UP = b'{"ok": true, "action": "ping", "result": {"imap": true}}\n'
PING_IMAP_DOWN = b'{"ok": true, "action": "ping", "result": {"imap": false}}\n'


# The deadline lives in agentsock, which this skill shares with another one, so the call
# that passes one is the only call that gets one
def test_the_deadline_reaches_a_call_that_names_it(tmp_path):
    path = str(tmp_path / "socket")
    listener, accepted = silent_service(path)
    try:
        with pytest.raises(TimeoutError):
            within(5, lambda: agentsock.ask(path, {"action": "permissions"}, deadline=0.2))
    finally:
        for connection in accepted:
            connection.close()
        listener.close()


def test_an_action_that_waits_for_the_server_is_given_longer(monkeypatch):
    monkeypatch.delenv("MAIL_TIMEOUT", raising=False)
    assert mail.patience("media") > mail.patience("permissions")
    assert mail.patience("permissions") == mail.DEFAULT_PATIENCE
    monkeypatch.setenv("MAIL_TIMEOUT", "7")
    assert mail.patience("media") == 7, "the caller's own ceiling was overruled"


def test_the_patience_reaches_the_call(monkeypatch):
    seen = []

    def ask(socket, request, deadline=None):
        seen.append((request["action"], deadline))
        return {"ok": True, "result": []}

    monkeypatch.delenv("MAIL_TIMEOUT", raising=False)
    monkeypatch.setattr(mail, "ask", ask)
    assert mail.main(["media", "--mailbox", "work", "--uid", "1"]) == 0
    assert mail.main(["permissions"]) == 0
    assert seen == [("media", mail.PATIENCE["media"]), ("permissions", mail.DEFAULT_PATIENCE)]


# A long action is not a stuck service, and the client asks before it accuses one
def test_a_long_action_is_not_reported_as_a_stuck_service(tmp_path, monkeypatch, capsys):
    path = str(tmp_path / "socket")
    listener, accepted = scripted_service(path, [None, PING_IMAP_UP])
    monkeypatch.setenv("MAIL_TIMEOUT", "0.2")
    try:
        status = within(
            5, lambda: mail.main(["read", "--mailbox", "work", "--socket", path])
        )
    finally:
        for connection in accepted:
            connection.close()
        listener.close()
    printed = capsys.readouterr().err
    assert status == 3
    assert "still working" in printed
    assert "MAIL_TIMEOUT" in printed
    assert "systemctl restart" not in printed


def test_a_server_that_is_down_is_not_reported_as_a_stuck_service(
    tmp_path, monkeypatch, capsys
):
    path = str(tmp_path / "socket")
    listener, accepted = scripted_service(path, [None, PING_IMAP_DOWN])
    monkeypatch.setenv("MAIL_TIMEOUT", "0.2")
    try:
        status = within(
            5, lambda: mail.main(["read", "--mailbox", "work", "--socket", path])
        )
    finally:
        for connection in accepted:
            connection.close()
        listener.close()
    printed = capsys.readouterr().err
    assert status == 3
    assert "mail server is not answering" in printed
    assert "systemctl restart" not in printed


def test_a_service_that_answers_nothing_is_named_for_a_restart(
    tmp_path, monkeypatch, capsys
):
    path = str(tmp_path / "socket")
    listener, accepted = silent_service(path)
    monkeypatch.setenv("MAIL_TIMEOUT", "0.2")
    try:
        status = within(
            5, lambda: mail.main(["read", "--mailbox", "work", "--socket", path])
        )
    finally:
        for connection in accepted:
            connection.close()
        listener.close()
    printed = capsys.readouterr().err
    assert status == 3
    assert "mail-agent.service" in printed
    # The command has to be one the caller can run: polkit refuses a plain restart for
    # the account that reads the socket
    assert "sudo systemctl restart mail-agent.service" in printed


def test_a_send_is_not_repeated_blindly(tmp_path, monkeypatch, capsys):
    path = str(tmp_path / "socket")
    listener, accepted = scripted_service(path, [None, PING_IMAP_UP])
    monkeypatch.setenv("MAIL_TIMEOUT", "0.2")
    try:
        within(
            5,
            lambda: mail.main(
                [
                    "send",
                    "--mailbox",
                    "work",
                    "--to",
                    "boss@corp.com",
                    "--subject",
                    "Report",
                    "--text",
                    "done",
                    "--socket",
                    path,
                ]
            ),
        )
    finally:
        for connection in accepted:
            connection.close()
        listener.close()
    assert "may have landed" in capsys.readouterr().err


def test_an_unreachable_socket_is_still_a_different_answer(tmp_path, capsys):
    status = mail.main(["permissions", "--socket", str(tmp_path / "nothing")])
    assert status == 2
    assert "systemctl restart" not in capsys.readouterr().err


# The service side of the question: a NOOP on the session an action would use
def test_a_ping_says_whether_the_server_answers(world):
    world.mailbox("work", "work@example.org")
    world.grant("work", "allow boss@corp.com: read\n")
    answer = world.ask(action="ping")
    assert answer["ok"] is True, answer
    assert answer["result"] == {"imap": True}
    asked = [call[0] for call in world.servers["work"].calls]
    assert "noop" in asked, asked


def test_a_ping_says_when_the_server_does_not_answer(world):
    def refuse(host, port):
        raise TimeoutError("the server did not answer")

    world.mailbox("work", "work@example.org")
    world.boxes["work"] = client.Mailbox(
        world.boxes["work"].config, "secret", "secret", refuse, world.smtp.connect
    )
    answer = world.ask(action="ping")
    assert answer["ok"] is True, answer
    assert answer["result"] == {"imap": False}
