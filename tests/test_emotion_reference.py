import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import request

from backend.services.emotion_reference import EmotionReference
from backend.services.ollama_client import OllamaClient
from backend.storage.conversation_store import ConversationStore
from ml.emotion_model import EmotionPredictor
from tests.helpers import make_test_app

LABELS=['愤怒','恐惧','快乐','中性','悲伤','惊奇']
def distribution(label, value=.9):
    p=[(1-value)/5]*6; p[label]=value; return p

def policy(mapping):
    obj=EmotionReference.__new__(EmotionReference)
    obj.calibration={'temperature':1.2,'thresholds':[.7,.7,.7,.7,.7,None]}
    obj.predictor=SimpleNamespace(config={'label_names':LABELS},probabilities=lambda text,temp: mapping[text])
    return obj

class ReferenceTests(unittest.TestCase):
    def test_first_three_do_not_predict_or_inject_a_label(self):
        p=policy({})
        for n in range(1,4):
            r=p.assess([], '很难过', n)
            self.assertEqual(r['state'],'collecting'); self.assertIsNone(r['label'])

    def test_ready_only_with_recent_agreement_and_strong_scores(self):
        p=policy({t:distribution(2) for t in ['一','二','三','四']})
        r=p.assess(['一','二','三'],'四',4)
        self.assertEqual(r['state'],'ready'); self.assertEqual(r['label'],'快乐')
        p.predictor.probabilities=lambda t,temp: distribution(2,.4)
        self.assertEqual(p.assess(['一','二','三'],'四',4)['state'],'uncertain')

    def test_change_and_backchannels_do_not_get_forced_labels(self):
        p=policy({'一':distribution(2),'二':distribution(2),'三':distribution(2),'四':distribution(4)})
        self.assertEqual(p.assess(['一','二','三'],'四',4)['state'],'changing')
        self.assertEqual(p.assess(['一','二','三'],'嗯嗯',4)['state'],'insufficient')
        p.predictor.probabilities=lambda t,temp: distribution(5)
        self.assertEqual(p.assess(['一','二','三'],'四',4)['state'],'uncertain')
        p.calibration=None
        self.assertEqual(p.assess(['一','二','三'],'四',4)['state'],'uncertain')

    def test_disagreement_still_exposes_uncertain_candidates(self):
        p=policy({'一':distribution(2),'二':distribution(2),'三':distribution(3),'四':distribution(4)})
        result=p.assess(['一','二','三'],'四',4)
        self.assertEqual(len(result['candidates']),2)
        self.assertIsNone(result['label'])
        self.assertEqual(result['state'],'changing')

    def test_two_recent_votes_can_support_reference(self):
        p=policy({'一':distribution(4),'二':distribution(4),'三':distribution(2),'四':distribution(4)})
        result=p.assess(['一','二','三'],'四',4)
        self.assertEqual(result['state'],'ready')
        self.assertEqual(result['label'],'悲伤')

    def test_assess_uses_probabilities_batch_when_available(self):
        mapping = {t: distribution(2) for t in ['一', '二', '三', '四']}
        calls = []

        def batch_fn(texts, temp):
            calls.append((list(texts), temp))
            return [mapping[t] for t in texts]

        obj = EmotionReference.__new__(EmotionReference)
        obj.calibration = {'temperature': 1.2, 'thresholds': [.7, .7, .7, .7, .7, None]}
        obj.predictor = SimpleNamespace(
            config={'label_names': LABELS},
            probabilities_batch=batch_fn,
            probabilities=lambda *a, **kw: (_ for _ in ()).throw(AssertionError('should batch')),
        )
        result = obj.assess(['一', '二', '三'], '四', 4)
        self.assertEqual(result['state'], 'ready')
        self.assertEqual(result['label'], '快乐')
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0], (['一', '二', '三', '四'], 1.2))

    def test_feedback_snapshot_persistence_and_ownership(self):
        with tempfile.TemporaryDirectory() as d:
            ref_policy = policy({t: distribution(2) for t in ['一', '二', '三', '四']})
            app, services = make_test_app(
                Path(d) / 'db.sqlite3',
                emotion_reference_policy=ref_policy,
                classify_fn=lambda text, history: ('support', text),
                review_fn=lambda text, history, route, reply: True,
            )
            store = services.conversation_store
            with patch.object(services.account_auth, 'current_user', side_effect=lambda: {'id': request.headers.get('X-Test-User', 'reference_owner')}), \
                    patch.object(services.predictor, 'predict', return_value=('快乐', .9)), \
                    patch.object(services, 'ask_ollama', return_value='在听你说。') as model:
                c = app.test_client()
                user = 'reference_owner'
                sid = c.post('/api/sessions', json={'user_id': user}).json['session']['id']
                for i, text in enumerate(['一', '二', '三', '四'], 1):
                    response = c.post('/api/chat', json={'user_id': user, 'session_id': sid, 'text': text})
                    self.assertEqual(response.status_code, 200)
                    expected = None if i <= 3 else '快乐'
                    self.assertEqual(model.call_args.args[1], expected)
                    self.assertEqual(response.json['emotion_reference']['label'], expected)
                mid = response.json['assistant_message_id']
                url = f'/api/messages/{mid}/feedback'
                self.assertEqual(c.post(url, headers={'X-Test-User': 'other'}, json={'agreed': False}).status_code, 404)
                self.assertEqual(c.post(url, json={'user_id': user, 'agreed': False, 'correction': '抑郁症'}).status_code, 400)
                self.assertEqual(c.post(url, json={'user_id': user, 'agreed': 'false'}).status_code, 400)
                r = c.post(url, json={'user_id': user, 'agreed': False, 'correction': '悲伤'})
                self.assertEqual(r.status_code, 200)
                restored = ConversationStore(store.path).messages(sid)[-1]
                self.assertEqual(restored['emotion_reference']['state'], 'ready')
                self.assertEqual(restored['feedback']['correction'], '悲伤')
                self.assertEqual(restored['emotion'], '快乐')  # Feedback does not overwrite raw model output.
                self.assertEqual(c.delete(f'/api/sessions/{sid}?user_id={user}').status_code, 200)
                with store.connect() as db:
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM emotion_feedback').fetchone()[0], 0)

    def test_prompt_omits_unqualified_single_sentence_label(self):
        fake = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {'message': {'content': '在听。'}})
        client = OllamaClient()
        with patch.object(client.session, 'post', return_value=fake) as post:
            client.chat_reply('有点累', None, [])
            prompt = post.call_args.kwargs['json']['messages'][0]['content']
            self.assertNotIn('情绪倾向是', prompt)
            self.assertIn('不预设', prompt)
            self.assertEqual(post.call_args.kwargs['json']['keep_alive'], client.keep_alive)

    def test_textcnn_and_macbert_bundles_load_and_match_calibration(self):
        root = Path(__file__).resolve().parent.parent
        bundles = (
            ('artifacts/emotion_cnn', 'TextCNN', 6),
            ('artifacts/emotion_macbert', 'MacBERT', 6),
            ('artifacts/emotion_macbert_8class', 'MacBERT', 8),
        )
        for folder, expected_name, expected_classes in bundles:
            bundle = root / folder
            predictor = EmotionPredictor(bundle)
            self.assertEqual(predictor.model_name, expected_name)
            self.assertEqual(len(predictor.config['label_names']), expected_classes)
            label, confidence = predictor.predict('今天心情还不错，想和你说说话。')
            self.assertIn(label, predictor.config['label_names'])
            self.assertTrue(0.0 <= confidence <= 1.0)
            ref = EmotionReference(predictor)
            self.assertIsNotNone(ref.calibration)
            if expected_classes == 8:
                self.assertIn('焦虑', predictor.config['label_names'])
                self.assertIn('疲惫', predictor.config['label_names'])
                anx_label, _ = predictor.predict('明天就要答辩了，紧张得手心冒汗睡不着')
                exh_label, _ = predictor.predict('最近身心俱疲，精力彻底被掏空了')
                self.assertEqual(anx_label, '焦虑')
                self.assertEqual(exh_label, '疲惫')

if __name__=='__main__': unittest.main()
