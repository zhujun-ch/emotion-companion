"""Shared lightweight test doubles for application-factory unit tests."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from backend.app import create_app
from backend.config import AppConfig
from backend.storage.conversation_store import ConversationStore
from ml.emotion_model import LABEL_NAMES, LABELS


class FakePredictor:
    def __init__(self, labels=None, label_names=None, default_label='快乐', default_score=0.8):
        self.model_name = 'FakeEmotionModel'
        self.directory = Path('.')
        self.config = {
            'labels': list(labels or LABELS),
            'label_names': list(label_names or LABEL_NAMES),
        }
        self._default_label = default_label
        self._default_score = default_score

    def probabilities(self, text, temperature=1.0):
        n = len(self.config['label_names'])
        return [1.0 / n] * n

    def probabilities_batch(self, texts, temperature=1.0, batch_size=64):
        return [self.probabilities(t, temperature=temperature) for t in texts]

    def predict(self, text):
        return self._default_label, self._default_score


def make_test_config(db_path: Path, **overrides) -> AppConfig:
    base = AppConfig(
        base_dir=db_path.parent,
        app_env='development',
        host='127.0.0.1',
        port=5000,
        db_backend='sqlite',
        sqlite_path=db_path,
        demo_pages_enabled=False,
        demo_data_dir=db_path.parent,
        demo_db_path=db_path.parent / 'pages_demo.sqlite3',
        demo_reviewer_username='admin',
        demo_reviewer_password='',
        demo_reviewer_password_hash='',
        emotion_model_dir=db_path.parent / 'fake_model',
        emotion_cpu_threads=1,
        ollama_base_url='http://127.0.0.1:11434',
        ollama_model='qwen2.5:7b',
        ollama_timeout=180.0,
        chat_reply_timeout=45.0,
        chat_boundary_timeout=45.0,
        ollama_keep_alive='30m',
        ollama_warmup=False,
        client_url='http://127.0.0.1:5173',
        admin_url='http://127.0.0.1:5174/',
    )
    return replace(base, **overrides) if overrides else base


def make_test_app(
    db_path: Path,
    *,
    predictor=None,
    store=None,
    emotion_reference_policy=None,
    classify_fn=None,
    review_fn=None,
    reply_fn=None,
    **config_overrides,
):
    pred = predictor or FakePredictor()
    cfg = make_test_config(db_path, **config_overrides)
    conv_store = store or ConversationStore(db_path, label_names=pred.config['label_names'])
    policy = emotion_reference_policy or SimpleNamespace(
        assess=lambda prev, curr, count: {
            'version': 2,
            'label': None,
            'candidates': [],
            'turn_count': count,
            'evidence_count': 0,
            'state': 'collecting',
            'reason': '先聊聊，暂不判断情绪',
        }
    )
    app = create_app(
        cfg,
        predictor=pred,
        emotion_reference_policy=policy,
        conversation_store=conv_store,
        classify_fn=classify_fn,
        review_fn=review_fn,
        reply_fn=reply_fn,
    )
    return app, app.extensions['xinyu']
