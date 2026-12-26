from tests.test_api import send, server, sign_up  # noqa: F401


def test_feedback_is_saved_and_cleared(server):  # noqa: F811
    client = sign_up(server, "alice")
    done = send(client, "Hi")[-1]
    url = f"/api/messages/{done['message_id']}/feedback"
    messages = f"/api/conversations/{done['conversation_id']}/messages"
    for value in (1, -1, None):
        assert client.put(url, json={"value": value}).status_code == 200
        assert client.get(messages).json()[1]["feedback"] == value
    assert client.put(url, json={"value": 5}).status_code == 422


def test_only_own_answers_can_be_rated(server):  # noqa: F811
    alice, bob = sign_up(server, "alice"), sign_up(server, "bob")
    message_id = send(alice, "Hi")[-1]["message_id"]
    url = f"/api/messages/{message_id}/feedback"
    assert bob.put(url, json={"value": 1}).status_code == 404
    question_url = f"/api/messages/{message_id - 1}/feedback"
    assert alice.put(question_url, json={"value": 1}).status_code == 404
