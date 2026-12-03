"""Fine-grained Weibo noise cleaning, audit export, and dataset helpers for emotion training."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from ml.emotion_model import LABELS, normalize_text

ROOT = Path(__file__).resolve().parents[1]

URL_RE = re.compile(r'(?:https?://|www\.)\S+', re.IGNORECASE)
REPOST_SPLIT_RE = re.compile(r'\s*//\s*@')
MENTION_RE = re.compile(r'@[A-Za-z0-9_\-\u4e00-\u9fff]{1,20}(?=[\s:：/@]|$)')
HASHTAG_PAIR_RE = re.compile(r'#([^#]{1,40})#')
TRAILING_HASHTAG_RE = re.compile(r'#[^\s#]{0,12}$')
EMOJI_RE = re.compile(r'\[[^\[\]\s]{1,8}\]')
BOILERPLATE_TEXTS = {'转发微博', '转发', 'repost', 'mark', '转', 'rt'}
MEANINGFUL_CHAR_RE = re.compile(r'[\u4e00-\u9fffA-Za-z0-9]')
STRIP_PUNCT_RE = re.compile(r'[\s\W_]+')


def infer_domain(source: str) -> str:
    """Infer dataset sub-domain from file stem."""
    if source.startswith('virus'):
        return 'virus'
    if source.startswith('usual'):
        return 'usual'
    return 'custom'


def _strip_invisible_chars(text: str) -> tuple[str, bool]:
    kept = []
    removed = False
    for ch in text:
        if unicodedata.category(ch) == 'Cf':
            removed = True
        else:
            kept.append(ch)
    return ''.join(kept), removed


def clean_weibo_text(text: str, *, strip_emoji: bool = False) -> tuple[str, dict]:
    """Apply ordered fine-grained Weibo noise cleaning and return (cleaned_text, rule_flags)."""
    normalized = unicodedata.normalize('NFKC', text)
    s, invisible_removed = _strip_invisible_chars(normalized)

    s, url_count = URL_RE.subn(' ', s)
    url_removed = url_count > 0

    repost_trimmed = False
    parts = REPOST_SPLIT_RE.split(s, maxsplit=1)
    if len(parts) > 1:
        repost_trimmed = True
        leading = parts[0].strip()
        stripped_leading = STRIP_PUNCT_RE.sub('', leading).lower()
        s = '' if (not stripped_leading or stripped_leading in BOILERPLATE_TEXTS) else leading

    s, mention_count = MENTION_RE.subn(' ', s)
    mention_removed = mention_count > 0

    s, pair_count = HASHTAG_PAIR_RE.subn(r' \1 ', s)
    s, trailing_count = TRAILING_HASHTAG_RE.subn('', s)
    hashtag_unwrapped = (pair_count + trailing_count) > 0

    emoji_detected = bool(EMOJI_RE.search(s))
    emoji_stripped = False
    if strip_emoji and emoji_detected:
        s, emoji_count = EMOJI_RE.subn(' ', s)
        emoji_stripped = emoji_count > 0

    cleaned = re.sub(r'\s+', ' ', s).strip()
    flags = {
        'invisible_removed': invisible_removed,
        'url_removed': url_removed,
        'repost_trimmed': repost_trimmed,
        'mention_removed': mention_removed,
        'hashtag_unwrapped': hashtag_unwrapped,
        'emoji_detected': emoji_detected,
        'emoji_stripped': emoji_stripped,
    }
    return cleaned, flags


def head_tail_truncate(text: str, max_chars: int = 128, head_ratio: float = 0.5) -> str:
    """Keep opening context and trailing emotional conclusion when text exceeds max_chars."""
    if len(text) <= max_chars:
        return text
    if max_chars <= 0:
        return ''
    head_len = max(1, int(max_chars * head_ratio))
    if head_len >= max_chars:
        return text[:max_chars]
    tail_len = max_chars - head_len
    return text[:head_len] + text[-tail_len:]


def is_low_info_text(text: str, *, min_chars: int = 2) -> bool:
    """Return True if text is empty, pure boilerplate, or has fewer than min_chars meaningful chars."""
    if not text:
        return True
    stripped = STRIP_PUNCT_RE.sub('', text).lower()
    if stripped in BOILERPLATE_TEXTS:
        return True
    return len(MEANINGFUL_CHAR_RE.findall(text)) < min_chars


def load_raw_records(paths, allowed_labels=LABELS) -> list[dict]:
    """Load raw SMP2020 JSON array files into normalized raw record dicts."""
    allowed = set(allowed_labels)
    rows = []
    for p in paths:
        path = Path(p)
        for row in json.loads(path.read_text(encoding='utf-8-sig')):
            if row.get('label') in allowed and isinstance(row.get('content'), str):
                rows.append({
                    'raw_text': row['content'],
                    'label': row['label'],
                    'source': path.stem,
                    'domain': infer_domain(path.stem),
                })
    return rows


def _collect_sample_change(samples, raw_text, cleaned_text, label, domain, flags, max_samples):
    if len(samples) >= max_samples:
        return
    if cleaned_text == normalize_text(raw_text):
        return
    active_rules = [k for k, v in flags.items() if v and k != 'emoji_stripped']
    if not active_rules:
        return
    samples.append({
        'domain': domain,
        'label': label,
        'rules': active_rules,
        'before': raw_text,
        'after': cleaned_text,
    })


def clean_records(
    raw_rows: list[dict],
    excluded_texts=(),
    *,
    min_chars: int = 2,
    drop_low_info: bool = True,
    deduplicate: bool = True,
    max_samples: int = 15,
) -> tuple[list[dict], dict]:
    """Clean raw records with audit statistics and optional deduplication/filtering."""
    excluded = set(excluded_texts)
    rule_counts = Counter()
    low_info_dropped = 0
    over_128_before = 0
    over_128_after = 0
    kept_candidates = []
    samples = []

    for row in raw_rows:
        raw_text = row['raw_text']
        if len(raw_text) > 128:
            over_128_before += 1
        cleaned, flags = clean_weibo_text(raw_text, strip_emoji=False)
        cleaned_no_emoji, _ = clean_weibo_text(raw_text, strip_emoji=True)

        for key, active in flags.items():
            if active and key != 'emoji_stripped':
                rule_counts[key] += 1

        if drop_low_info:
            if is_low_info_text(cleaned, min_chars=min_chars):
                low_info_dropped += 1
                continue
        else:
            if not cleaned:
                cleaned = normalize_text(raw_text)
            if not cleaned_no_emoji:
                cleaned_no_emoji = cleaned

        if len(cleaned) > 128:
            over_128_after += 1

        record = {
            'text': cleaned,
            'text_no_emoji': cleaned_no_emoji,
            'label': row['label'],
            'source': row['source'],
            'domain': row.get('domain') or infer_domain(row['source']),
            'has_emoji': bool(flags['emoji_detected']),
        }
        kept_candidates.append(record)
        _collect_sample_change(samples, raw_text, cleaned, row['label'], record['domain'], flags, max_samples)

    if deduplicate:
        groups = defaultdict(list)
        for item in kept_candidates:
            groups[item['text']].append(item)
        conflicts = {t for t, items in groups.items() if len({i['label'] for i in items}) > 1}
        overlap = set(groups) & excluded
        result = [
            items[0]
            for t, items in groups.items()
            if t not in conflicts and t not in excluded
        ]
        duplicates_collapsed = sum(
            len(items) - 1
            for t, items in groups.items()
            if t not in conflicts and t not in excluded
        )
        conflicting_texts = len(conflicts)
        excluded_overlap = len(overlap)
    else:
        result = kept_candidates
        duplicates_collapsed = 0
        conflicting_texts = 0
        excluded_overlap = 0

    domain_label_dist = defaultdict(Counter)
    for item in result:
        domain_label_dist[item['domain']][item['label']] += 1

    stats = {
        'raw': len(raw_rows),
        'retained': len(result),
        'low_info_dropped': low_info_dropped,
        'conflicting_texts': conflicting_texts,
        'excluded_overlap': excluded_overlap,
        'duplicates_collapsed': duplicates_collapsed,
        'over_128_chars_before': over_128_before,
        'over_128_chars_after': over_128_after,
        'rule_hits': {
            'invisible_removed': rule_counts['invisible_removed'],
            'url_removed': rule_counts['url_removed'],
            'repost_trimmed': rule_counts['repost_trimmed'],
            'mention_removed': rule_counts['mention_removed'],
            'hashtag_unwrapped': rule_counts['hashtag_unwrapped'],
            'emoji_detected': rule_counts['emoji_detected'],
        },
        'label_distribution': dict(Counter(item['label'] for item in result)),
        'domain_label_distribution': {k: dict(v) for k, v in sorted(domain_label_dist.items())},
        'sample_changes': samples,
    }
    return result, stats


def write_jsonl(path: Path, rows: list[dict]) -> None:
    """Write records to a UTF-8 JSONL file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8') as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')


def load_jsonl(path: Path) -> list[dict]:
    """Load records from a UTF-8 JSONL file."""
    rows = []
    with Path(path).open('r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def export_cleaned_dataset(
    data_dir: Path = ROOT / '评测数据集',
    output_dir: Path = ROOT / 'artifacts/cleaned_dataset',
    min_chars: int = 2,
) -> dict:
    """Clean official SMP2020-EWECT splits and export JSONL + audit report without touching raw files."""
    data_dir = Path(data_dir)
    output_dir = Path(output_dir)
    train_paths = sorted((data_dir / 'train').glob('*.txt'))
    val_paths = sorted((data_dir / 'eval（刷榜数据集）').glob('*_labeled.txt'))
    test_paths = sorted((data_dir / 'test（最终评测集）' / '真实评测集').glob('*_labeled.txt'))
    if len(train_paths) != 2 or len(val_paths) != 2 or len(test_paths) != 2:
        raise RuntimeError('Official dataset files missing')

    raw_val = load_raw_records(val_paths)
    raw_train = load_raw_records(train_paths)
    raw_test = load_raw_records(test_paths)

    val, val_stats = clean_records(raw_val, min_chars=min_chars, drop_low_info=True, deduplicate=True)
    train, train_stats = clean_records(
        raw_train,
        excluded_texts={r['text'] for r in val},
        min_chars=min_chars,
        drop_low_info=True,
        deduplicate=True,
    )
    official_test, test_stats = clean_records(
        raw_test,
        min_chars=min_chars,
        drop_low_info=False,
        deduplicate=False,
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(output_dir / 'train.jsonl', train)
    write_jsonl(output_dir / 'validation.jsonl', val)
    write_jsonl(output_dir / 'official_test.jsonl', official_test)

    sources = {}
    for p in train_paths + val_paths + test_paths:
        try:
            key = str(p.relative_to(ROOT))
        except ValueError:
            key = str(p)
        sources[key] = hashlib.sha256(p.read_bytes()).hexdigest()

    audit = {
        'policy': (
            'Ordered fine-grained Weibo noise cleaning (NFKC + Cf removal -> URL removal -> '
            '//@ repost trim -> boundary-safe @mention removal -> #hashtag# unwrap -> [emoji] dual view -> '
            'boilerplate/min-char filtering on train/val; official_test preserves all rows in original order).'
        ),
        'min_chars': min_chars,
        'sources': sources,
        'train': train_stats,
        'validation': val_stats,
        'official_test': test_stats,
    }
    (output_dir / 'cleaning_audit.json').write_text(
        json.dumps(audit, ensure_ascii=False, indent=2),
        encoding='utf-8',
    )
    return audit


def main():
    parser = argparse.ArgumentParser(description='Clean SMP2020-EWECT dataset and export audit report.')
    parser.add_argument('--data-dir', default='评测数据集')
    parser.add_argument('--output', default='artifacts/cleaned_dataset')
    parser.add_argument('--min-chars', type=int, default=2)
    args = parser.parse_args()
    if args.min_chars < 1:
        parser.error('--min-chars must be >= 1')

    data_dir = Path(args.data_dir)
    if not data_dir.is_absolute():
        data_dir = ROOT / data_dir
    output_dir = Path(args.output)
    if not output_dir.is_absolute():
        output_dir = ROOT / output_dir

    audit = export_cleaned_dataset(data_dir=data_dir, output_dir=output_dir, min_chars=args.min_chars)
    summary = {
        split: {
            'raw': audit[split]['raw'],
            'retained': audit[split]['retained'],
            'low_info_dropped': audit[split]['low_info_dropped'],
            'rule_hits': audit[split]['rule_hits'],
        }
        for split in ('train', 'validation', 'official_test')
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()
