"""EnvKeyStore — 설정 모달에서 관리하는 런타임 API 키 (동적 노드의 키 등록).

노드가 동적으로 추가되면(ADR 0015) 필요한 환경변수도 함께 늘어난다 — .env
손편집 대신 설정 모달 표에서 추가/수정/삭제한다(feedback_config_surface).
저장은 로컬 플레인텍스트(KIS .env와 동일 신뢰 모델), 적용은 os.environ 핫 반영.
"""
import pytest

from swing_trader.env_keys import EnvKeyStore


@pytest.fixture
def store(tmp_path):
    return EnvKeyStore(tmp_path / "env_keys.json")


def test_set_and_list_masked(store):
    store.set("NAVER_CLIENT_ID", "abcd1234efgh")
    listed = store.list()
    assert listed == [{"name": "NAVER_CLIENT_ID", "preview": "****efgh"}]
    # 값 전문은 목록에 없다 — 마스킹 미리보기만


def test_short_value_fully_masked(store):
    store.set("K", "abc")  # 4자 미만 — 꼬리 노출도 안 한다
    assert store.list()[0]["preview"] == "****"


def test_apply_to_environ(store, monkeypatch):
    monkeypatch.delenv("TEST_DYN_KEY", raising=False)
    store.set("TEST_DYN_KEY", "v1")
    import os
    assert os.environ["TEST_DYN_KEY"] == "v1"  # set 즉시 핫 반영
    store.set("TEST_DYN_KEY", "v2")
    assert os.environ["TEST_DYN_KEY"] == "v2"
    store.delete("TEST_DYN_KEY")
    assert "TEST_DYN_KEY" not in os.environ
    assert store.list() == []


def test_apply_all_on_startup(tmp_path, monkeypatch):
    monkeypatch.delenv("TEST_DYN_KEY2", raising=False)
    first = EnvKeyStore(tmp_path / "k.json")
    first.set("TEST_DYN_KEY2", "persisted")
    monkeypatch.delenv("TEST_DYN_KEY2", raising=False)
    # 재기동 흉내 — 같은 파일로 새 스토어 + apply
    second = EnvKeyStore(tmp_path / "k.json")
    second.apply_to_environ()
    import os
    assert os.environ["TEST_DYN_KEY2"] == "persisted"
    monkeypatch.delenv("TEST_DYN_KEY2", raising=False)


def test_name_validation(store):
    for bad in ("lower", "1ABC", "A B", "A-B", "", "가나다"):
        with pytest.raises(ValueError):
            store.set(bad, "v")
    with pytest.raises(ValueError):
        store.set("GOOD_KEY", "")  # 빈 값 거부


def test_anthropic_api_key_refused(store):
    """ADR 0010 — 이 앱은 Claude를 OAuth(키 0원)로 쓰고, 채팅 어댑터가 이 키를
    프로세스에서 제거까지 한다. 등록을 허용하면 가드와 충돌한다."""
    with pytest.raises(ValueError, match="OAuth"):
        store.set("ANTHROPIC_API_KEY", "sk-ant-xxx")


def test_delete_unknown_raises(store):
    with pytest.raises(ValueError):
        store.delete("NOPE")


def test_delete_restores_dotenv_fallback(tmp_path, monkeypatch):
    """이슈 07 — 같은 키가 .env에도 있으면 삭제 즉시 .env 값으로 되돌린다.

    예전엔 os.environ에서 빼기만 해서 다음 재시작까지 .env 값이 죽어 있었다
    (스토어로 덮은 순간부터 재시작 전까지 원래 키가 무효) — 재시작 불필요가
    이 스토어의 존재 이유라 삭제도 같은 계약을 지킨다.
    """
    monkeypatch.delenv("TEST_DYN_KEY3", raising=False)
    dotenv = tmp_path / ".env"
    dotenv.write_text("TEST_DYN_KEY3=from-dotenv\n", encoding="utf-8")
    store = EnvKeyStore(tmp_path / "k.json", dotenv_path=dotenv)

    store.set("TEST_DYN_KEY3", "from-store")
    import os
    assert os.environ["TEST_DYN_KEY3"] == "from-store"

    store.delete("TEST_DYN_KEY3")
    assert os.environ["TEST_DYN_KEY3"] == "from-dotenv"
    monkeypatch.delenv("TEST_DYN_KEY3", raising=False)


def test_delete_without_dotenv_fallback_unsets(tmp_path, monkeypatch):
    """.env에 없는 키의 삭제는 지금처럼 os.environ에서 빠진다."""
    monkeypatch.delenv("TEST_DYN_KEY4", raising=False)
    dotenv = tmp_path / ".env"
    dotenv.write_text("OTHER_KEY=x\n", encoding="utf-8")
    store = EnvKeyStore(tmp_path / "k.json", dotenv_path=dotenv)

    store.set("TEST_DYN_KEY4", "v")
    store.delete("TEST_DYN_KEY4")
    import os
    assert "TEST_DYN_KEY4" not in os.environ
