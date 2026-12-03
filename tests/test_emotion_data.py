"""Tests for fine-grained Weibo noise cleaning and transformer input preparation."""
import json
from pathlib import Path
import tempfile
import unittest

from ml.emotion_data import (
    clean_records,
    clean_weibo_text,
    export_cleaned_dataset,
    head_tail_truncate,
    is_low_info_text,
)
from ml.emotion_model import normalize_text, prepare_transformer_text


class EmotionDataCleaningTestCase(unittest.TestCase):
    def test_url_removed_before_repost_split(self):
        cleaned, flags = clean_weibo_text('今天天气真好 https://t.cn/A6xyz123')
        self.assertEqual(cleaned, '今天天气真好')
        self.assertTrue(flags['url_removed'])
        self.assertFalse(flags['repost_trimmed'])

    def test_repost_chain_keeps_author_prefix_and_drops_bare_boilerplate(self):
        cleaned, flags = clean_weibo_text('重启完了，求救。//@叶紫:mark//@张三:哈哈哈')
        self.assertEqual(cleaned, '重启完了,求救。')
        self.assertTrue(flags['repost_trimmed'])

        bare_cleaned, bare_flags = clean_weibo_text('转发微博//@张三:好开心啊')
        self.assertEqual(bare_cleaned, '')
        self.assertTrue(bare_flags['repost_trimmed'])
        self.assertTrue(is_low_info_text(bare_cleaned))

    def test_mention_stripping_keeps_unspaced_chinese_prose(self):
        self.assertEqual(clean_weibo_text('@山东卫视 明天直播')[0], '明天直播')
        self.assertEqual(clean_weibo_text('@张三：太棒了')[0], ':太棒了')
        self.assertEqual(clean_weibo_text('@用户A@用户B 好开心')[0], '好开心')
        self.assertEqual(clean_weibo_text('哈哈 @王五')[0], '哈哈')
        self.assertEqual(
            clean_weibo_text('@新闻大连柳树地区停电了，真烦')[0],
            '@新闻大连柳树地区停电了,真烦',
        )

    def test_hashtag_unwrapped_and_trailing_truncated_stripped(self):
        cleaned, flags = clean_weibo_text('#早睡打卡# 今天十点睡 #晚')
        self.assertEqual(cleaned, '早睡打卡 今天十点睡')
        self.assertTrue(flags['hashtag_unwrapped'])

    def test_emoji_detection_and_optional_stripping(self):
        kept, kept_flags = clean_weibo_text('今天真难过[泪]不想说话[笑cry]', strip_emoji=False)
        stripped, stripped_flags = clean_weibo_text('今天真难过[泪]不想说话[笑cry]', strip_emoji=True)
        self.assertTrue(kept_flags['emoji_detected'])
        self.assertFalse(kept_flags['emoji_stripped'])
        self.assertEqual(kept, '今天真难过[泪]不想说话[笑cry]')
        self.assertTrue(stripped_flags['emoji_detected'])
        self.assertTrue(stripped_flags['emoji_stripped'])
        self.assertEqual(stripped, '今天真难过 不想说话')

    def test_head_tail_truncate(self):
        short_text = '短文本不需要截断'
        self.assertEqual(head_tail_truncate(short_text, max_chars=20), short_text)
        long_text = 'A' * 60 + 'M' * 40 + 'Z' * 60
        truncated = head_tail_truncate(long_text, max_chars=20)
        self.assertEqual(len(truncated), 20)
        self.assertEqual(truncated, 'A' * 10 + 'Z' * 10)

    def test_clean_records_filtering_conflicts_overlap_and_test_preservation(self):
        raw_rows = [
            {'raw_text': '好', 'label': 'happy', 'source': 'usual_train', 'domain': 'usual'},
            {'raw_text': '转发微博//@张三:今天开心', 'label': 'happy', 'source': 'usual_train', 'domain': 'usual'},
            {'raw_text': '这事真无语 https://t.cn/1', 'label': 'angry', 'source': 'usual_train', 'domain': 'usual'},
            {'raw_text': '这事真无语', 'label': 'sad', 'source': 'usual_train', 'domain': 'usual'},
            {'raw_text': '跟验证集重复的一句话', 'label': 'happy', 'source': 'virus_train', 'domain': 'virus'},
            {'raw_text': '今天很开心[笑哈哈]', 'label': 'happy', 'source': 'usual_train', 'domain': 'usual'},
            {'raw_text': '今天很开心[笑哈哈] //@路人:转发', 'label': 'happy', 'source': 'usual_train', 'domain': 'usual'},
        ]
        cleaned, stats = clean_records(
            raw_rows,
            excluded_texts={'跟验证集重复的一句话'},
            min_chars=2,
            drop_low_info=True,
            deduplicate=True,
        )
        self.assertEqual([r['text'] for r in cleaned], ['今天很开心[笑哈哈]'])
        self.assertEqual(cleaned[0]['text_no_emoji'], '今天很开心')
        self.assertTrue(cleaned[0]['has_emoji'])
        self.assertEqual(stats['low_info_dropped'], 2)
        self.assertEqual(stats['conflicting_texts'], 1)
        self.assertEqual(stats['excluded_overlap'], 1)
        self.assertEqual(stats['duplicates_collapsed'], 1)

        preserved, _ = clean_records(raw_rows, drop_low_info=False, deduplicate=False)
        self.assertEqual(len(preserved), len(raw_rows))

    def test_prepare_transformer_text_backward_compatible_by_default(self):
        raw = '今天很难过[泪] https://t.cn/1 //@朋友:加油'
        self.assertEqual(prepare_transformer_text(raw), normalize_text(raw))
        self.assertEqual(prepare_transformer_text(raw, clean_weibo=True), '今天很难过[泪]')

    def test_export_cleaned_dataset_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / 'raw'
            (data_dir / 'train').mkdir(parents=True)
            (data_dir / 'eval（刷榜数据集）').mkdir(parents=True)
            (data_dir / 'test（最终评测集）' / '真实评测集').mkdir(parents=True)

            (data_dir / 'train' / 'usual_train.txt').write_text(
                json.dumps([
                    {'content': '好开心啊 //@路人:是的', 'label': 'happy'},
                    {'content': '验证集重复样本', 'label': 'sad'},
                ], ensure_ascii=False),
                encoding='utf-8',
            )
            (data_dir / 'train' / 'virus_train.txt').write_text(
                json.dumps([{'content': '大家加油[加油]', 'label': 'happy'}], ensure_ascii=False),
                encoding='utf-8',
            )
            (data_dir / 'eval（刷榜数据集）' / 'usual_eval_labeled.txt').write_text(
                json.dumps([{'content': '验证集重复样本', 'label': 'sad'}], ensure_ascii=False),
                encoding='utf-8',
            )
            (data_dir / 'eval（刷榜数据集）' / 'virus_eval_labeled.txt').write_text(
                json.dumps([{'content': '有点担心后续', 'label': 'fear'}], ensure_ascii=False),
                encoding='utf-8',
            )
            (data_dir / 'test（最终评测集）' / '真实评测集' / 'usual_test_labeled.txt').write_text(
                json.dumps([{'content': '转发微博//@甲:测试保留', 'label': 'neutral'}], ensure_ascii=False),
                encoding='utf-8',
            )
            (data_dir / 'test（最终评测集）' / '真实评测集' / 'virus_test_labeled.txt').write_text(
                json.dumps([{'content': '一切安好', 'label': 'happy'}], ensure_ascii=False),
                encoding='utf-8',
            )

            out_dir = root / 'cleaned'
            audit = export_cleaned_dataset(data_dir=data_dir, output_dir=out_dir)
            self.assertEqual(audit['train']['retained'], 2)
            self.assertEqual(audit['train']['excluded_overlap'], 1)
            self.assertEqual(audit['official_test']['retained'], 2)
            self.assertTrue((out_dir / 'cleaning_audit.json').is_file())


class EightClassDatasetBuilderTestCase(unittest.TestCase):
    def test_extract_psyqa_statement_strips_qa_tails_and_focuses_cue(self):
        from ml.build_8class_dataset import EXHAUSTED_STRONG_RE, extract_psyqa_statement

        q = '22岁女生，最近总是失眠焦虑我该怎么办？'
        d = '这段时间每天都很紧张，心里一直静不下来，请问该怎么缓解？'
        stmt = extract_psyqa_statement(q, d)
        self.assertNotIn('怎么办', stmt)
        self.assertNotIn('怎么缓解', stmt)
        self.assertIn('心里一直静不下来', stmt)

        long_desc = '之前一直忙碌于各种考试和实习，' + ('生活节奏很快，' * 20) + '最近彻底精疲力尽，每天都觉得好累。我该怎么办？'
        focused = extract_psyqa_statement('最近累极了怎么办', long_desc, focus_re=EXHAUSTED_STRONG_RE)
        self.assertIn('精疲力尽', focused)
        self.assertLessEqual(len(focused), 160)
        self.assertNotIn('怎么办', focused)

    def test_crisis_filter_and_negation_guard(self):
        from ml.build_8class_dataset import ANXIOUS_STRONG_RE, EXHAUSTED_STRONG_RE, _classify_psyqa_item, has_unnegated_match

        self.assertFalse(has_unnegated_match('虽然工作很多，但从来不会觉得心累', EXHAUSTED_STRONG_RE))
        self.assertFalse(has_unnegated_match('现在已经不焦虑了，状态很好', ANXIOUS_STRONG_RE))
        self.assertTrue(has_unnegated_match('最近压力好大，晚上总是失眠', ANXIOUS_STRONG_RE))

        crisis_item = {'question': '感觉好累想轻生怎么办', 'description': '最近很痛苦不想活了', 'keywords': '抑郁情绪'}
        self.assertIsNone(_classify_psyqa_item(crisis_item))


if __name__ == '__main__':
    unittest.main()
