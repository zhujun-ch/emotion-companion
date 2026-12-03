"""Flask application factory for the Emotion Companion backend."""
from functools import partial
import logging
import os
import sqlite3
from threading import Thread
from types import SimpleNamespace

from flask import Flask, abort, g, jsonify, request
import requests
import torch

from backend.config import AppConfig
from backend.security.account_auth import AccountAuth
from backend.security.deployment_access import _detect_local_lan_ips, configure_access
from backend.services.chat_boundary import FIXED_REPLIES, classify_message, review_reply
from backend.services.emotion_reference import EmotionReference
from backend.services.ollama_client import OllamaClient
from backend.services.session_locks import SessionLockManager
from backend.storage.conversation_store import ConflictError, ConversationStore
from backend.storage.request_dedup import fingerprint, request_identity
from ml.emotion_model import EmotionPredictor

logger = logging.getLogger(__name__)


def _int_arg(name, default=None, *, minimum=0, maximum=None):
    raw = request.args.get(name)
    if raw is None or raw == '':
        return default
    try:
        value = int(raw)
    except ValueError:
        abort(400, f'参数 {name} 须为整数')
    if value < minimum or (maximum is not None and value > maximum):
        abort(400, f'参数 {name} 超出允许范围')
    return value


def start_ollama_warmup(config: AppConfig, ollama: OllamaClient, app_logger=None):
    if not config.ollama_warmup:
        return
    log = app_logger or logger

    def _warm():
        try:
            ollama.warmup()
            log.info("Ollama 模型预热完成 (%s)", ollama.model)
        except requests.RequestException as exc:
            log.warning("Ollama 启动预热失败（不影响服务启动）: %s", exc)

    Thread(target=_warm, daemon=True, name="ollama-warmup").start()


def format_startup_banner(config: AppConfig, predictor, host: str, port: int) -> str:
    mode = '三端演示模式' if config.demo_pages_enabled else '仅对话模式'
    lines = [
        '=' * 64,
        f'心屿后端服务已就绪 [{mode}] | 情绪模型: {predictor.model_name}',
        f'  后端健康检查 : http://127.0.0.1:{port}/api/ping',
    ]
    if host == '0.0.0.0':
        lan_ips = []
        extra = [v.strip() for v in os.getenv('APP_EXTRA_TRUSTED_HOSTS', '').split(',') if v.strip()]
        for ip in extra + _detect_local_lan_ips():
            if ip not in lan_ips:
                lan_ips.append(ip)
        if lan_ips:
            lines.append('  局域网接口   : ' + ', '.join(f'http://{ip}:{port}/api/ping' for ip in lan_ips))
    lines.append(f'  用户端网页   : {config.client_url}/')
    if config.demo_pages_enabled:
        lines.extend([
            f'  管理员审核台 : {config.admin_url}  (在 admin/ 目录运行 npx vite --host 127.0.0.1 --port 5174)',
            f'  同界面审核   : 登录管理端后点击「打开树洞审核」  (审核员账号: {config.demo_reviewer_username}，默认仅本机回环访问)',
        ])
    lines.extend([
        f'  提示: 直接浏览器打开 http://127.0.0.1:{port}/ 提示 404 属正常现象（根路径无网页），请使用上述界面地址。',
        '=' * 64,
    ])
    return '\n'.join(lines)


def create_app(
    config: AppConfig | None = None,
    *,
    predictor=None,
    emotion_reference_policy=None,
    conversation_store: ConversationStore | None = None,
    account_auth: AccountAuth | None = None,
    ollama: OllamaClient | None = None,
    classify_fn=None,
    review_fn=None,
    reply_fn=None,
) -> Flask:
    cfg = config or AppConfig.from_env()
    app = Flask(__name__)
    configure_access(app)

    if predictor is None:
        torch.set_num_threads(cfg.emotion_cpu_threads)
        logger.info("正在加载情绪模型 (%s)...", cfg.emotion_model_dir.name)
        predictor = EmotionPredictor(cfg.emotion_model_dir)
        logger.info("情绪模型加载完成 (%s)：%s", predictor.model_name, ", ".join(predictor.config['label_names']))

    reference_policy = emotion_reference_policy or EmotionReference(predictor)
    store = conversation_store or ConversationStore(
        cfg.sqlite_path,
        save_emotion_records=True,
        label_names=predictor.config['label_names'],
    )
    locks = SessionLockManager()
    auth = account_auth or AccountAuth(store.connect)
    ollama_client = ollama or OllamaClient.from_config(cfg)

    services = SimpleNamespace(
        config=cfg,
        predictor=predictor,
        emotion_reference_policy=reference_policy,
        conversation_store=store,
        conversation_locks=locks,
        account_auth=auth,
        ollama=ollama_client,
        classify_message=classify_fn or (lambda text, history: classify_message(text, history, ollama=ollama_client)),
        review_reply=review_fn or (lambda text, history, route, reply: review_reply(text, history, route, reply, ollama=ollama_client)),
        ask_ollama=reply_fn or ollama_client.chat_reply,
    )
    app.extensions['xinyu'] = services
    app.register_blueprint(auth.blueprint())

    if cfg.demo_pages_enabled:
        from backend.api.demo_pages import create_demo_pages
        from backend.services.treehole_moderation import moderate_treehole

        cfg.demo_db_path.parent.mkdir(parents=True, exist_ok=True)
        moderator = partial(moderate_treehole, ollama=ollama_client)
        if not cfg.demo_reviewer_password and not cfg.demo_reviewer_password_hash:
            raise RuntimeError('请配置审核员密码哈希或本地演示口令')
        app.register_blueprint(create_demo_pages(
            cfg.demo_db_path,
            cfg.demo_reviewer_password,
            moderator,
            reviewer_username=cfg.demo_reviewer_username,
            diary_owner=lambda: services.account_auth.current_user()['id'],
            reviewer_password_hash=cfg.demo_reviewer_password_hash,
            classify_diary_mood=lambda text: services.predictor.predict(text),
            diary_model_moods=services.predictor.config['label_names'],
        ))

    @app.before_request
    def require_conversation_account():
        if request.method != 'OPTIONS' and request.endpoint in {
            'sessions', 'session_messages', 'delete_session', 'emotion_feedback', 'emotion_stats', 'chat',
        }:
            g.user_id = services.account_auth.current_user()['id']

    @app.errorhandler(400)
    @app.errorhandler(401)
    @app.errorhandler(409)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(405)
    @app.errorhandler(413)
    @app.errorhandler(429)
    def account_error(error):
        return jsonify(status='error', msg=error.description), error.code

    @app.errorhandler(500)
    def internal_error(_error):
        app.logger.exception("服务内部错误")
        return jsonify(status='error', msg='服务内部错误，请稍后重试'), 500

    @app.errorhandler(sqlite3.Error)
    def storage_error(_error):
        app.logger.exception("会话存储失败")
        return jsonify({"status": "error", "msg": "会话保存失败，请稍后重试"}), 503

    @app.route('/api/ping', methods=['GET'])
    def ping():
        return jsonify({
            "status": "success",
            "msg": "后端服务已启动！",
            "emotion_model": {
                "name": services.predictor.model_name,
                "labels": services.predictor.config["label_names"],
            },
        })

    @app.route('/api/sessions', methods=['GET', 'POST'])
    def sessions():
        data = request.get_json(silent=True) if request.method == 'POST' else request.args
        if not isinstance(data, (dict, type(request.args))):
            return jsonify({"status": "error", "msg": "请提交有效参数"}), 400
        user_id = g.user_id
        if request.method == 'POST':
            request_id = request_identity(data)
            return jsonify({
                "status": "success",
                "session": services.conversation_store.create(user_id, request_id, fingerprint({})),
                "request_id": request_id,
            }), 201
        limit = _int_arg('limit', 50, minimum=1, maximum=100)
        offset = _int_arg('offset', 0, minimum=0)
        items, has_more = services.conversation_store.list_page(user_id, limit=limit, offset=offset)
        return jsonify({
            "status": "success",
            "sessions": items,
            "has_more": has_more,
            "next_offset": offset + len(items) if has_more else None,
        })

    @app.route('/api/sessions/<session_id>/messages', methods=['GET'])
    def session_messages(session_id):
        user_id = g.user_id
        session = services.conversation_store.get(session_id, user_id)
        if not session:
            return jsonify({"status": "error", "msg": "对话不存在"}), 404
        limit = _int_arg('limit', 100, minimum=1, maximum=200)
        before_id = _int_arg('before_id', None, minimum=1)
        messages, has_more, next_before_id = services.conversation_store.messages_page(
            session_id, limit=limit, before_id=before_id,
        )
        if (
            before_id is None
            and messages
            and messages[-1]['role'] == 'assistant'
            and messages[-1]['chat_route'] in ('support', 'mixed')
            and messages[-1].get('feedback') is None
        ):
            last_message = messages[-1]
            texts, count = services.conversation_store.user_evidence(session_id, limit=5, max_id=last_message['id'])
            if texts:
                reference = services.emotion_reference_policy.assess(texts[:-1], texts[-1], count)
                if reference != last_message['emotion_reference']:
                    # Update only if this turn is still the latest message and has no user feedback.
                    if services.conversation_store.update_derived_reference(session_id, last_message['id'], reference):
                        last_message['emotion_reference'] = reference
        return jsonify({
            "status": "success",
            "session": session,
            "messages": messages,
            "has_more": has_more,
            "next_before_id": next_before_id,
        })

    @app.route('/api/sessions/<session_id>', methods=['DELETE'])
    def delete_session(session_id):
        if not services.conversation_store.get(session_id, g.user_id):
            return jsonify({"status": "error", "msg": "对话不存在"}), 404
        with services.conversation_locks.hold(session_id) as acquired:
            if not acquired:
                return jsonify({"status": "error", "msg": "正在回复，请稍后再删除"}), 409
            if not services.conversation_store.delete(session_id, g.user_id):
                return jsonify({"status": "error", "msg": "对话不存在"}), 404
            return jsonify({"status": "success"})

    @app.route('/api/messages/<int:message_id>/feedback', methods=['POST'])
    def emotion_feedback(message_id):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or type(data.get('agreed')) is not bool:
            return jsonify({'status': 'error', 'msg': '反馈参数无效'}), 400
        correction = data.get('correction')
        if correction is not None and correction not in list(services.predictor.config['label_names']) + ['说不准']:
            return jsonify({'status': 'error', 'msg': '请选择有效的情绪参考'}), 400
        if data['agreed'] and correction is not None:
            return jsonify({'status': 'error', 'msg': '确认符合时无需更正标签'}), 400
        try:
            result = services.conversation_store.save_feedback(message_id, g.user_id, data['agreed'], correction)
        except LookupError:
            return jsonify({'status': 'error', 'msg': '未找到可反馈的情绪参考'}), 404
        return jsonify({'status': 'success', 'feedback': result})

    @app.route('/api/emotions/stats', methods=['GET'])
    def emotion_stats():
        days = _int_arg('days', 90, minimum=1, maximum=365)
        limit = _int_arg('limit', 200, minimum=1, maximum=500)
        return jsonify({'status': 'success', **services.conversation_store.emotion_stats(g.user_id, days=days, detail_limit=limit)})

    @app.route('/api/chat', methods=['POST'])
    def chat():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"status": "error", "msg": "请提交 JSON 对象"}), 400
        user_text = data.get('text', '')
        user_id = g.user_id
        if not isinstance(user_text, str) or not user_text.strip():
            return jsonify({"status": "error", "msg": "文本不能为空"}), 400
        user_text = user_text.strip()
        if len(user_text) > 2000:
            return jsonify({"status": "error", "msg": "文本最多 2000 字"}), 400
        session_id = data.get('session_id')
        request_id = request_identity(data)
        content_hash = fingerprint({'session_id': session_id, 'text': user_text})
        if session_id is None and ('request_id' in data or request.headers.get('X-Request-ID')):
            return jsonify(status='error', msg='请先创建对话，再使用请求编号发送消息'), 400
        created_legacy_session = False
        if session_id is not None:
            if not isinstance(session_id, str) or not services.conversation_store.get(session_id, user_id):
                return jsonify({"status": "error", "msg": "对话不存在，请新建对话"}), 404
        else:
            # Compatibility: old clients may omit session_id and still get a single-turn reply.
            session_id = services.conversation_store.create(user_id)['id']
            created_legacy_session = True
        previous = services.conversation_store.replay(user_id, request_id, content_hash)
        if previous is not None:
            return jsonify(previous)
        with services.conversation_locks.hold(session_id) as acquired:
            if not acquired:
                return jsonify({"status": "error", "msg": "这段对话正在回复，请稍后再发"}), 409
            # Read a revision before generation; another worker's committed turn must
            # not be followed by an answer generated from stale context.
            expected_count = len(services.conversation_store.messages(session_id))
            history = services.conversation_store.context(session_id, max_turns=8, char_budget=max(0, 2400 - len(user_text)))
            emotion_label = confidence = emotion_reference = None
            try:
                route, model_text = services.classify_message(user_text, history)
                if route in FIXED_REPLIES:
                    reply = FIXED_REPLIES[route]
                else:
                    emotion_label, confidence = services.predictor.predict(model_text)
                    previous_user_texts, prior_turns = services.conversation_store.user_evidence(session_id)
                    emotion_reference = services.emotion_reference_policy.assess(previous_user_texts, model_text, prior_turns + 1)
                    reply = services.ask_ollama(model_text, emotion_reference['label'], history, bounded=True)
                    if not services.review_reply(user_text, history, route, reply):
                        route = 'fallback'
                        reply = FIXED_REPLIES[route]
                        emotion_label = confidence = emotion_reference = None
            except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
                app.logger.warning("聊天模型调用或边界检查失败: %s", exc)
                if created_legacy_session:
                    services.conversation_store.delete(session_id, user_id)
                return jsonify({"status": "error", "msg": "暂时无法完成回复，请稍后重试"}), 502
            try:
                result = services.conversation_store.save_turn(
                    session_id, user_id, user_text, reply, emotion_label, confidence, emotion_reference, chat_route=route,
                    model_text=model_text if model_text != user_text else None,
                    request_id=request_id, content_hash=content_hash, expected_count=expected_count,
                    response={
                        "status": "success", "session_id": session_id,
                        "context_turns": len(history) // 2, "emotion_label": emotion_label,
                        "confidence": confidence, "emotion_reference": emotion_reference,
                        "reply": reply, "chat_route": route,
                    },
                )
            except ConflictError as exc:
                return jsonify({"status": "error", "msg": str(exc)}), 409
            except (sqlite3.Error, LookupError):
                app.logger.exception("聊天记录写入失败")
                return jsonify({"status": "error", "msg": "聊天记录保存失败，请检查数据库"}), 503
            return jsonify(result)

    return app
