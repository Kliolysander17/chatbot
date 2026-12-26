import pytest

from backend.auth import AuthError, log_in, register
from backend.database import Database


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "test.db")


def test_register_then_log_in(db):
    created = register(db, "alice", "correct-horse")
    assert log_in(db, "alice", "correct-horse") == created


def test_password_is_hashed(db):
    register(db, "alice", "correct-horse")
    stored = db.get_user("alice")["password_hash"]
    assert stored != "correct-horse"
    assert stored.startswith("$2")


@pytest.mark.parametrize(
    "username, password",
    [("alice", "wrong-password"), ("nobody", "correct-horse"), ("alice", "x" * 100)],
)
def test_wrong_credentials_give_the_same_message(db, username, password):
    register(db, "alice", "correct-horse")
    with pytest.raises(AuthError, match="Wrong username or password"):
        log_in(db, username, password)


@pytest.mark.parametrize(
    "username, password",
    [("", "long-enough"), ("bob", ""), ("ab", "long-enough"), ("_bob", "long-enough"),
     ("bob", "short"), ("bob", "x" * 73)],
)
def test_invalid_input_is_rejected(db, username, password):
    with pytest.raises(AuthError):
        register(db, username, password)


def test_duplicate_username_ignores_case(db):
    register(db, "alice", "correct-horse")
    with pytest.raises(AuthError, match="taken"):
        register(db, "ALICE", "another-password")
