import pytest

from backend.database import Database


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "test.db")


@pytest.fixture
def users(db):
    return db.create_user("alice", "hash-a"), db.create_user("bob", "hash-b")


def test_messages_are_saved_in_order(db, users):
    alice, _ = users
    chat = db.create_conversation(alice, "First")
    assert db.add_exchange(alice, chat, "Hi", "Hello")
    saved = [(message["role"], message["content"]) for message in db.get_messages(alice, chat)]
    assert saved == [("user", "Hi"), ("assistant", "Hello")]


def test_data_survives_reopening(db, users):
    alice, _ = users
    db.create_conversation(alice, "Kept")
    assert Database(db.path).list_conversations(alice)[0]["title"] == "Kept"


def test_rename_and_delete(db, users):
    alice, _ = users
    chat = db.create_conversation(alice, "Old")
    db.add_exchange(alice, chat, "q", "a")
    assert db.rename_conversation(alice, chat, "New")
    assert db.list_conversations(alice) == [{"id": chat, "title": "New", "project_id": None}]
    assert db.delete_conversation(alice, chat)
    assert db.list_conversations(alice) == []
    assert db.get_messages(alice, chat) == []


def test_users_cannot_touch_each_others_chats(db, users):
    alice, bob = users
    chat = db.create_conversation(alice, "Private")
    db.add_exchange(alice, chat, "secret", "answer")

    assert db.list_conversations(bob) == []
    assert db.get_messages(bob, chat) == []
    assert not db.add_exchange(bob, chat, "x", "y")
    assert not db.rename_conversation(bob, chat, "Stolen")
    assert not db.delete_conversation(bob, chat)
    assert db.list_conversations(alice) == [{"id": chat, "title": "Private", "project_id": None}]
    assert len(db.get_messages(alice, chat)) == 2


def test_sql_injection_is_stored_as_plain_text(db, users):
    alice, _ = users
    attack = "x'); DROP TABLE conversations; --"
    chat = db.create_conversation(alice, attack)
    assert db.list_conversations(alice) == [{"id": chat, "title": attack, "project_id": None}]
