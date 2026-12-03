"""Shared emotion preprocessing, TextCNN / Transformer architectures, and inference bundle."""
import hashlib
import json
import re
import unicodedata
from pathlib import Path
import torch
from torch import nn
import torch.nn.functional as F

LABELS = ['angry', 'fear', 'happy', 'neutral', 'sad', 'surprise', 'anxious', 'exhausted']
LABEL_NAMES = ['愤怒', '恐惧', '快乐', '中性', '悲伤', '惊奇', '焦虑', '疲惫']

def normalize_text(text):
    text = unicodedata.normalize('NFKC', text)
    return re.sub(r'\s+', ' ', re.sub(r'https?://\S+', ' ', text)).strip()


def prepare_transformer_text(text, *, max_len=128, clean_weibo=False, head_tail=False):
    """Prepare input text for transformer inference with optional Weibo noise cleaning and head+tail truncation."""
    if clean_weibo:
        from ml.emotion_data import clean_weibo_text

        cleaned, _ = clean_weibo_text(text, strip_emoji=False)
        prepared = cleaned or normalize_text(text)
    else:
        prepared = normalize_text(text)
    if head_tail:
        from ml.emotion_data import head_tail_truncate

        prepared = head_tail_truncate(prepared, max_chars=max(16, max_len - 2))
    return prepared

def tokenize(text):
    import jieba
    return [x for x in jieba.lcut(normalize_text(text)) if x.strip()]

def encode(tokens, vocab, max_len):
    ids = [vocab.get(t, 1) for t in tokens[:max_len]]
    return ids + [0] * (max_len - len(ids))

class TextCNN(nn.Module):
    def __init__(self, vocab_size, embed_dim=128, channels=96, kernels=(2,3,4), dropout=.5, num_classes=6, **kwargs):
        super().__init__()
        self.embedding = nn.Embedding(vocab_size, embed_dim, padding_idx=0)
        self.convs = nn.ModuleList([nn.Conv1d(embed_dim, channels, k) for k in kernels])
        self.dropout = nn.Dropout(dropout)
        self.fc = nn.Linear(channels * len(kernels), num_classes)
    def forward(self, x):
        x = self.embedding(x).transpose(1,2)
        features = [F.relu(conv(x)).amax(dim=2) for conv in self.convs]
        return self.fc(self.dropout(torch.cat(features,dim=1)))

class EmotionPredictor:
    def __init__(self, directory):
        self.directory = Path(directory)
        meta_path = self.directory / 'emotion_config.json'
        if not meta_path.is_file():
            meta_path = self.directory / 'config.json'
        self.config = json.loads(meta_path.read_text(encoding='utf-8'))
        self.model_type = self.config.get('model_type', 'textcnn')
        self.model_name = self.config.get('display_name', 'TextCNN' if self.model_type == 'textcnn' else 'MacBERT')
        if self.model_type == 'textcnn':
            self.vocab = json.loads((self.directory / 'vocab.json').read_text(encoding='utf-8'))
            self.model = TextCNN(**self.config['model'])
            self.model.load_state_dict(torch.load(self.checkpoint_path(), map_location='cpu', weights_only=True))
            self.model.eval()
        elif self.model_type == 'transformer':
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
            self.tokenizer = AutoTokenizer.from_pretrained(str(self.directory), local_files_only=True)
            self.model = AutoModelForSequenceClassification.from_pretrained(str(self.directory), local_files_only=True)
            self.model.to('cpu')
            self.model.eval()
        else:
            raise ValueError(f'Unsupported emotion model_type: {self.model_type}')

    def checkpoint_path(self):
        return self.directory / self.config.get('weights_file', 'best_model.pt')

    def checkpoint_sha256(self):
        return hashlib.sha256(self.checkpoint_path().read_bytes()).hexdigest()

    def logits_batch(self, texts, batch_size=64):
        if not texts:
            return torch.empty((0, len(self.config['label_names'])), dtype=torch.float32)
        outputs = []
        with torch.inference_mode():
            for start in range(0, len(texts), batch_size):
                chunk = texts[start:start + batch_size]
                if self.model_type == 'textcnn':
                    x = torch.tensor([encode(tokenize(t), self.vocab, self.config['max_len']) for t in chunk], dtype=torch.long)
                    outputs.append(self.model(x))
                else:
                    max_len = self.config.get('max_len', 128)
                    clean_weibo = bool(self.config.get('clean_weibo', False))
                    head_tail = bool(self.config.get('head_tail', False))
                    encoded = self.tokenizer(
                        [prepare_transformer_text(t, max_len=max_len, clean_weibo=clean_weibo, head_tail=head_tail) for t in chunk],
                        padding=True,
                        truncation=True,
                        max_length=max_len,
                        return_tensors='pt',
                    )
                    outputs.append(self.model(**encoded).logits)
        return torch.cat(outputs, dim=0)

    def probabilities(self, text, temperature=1.0):
        with torch.inference_mode():
            if self.model_type == 'textcnn':
                x = torch.tensor([encode(tokenize(text), self.vocab, self.config['max_len'])], dtype=torch.long)
                logits = self.model(x)
            else:
                max_len = self.config.get('max_len', 128)
                clean_weibo = bool(self.config.get('clean_weibo', False))
                head_tail = bool(self.config.get('head_tail', False))
                encoded = self.tokenizer(
                    [prepare_transformer_text(text, max_len=max_len, clean_weibo=clean_weibo, head_tail=head_tail)],
                    truncation=True,
                    max_length=max_len,
                    return_tensors='pt',
                )
                logits = self.model(**encoded).logits
            probs = (logits / temperature).softmax(dim=1)[0]
        return probs.tolist()

    def predict(self, text):
        probs = torch.tensor(self.probabilities(text))
        score, label = probs.max(dim=0)
        return self.config['label_names'][label.item()], score.item()
