"""Fine-tune Chinese MacBERT on the official SMP2020-EWECT splits and evaluate held-out test once."""
import argparse
from collections import Counter
import hashlib
import json
import os
os.environ.setdefault('HF_ENDPOINT', 'https://hf-mirror.com')

from pathlib import Path
import random
import time

import numpy as np
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
import torch
from torch.utils.data import DataLoader, Dataset
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup

from ml.emotion_data import head_tail_truncate, load_jsonl
from ml.emotion_model import LABEL_NAMES, LABELS
from ml.train_textcnn import clean, dump, load

ROOT = Path(__file__).resolve().parents[1]


class TextDataset(Dataset):
    def __init__(self, rows, *, labels=LABELS, virus_weight=1.0, emoji_dropout=0.0, head_tail=False, max_len=128):
        self.texts = [r['text'] for r in rows]
        self.texts_no_emoji = [r.get('text_no_emoji') or r['text'] for r in rows]
        self.labels = [labels.index(r['label']) for r in rows]
        self.weights = [
            virus_weight if (r.get('domain') == 'virus' or r.get('source', '').startswith('virus')) else 1.0
            for r in rows
        ]
        self.emoji_dropout = emoji_dropout
        self.head_tail = head_tail
        self.max_len = max_len

    def __len__(self):
        return len(self.texts)

    def __getitem__(self, idx):
        text = self.texts[idx]
        if self.emoji_dropout > 0.0 and self.texts_no_emoji[idx] and random.random() < self.emoji_dropout:
            text = self.texts_no_emoji[idx]
        if self.head_tail:
            text = head_tail_truncate(text, max_chars=max(16, self.max_len - 2))
        return text, self.labels[idx], self.weights[idx]


def make_collate(tokenizer, max_len):
    def collate(batch):
        texts, labels, weights = zip(*batch)
        encoded = tokenizer(
            list(texts),
            padding=True,
            truncation=True,
            max_length=max_len,
            return_tensors='pt',
        )
        return encoded, torch.tensor(labels, dtype=torch.long), torch.tensor(weights, dtype=torch.float32)

    return collate


def evaluate(model, loader, device, num_labels=len(LABELS)):
    model.eval()
    ys, preds = [], []
    loss_sum = 0.0
    with torch.inference_mode():
        for encoded, y, _w in loader:
            encoded = {k: v.to(device, non_blocking=True) for k, v in encoded.items()}
            y_dev = y.to(device, non_blocking=True)
            with torch.amp.autocast('cuda', dtype=torch.float16, enabled=device.type == 'cuda'):
                logits = model(**encoded).logits
                loss = torch.nn.functional.cross_entropy(logits, y_dev, reduction='sum')
            loss_sum += loss.item()
            ys.extend(y.tolist())
            preds.extend(logits.argmax(dim=1).cpu().tolist())
    return {
        'loss': loss_sum / len(ys),
        'accuracy': accuracy_score(ys, preds),
        'macro_f1': f1_score(ys, preds, labels=list(range(num_labels)), average='macro', zero_division=0),
    }, ys, preds


def load_pretrained(model_id, labels=LABELS):
    kwargs = {
        'num_labels': len(labels),
        'id2label': dict(enumerate(labels)),
        'label2id': {label: i for i, label in enumerate(labels)},
    }
    try:
        tokenizer = AutoTokenizer.from_pretrained(model_id, local_files_only=True)
        model = AutoModelForSequenceClassification.from_pretrained(model_id, local_files_only=True, **kwargs)
        return tokenizer, model
    except Exception:
        os.environ.setdefault('HF_ENDPOINT', 'https://hf-mirror.com')
        tokenizer = AutoTokenizer.from_pretrained(model_id)
        model = AutoModelForSequenceClassification.from_pretrained(model_id, **kwargs)
        return tokenizer, model


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default='hfl/chinese-macbert-base')
    parser.add_argument('--output', default='artifacts/emotion_macbert')
    parser.add_argument('--epochs', type=int, default=4)
    parser.add_argument('--batch-size', type=int, default=32)
    parser.add_argument('--lr', type=float, default=2e-5)
    parser.add_argument('--max-len', type=int, default=128)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--cleaned-dir', default=None)
    parser.add_argument('--virus-weight', type=float, default=1.0)
    parser.add_argument('--emoji-dropout', type=float, default=0.0)
    parser.add_argument('--label-smoothing', type=float, default=0.0)
    parser.add_argument('--head-tail', action='store_true')
    args = parser.parse_args()
    if args.epochs < 1:
        parser.error('--epochs must be >= 1')
    if args.virus_weight <= 0.0:
        parser.error('--virus-weight must be > 0')
    if not (0.0 <= args.emoji_dropout <= 1.0):
        parser.error('--emoji-dropout must be between 0 and 1')
    if not (0.0 <= args.label_smoothing < 1.0):
        parser.error('--label-smoothing must be in [0, 1)')

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(args.seed)

    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    out = ROOT / args.output
    out.mkdir(parents=True, exist_ok=True)

    labels = list(LABELS)
    label_names = list(LABEL_NAMES)
    if args.cleaned_dir:
        cleaned_dir = Path(args.cleaned_dir)
        if not cleaned_dir.is_absolute():
            cleaned_dir = ROOT / cleaned_dir
        val = load_jsonl(cleaned_dir / 'validation.jsonl')
        train = load_jsonl(cleaned_dir / 'train.jsonl')
        test = load_jsonl(cleaned_dir / 'official_test.jsonl')
        audit_meta = {}
        for meta_name in ('dataset_audit.json', 'cleaning_audit.json'):
            meta_path = cleaned_dir / meta_name
            if meta_path.is_file():
                audit_meta = json.loads(meta_path.read_text(encoding='utf-8'))
                break
        if isinstance(audit_meta.get('labels'), list) and isinstance(audit_meta.get('label_names'), list):
            if len(audit_meta['labels']) == len(audit_meta['label_names']) and audit_meta['labels']:
                labels = list(audit_meta['labels'])
                label_names = list(audit_meta['label_names'])
        audit = {
            'cleaned_dir': str(cleaned_dir),
            'labels': labels,
            'label_names': label_names,
            'train': audit_meta.get('train', {'retained': len(train)}),
            'validation': audit_meta.get('validation', {'retained': len(val)}),
            'train_distribution': dict(Counter(r['label'] for r in train)),
            'virus_weight': args.virus_weight,
            'emoji_dropout': args.emoji_dropout,
            'label_smoothing': args.label_smoothing,
            'head_tail': args.head_tail,
            'policy': 'Pre-cleaned dataset splits; train/val overlaps removed; test untouched until final evaluation.',
        }
    else:
        data = ROOT / '评测数据集'
        train_paths = sorted((data / 'train').glob('*.txt'))
        val_paths = sorted((data / 'eval（刷榜数据集）').glob('*_labeled.txt'))
        test_paths = sorted((data / 'test（最终评测集）' / '真实评测集').glob('*_labeled.txt'))
        if len(train_paths) != 2 or len(val_paths) != 2 or len(test_paths) != 2:
            raise RuntimeError('Official dataset files missing')

        val, val_stats = clean(load(val_paths))
        train, train_stats = clean(load(train_paths), {r['text'] for r in val})
        test = None
        audit = {
            'labels': labels,
            'label_names': label_names,
            'train': train_stats,
            'validation': val_stats,
            'train_distribution': dict(Counter(r['label'] for r in train)),
            'sources': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in train_paths + val_paths},
            'policy': 'Same cleaned SMP2020-EWECT splits as TextCNN; train/validation exact normalized overlaps removed from train; test untouched until final evaluation.',
        }
    dump(out / 'data_audit.json', audit)
    print(json.dumps(audit, ensure_ascii=False), flush=True)

    tokenizer, model = load_pretrained(args.model, labels=labels)
    model.to(device)

    collate = make_collate(tokenizer, args.max_len)
    train_dataset = TextDataset(
        train,
        labels=labels,
        virus_weight=args.virus_weight,
        emoji_dropout=args.emoji_dropout,
        head_tail=args.head_tail,
        max_len=args.max_len,
    )
    val_dataset = TextDataset(val, labels=labels, head_tail=args.head_tail, max_len=args.max_len)
    train_loader = DataLoader(train_dataset, batch_size=args.batch_size, shuffle=True, collate_fn=collate, pin_memory=device.type == 'cuda')
    val_loader = DataLoader(val_dataset, batch_size=args.batch_size * 2, shuffle=False, collate_fn=collate, pin_memory=device.type == 'cuda')

    frequencies = np.bincount([labels.index(r['label']) for r in train], minlength=len(labels))
    weights = np.sqrt(frequencies.sum() / np.maximum(frequencies, 1))
    weights = weights / weights.mean()
    criterion = torch.nn.CrossEntropyLoss(
        weight=torch.tensor(weights, dtype=torch.float32, device=device),
        label_smoothing=args.label_smoothing,
        reduction='none',
    )

    no_decay = ('bias', 'LayerNorm.weight', 'LayerNorm.bias')
    grouped_params = [
        {'params': [p for n, p in model.named_parameters() if not any(nd in n for nd in no_decay)], 'weight_decay': 0.01},
        {'params': [p for n, p in model.named_parameters() if any(nd in n for nd in no_decay)], 'weight_decay': 0.0},
    ]
    optimizer = torch.optim.AdamW(grouped_params, lr=args.lr)
    total_steps = len(train_loader) * args.epochs
    scheduler = get_linear_schedule_with_warmup(optimizer, num_warmup_steps=max(1, int(total_steps * 0.1)), num_training_steps=total_steps)
    scaler = torch.amp.GradScaler('cuda', enabled=device.type == 'cuda')

    best = -1.0
    best_epoch = 1
    history = []
    start = time.perf_counter()
    print(f'Training model={args.model} device={device} train={len(train)} validation={len(val)} classes={len(labels)}', flush=True)

    for epoch in range(1, args.epochs + 1):
        model.train()
        total_loss = 0.0
        epoch_start = time.perf_counter()
        for step, (encoded, y, w) in enumerate(train_loader, 1):
            optimizer.zero_grad(set_to_none=True)
            encoded = {k: v.to(device, non_blocking=True) for k, v in encoded.items()}
            y_dev = y.to(device, non_blocking=True)
            w_dev = w.to(device, non_blocking=True)
            with torch.amp.autocast('cuda', dtype=torch.float16, enabled=device.type == 'cuda'):
                logits = model(**encoded).logits
                per_sample_loss = criterion(logits, y_dev)
                loss = (per_sample_loss * w_dev).sum() / w_dev.sum().clamp_min(1e-6)
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()
            scheduler.step()
            total_loss += loss.item() * len(y)
            if step % 200 == 0:
                print(f'epoch={epoch} step={step}/{len(train_loader)} loss={loss.item():.4f}', flush=True)

        metrics, _, _ = evaluate(model, val_loader, device, num_labels=len(labels))
        row = {
            'epoch': epoch,
            'train_loss': total_loss / len(train),
            'validation': metrics,
            'seconds': round(time.perf_counter() - epoch_start, 2),
        }
        history.append(row)
        print(json.dumps(row), flush=True)
        dump(out / 'history.json', history)
        if metrics['macro_f1'] > best:
            best = metrics['macro_f1']
            best_epoch = epoch
            model.save_pretrained(out, safe_serialization=True)
            tokenizer.save_pretrained(out)

    emotion_config = {
        'model_type': 'transformer',
        'display_name': 'MacBERT',
        'base_model': args.model,
        'weights_file': 'model.safetensors',
        'max_len': args.max_len,
        'labels': labels,
        'label_names': label_names,
        'seed': args.seed,
        'clean_weibo': bool(args.cleaned_dir),
        'head_tail': bool(args.head_tail),
        'virus_weight': args.virus_weight,
        'emoji_dropout': args.emoji_dropout,
        'label_smoothing': args.label_smoothing,
        'normalizer': 'Fine-grained Weibo cleaner' if args.cleaned_dir else 'NFKC + URL removal + whitespace collapse',
    }
    dump(out / 'emotion_config.json', emotion_config)

    best_model = AutoModelForSequenceClassification.from_pretrained(str(out), local_files_only=True).to(device)
    if test is None:
        test = load(test_paths)
    test_loader = DataLoader(TextDataset(test, labels=labels, head_tail=args.head_tail, max_len=args.max_len), batch_size=args.batch_size * 2, shuffle=False, collate_fn=collate, pin_memory=device.type == 'cuda')
    test_metrics, ys, preds = evaluate(best_model, test_loader, device, num_labels=len(labels))

    report = {
        'base_model': args.model,
        'labels': labels,
        'best_epoch': best_epoch,
        'validation_macro_f1': best,
        'epochs_run': len(history),
        'training_seconds': round(time.perf_counter() - start, 2),
        'device': str(device),
        'official_test': dict(
            test_metrics,
            count=len(test),
            report=classification_report(ys, preds, labels=list(range(len(labels))), target_names=labels, output_dict=True, zero_division=0),
            confusion_matrix=confusion_matrix(ys, preds, labels=list(range(len(labels)))).tolist(),
        ),
    }
    for prefix in ['usual', 'virus', 'psyqa', 'companion']:
        ids = [i for i, r in enumerate(test) if r.get('domain') == prefix or r['source'].startswith(prefix)]
        if not ids:
            continue
        y = [ys[i] for i in ids]
        p = [preds[i] for i in ids]
        present = sorted(set(y))
        report[prefix + '_test'] = {
            'count': len(ids),
            'accuracy': accuracy_score(y, p),
            'macro_f1': f1_score(y, p, labels=present, average='macro', zero_division=0),
        }

    seen = {r['text'] for r in train + val}
    if args.cleaned_dir:
        dedup_seen = set(seen)
        disjoint = []
        for r in test:
            if r['text'] and r['text'] not in dedup_seen:
                dedup_seen.add(r['text'])
                disjoint.append(r)
    else:
        disjoint, _ = clean([r for r in test if r['text'] not in seen])
    disjoint_loader = DataLoader(TextDataset(disjoint, labels=labels, head_tail=args.head_tail, max_len=args.max_len), batch_size=args.batch_size * 2, shuffle=False, collate_fn=collate, pin_memory=device.type == 'cuda')
    dm, _, _ = evaluate(best_model, disjoint_loader, device, num_labels=len(labels))
    report['deduplicated_disjoint_test'] = dict(dm, count=len(disjoint))
    dump(out / 'metrics.json', report)
    with (out / 'test_predictions.jsonl').open('w', encoding='utf-8') as f:
        for row, y, p in zip(test, ys, preds):
            f.write(json.dumps({'source': row['source'], 'true': labels[y], 'predicted': labels[p]}, ensure_ascii=False) + '\n')
    print('TRAINING_COMPLETE ' + json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
