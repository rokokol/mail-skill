# Changelog

Kept in the shape of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), dated rather than numbered, and with no `Unreleased` section — a skill is read at whatever revision you have checked out, so whatever is on the default branch is what everyone already has, and a section for work that has landed but not shipped would never close. The rule lives in the [versioning](https://github.com/rokokol/versioning-skill) skill, which owns what has no version

## 2026-11-03

### Added

- `ping` answers whether the service still reaches its mail server, in one NOOP on the session an action would use and under no grant, which is the question a call that ended at its deadline has to answer

### Changed

- `agentsock.py` is taken at its current revision, where a deadline is the caller's decision rather than a default of the shared client, and `mail_agentd/server.py` with it, so a subscriber that leaves mid-stream no longer ends its session with `RuntimeError: aclose(): asynchronous generator is already running`

### Fixed

- A watcher whose IDLE session failed for a reason the loop had no name for ended its thread, and the mailbox then pushed nothing with no counter anywhere saying so. The fault is named in the journal and the session is opened again, as a lost connection already was
- `mail.py` had no deadline of its own, so a service that took the socket and wrote nothing left every call hanging until a timeout somebody else owned. Each action now has the patience its work needs: 60 seconds by default, 120 for a listing or a read, 180 for a send, 300 for `media` and a bulk change, and `$MAIL_TIMEOUT` over all of them. A call that still ends at its deadline asks `ping` whether the server answers, so a running action is reported as still working, a dead server as one to wait for, and only a service that answers nothing is named for a restart. Exit code 3 tells no answer in time apart from a refusal and from a socket nobody listens on

## 2026-10-28

### Changed

- `SKILL.md` names what `--search` is: the server's `TEXT` match over headers and body, a substring and never a stem. It describes the plain listing's newest-500 scan cap and the oldest-first full scan through `--since-uid 0` followed by `scanned_to`

## 2026-10-22

### Added

- `mail-agentd`, a service on a unix socket that holds the passwords of several mailboxes and reaches them over IMAP and SMTP with TLS, under one permission file per mailbox the agent cannot write
- The words a permission file can grant: `read`, `media`, `mark-read`, `move`, `delete` and `expunge` on a message, `send`, `reply`, `forward` and `draft` on its recipients, `list` on the mailbox, and `all` for a whole table
- Grants by address: `allow ADDRESS:` or `allow /REGEX/:` for the other party of a message, and `allow to ADDRESS:` for mail that reached one of the mailbox's own addresses. A message is in reach when any participant is covered, and a send only when every recipient is, Bcc included
- `ownAddresses` on a mailbox: its aliases, as literals or regexes. They never count as the other party, and a reply comes from the own address the message reached
- `mail.py`, the client: `permissions`, `mailboxes`, `list`, `read`, `media`, `send`, `reply`, `forward`, `draft`, `mark-read`, `move`, `delete` and `expunge`
- `subscribe` and `mail-watch.py`: each new message the grant reaches, pushed as the server announces it over IMAP IDLE, with a catch-up from the last message seen after any gap
- A NixOS module that runs the service under `DynamicUser` with the passwords as credentials
- `configFile` on the module: the mailboxes declared in one private JSON file, passwords inside, passed to the service as a credential, so no address reaches the Nix store or a published configuration
- `skill` on the module, read-only: the skill's own files at the service's revision, for a configuration that installs skills declaratively
