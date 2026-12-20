import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest

from felix_hub.application.access import (
    INVITE_FOR,
    PAIR_FOR,
    Access,
    AsBrowser,
    AsNode,
    Invited,
    InviteGoneError,
    OnThisMachine,
    PairingGoneError,
    Records,
)

START = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


class Memory:
    """An `AccessStore` that keeps a change only once it completes."""

    def __init__(self) -> None:
        self.records = Records()

    def read(self) -> Records:
        return deepcopy(self.records)

    @contextmanager
    def change(self) -> Iterator[Records]:
        records = self.read()
        yield records
        self.records = records


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def access(clock: Clock) -> Access:
    return Access(Memory(), now=clock)


def joined(access: Access, name: str = "kitchen") -> str:
    invited = access.admit(access.invite())
    assert isinstance(invited, Invited)
    return access.join(invited, name)


@pytest.mark.parametrize("token", [None, "", "a guess"])
def test_no_token_or_an_unknown_one_admits_nobody(access: Access, token: str | None) -> None:
    assert access.admit(token) is None


def test_the_local_token_admits_a_node_by_any_name(access: Access) -> None:
    assert access.admit(access.local_token) == OnThisMachine()
    assert Access(Memory()).local_token != access.local_token


def test_a_code_is_eight_characters_that_read_aloud_unambiguously(access: Access) -> None:
    code = access.invite()
    assert len(code) == 9
    assert code[4] == "-"
    assert set(code.replace("-", "")) <= set("0123456789ABCDEFGHJKMNPQRSTVWXYZ")


def test_a_code_admits_however_it_is_typed(access: Access) -> None:
    code = access.invite()
    admitted = access.admit(code)
    assert isinstance(admitted, Invited)
    retyped = [code.lower(), code.replace("-", ""), code.replace("-", " "), f" {code}\n"]
    assert {access.admit(typed) for typed in retyped} == {admitted}


def test_letters_mistaken_for_digits_are_read_as_the_digits(
    access: Access, monkeypatch: pytest.MonkeyPatch
) -> None:
    drawn = iter("01AB2CDE")
    monkeypatch.setattr(secrets, "choice", lambda _: next(drawn))
    assert access.invite() == "01AB-2CDE"
    assert isinstance(access.admit("OlAB-2CDE"), Invited)
    assert access.admit("oIab-2cde") == access.admit("01AB-2CDE")


def test_joining_spends_the_invite_on_a_token_for_that_name(access: Access) -> None:
    code = access.invite()
    invited = access.admit(code)
    assert isinstance(invited, Invited)
    token = access.join(invited, "kitchen")
    assert access.admit(token) == AsNode("kitchen")
    assert access.admit(code) is None
    with pytest.raises(InviteGoneError):
        access.join(invited, "hall")


def test_an_invite_expires(access: Access, clock: Clock) -> None:
    code = access.invite()
    invited = access.admit(code)
    assert isinstance(invited, Invited)
    clock.now += INVITE_FOR - timedelta(seconds=1)
    assert access.admit(code) == invited
    clock.now += timedelta(seconds=1)
    assert access.admit(code) is None
    with pytest.raises(InviteGoneError):
        access.join(invited, "kitchen")


def test_each_invite_is_its_own(access: Access) -> None:
    first, second = access.invite(), access.invite()
    invited = access.admit(first)
    assert isinstance(invited, Invited)
    access.join(invited, "kitchen")
    assert isinstance(access.admit(second), Invited)


def test_joining_again_under_a_name_replaces_its_token(access: Access) -> None:
    old, new = joined(access), joined(access)
    assert access.admit(old) is None
    assert access.admit(new) == AsNode("kitchen")


def test_nodes_under_other_names_keep_their_tokens(access: Access) -> None:
    kitchen, hall = joined(access, "kitchen"), joined(access, "hall")
    assert access.admit(kitchen) == AsNode("kitchen")
    assert access.admit(hall) == AsNode("hall")


def test_the_store_keeps_only_hashes() -> None:
    store = Memory()
    access = Access(store)
    code = access.invite()
    token = joined(access)
    kept = repr(store.records)
    assert code.replace("-", "") not in kept
    assert token not in kept


def test_a_new_invite_forgets_the_expired_ones(clock: Clock) -> None:
    store = Memory()
    access = Access(store, now=clock)
    access.invite()
    clock.now += INVITE_FOR
    access.invite()
    assert list(store.records.invites.values()) == [clock.now + INVITE_FOR]


def test_the_joined_nodes_are_listed_by_name(access: Access, clock: Clock) -> None:
    joined(access, "kitchen")
    clock.now += timedelta(days=1)
    joined(access, "hall")
    assert {name: node.joined for name, node in access.joined().items()} == {
        "hall": START + timedelta(days=1),
        "kitchen": START,
    }
    assert list(access.joined()) == ["hall", "kitchen"]


def test_removing_a_node_revokes_its_token(access: Access) -> None:
    kitchen, hall = joined(access, "kitchen"), joined(access, "hall")
    assert access.remove("kitchen")
    assert access.admit(kitchen) is None
    assert access.admit(hall) == AsNode("hall")
    assert not access.remove("kitchen")
    assert list(access.joined()) == ["hall"]


def test_pairing_spends_the_code_on_a_browser_and_its_token(access: Access) -> None:
    code = access.pairing_code()
    browser, token = access.pair(code.lower(), "Safari on macOS")
    assert access.browser(token) == AsBrowser(browser)
    assert access.browsers()[browser].name == "Safari on macOS"
    with pytest.raises(PairingGoneError):
        access.pair(code, "Chrome on Android")


def test_a_pairing_code_expires(access: Access, clock: Clock) -> None:
    code = access.pairing_code()
    clock.now += PAIR_FOR
    with pytest.raises(PairingGoneError):
        access.pair(code, "Safari on macOS")


def test_a_nodes_code_pairs_no_browser_and_a_browsers_joins_no_node(access: Access) -> None:
    with pytest.raises(PairingGoneError):
        access.pair(access.invite(), "Safari on macOS")
    assert access.admit(access.pairing_code()) is None


def test_a_browsers_token_admits_no_node_and_a_nodes_no_browser(access: Access) -> None:
    _, token = access.pair(access.pairing_code(), "Safari on macOS")
    assert access.admit(token) is None
    assert access.browser(joined(access)) is None
    assert access.browser(access.local_token) is None
    assert access.browser(None) is None


def test_each_browser_gets_its_own_id_and_removing_one_revokes_it(access: Access) -> None:
    first, first_token = access.pair(access.pairing_code(), "Safari on macOS")
    second, second_token = access.pair(access.pairing_code(), "Chrome on Android")
    assert first != second
    assert access.remove_browser(first)
    assert not access.remove_browser(first)
    assert access.browser(first_token) is None
    assert access.browser(second_token) == AsBrowser(second)


def test_a_browser_is_seen_as_it_connects(access: Access, clock: Clock) -> None:
    browser, _ = access.pair(access.pairing_code(), "Safari on macOS")
    assert access.browsers()[browser].seen is None
    clock.now += timedelta(hours=1)
    access.seen(browser)
    assert access.browsers()[browser].seen == clock.now
