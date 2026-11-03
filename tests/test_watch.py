"""The watcher holds IDLE on INBOX in a session of its own and publishes what arrives.

It publishes header blocks, not decisions: who may see a message is decided per
subscriber, at the moment of delivery. A server without IDLE gets no polling substitute;
the watcher says so once, and a subscription is refused with that reason.
"""

from mail_agentd import client, watch
from tests.fake_imap import FakeServer, FakeSMTP

RAW = b"From: a@x.org\r\nTo: work@example.org\r\nSubject: hi\r\nMessage-ID: <1@x.org>\r\n\r\nbody\r\n"


def make(capabilities=None):
    server = FakeServer() if capabilities is None else FakeServer(capabilities)
    config = client.MailboxConfig(
        name="work", address="work@example.org", user="work@example.org", imap_host="mail", smtp_host="mail"
    )
    box = client.Mailbox(config, "secret", "secret", server.connect, FakeSMTP().connect)
    published = []
    watcher = watch.Watcher(box, lambda key, event: published.append((key, event)), idle_seconds=7)
    return server, watcher, published


def test_a_new_message_is_published_with_its_header_block():
    server, watcher, published = make()
    server.deliver(RAW)
    watcher.connect()
    assert published == []
    uid = server.deliver(RAW)
    watcher.step()
    assert [(k, e["uid"]) for k, e in published] == [("work", uid)]
    event = published[0][1]
    assert event["folder"] == "INBOX" and event["header"].startswith(b"From: a@x.org")
    assert event["uidvalidity"] == server.folders["INBOX"].uidvalidity


def test_each_message_is_published_once_across_rounds():
    server, watcher, published = make()
    watcher.connect()
    first = server.deliver(RAW)
    watcher.step()
    second = server.deliver(RAW)
    watcher.step()
    assert [e["uid"] for _, e in published] == [first, second]


def test_a_quiet_round_publishes_nothing_again():
    server, watcher, published = make()
    server.deliver(RAW)
    watcher.connect()
    watcher.step()
    watcher.step()
    assert published == []


# A fault the loop does not name must not end the thread: nothing downstream counts the
# messages a dead watcher never publishes, so it is named and retried instead
def test_a_round_that_fails_for_an_unknown_reason_keeps_the_watcher_running(
    monkeypatch, capsys
):
    server, watcher, published = make()
    watcher.connect()
    rounds = []

    def broken():
        rounds.append(1)
        raise RuntimeError("the server answered nothing usable")

    monkeypatch.setattr(watcher, "step", broken)
    watcher.run(rounds=2, retry_seconds=0)
    assert len(rounds) == 2, "the watcher died on the first fault it had no name for"
    assert "RuntimeError" in (watcher.last_error or "")
    assert "the server answered nothing usable" in capsys.readouterr().err


def test_idle_is_renewed_within_the_servers_timeout():
    server, watcher, _ = make()
    watcher.connect()
    watcher.step()
    names = [name for name, _ in server.calls]
    assert names.index("idle") < names.index("idle_check") < names.index("idle_done")
    assert ("idle_check", (7,)) in server.calls


def test_a_rebuilt_inbox_is_announced_and_followed_from_its_newest():
    server, watcher, published = make()
    watcher.connect()
    server.folders["INBOX"].uidvalidity = 2000
    server.deliver(RAW)
    watcher.step()
    assert published[0][1] == {"folder": "INBOX", "uidvalidity_changed": 2000}
    uid = server.deliver(RAW)
    watcher.step()
    assert published[-1][1]["uid"] == uid


def test_a_server_without_idle_is_named_and_not_polled():
    server, watcher, published = make(capabilities=("IMAP4REV1", "UIDPLUS"))
    watcher.connect()
    assert "IDLE" in watcher.unsupported
    assert "idle" not in [name for name, _ in server.calls]


def test_a_lost_connection_is_opened_again_and_misses_nothing():
    server, watcher, published = make()
    watcher.connect()
    server.fail_next.append("idle_check")
    uid = server.deliver(RAW)
    watcher.run(rounds=2, retry_seconds=0)
    assert [e["uid"] for _, e in published] == [uid]
    assert len(server.sessions) == 2
