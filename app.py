"""Development entrypoint for the Emotion Companion backend."""
import logging
import os

from backend.app import create_app, format_startup_banner, start_ollama_warmup
from backend.config import AppConfig
from backend.services.ollama_client import OllamaClient


def ask_ollama(user_text, emotion_label, history=None, *, bounded=False):
    """Convenience helper for standalone evaluation scripts."""
    return OllamaClient().chat_reply(user_text, emotion_label, history, bounded=bounded)


def main():
    logging.basicConfig(level=logging.INFO, format='[%(asctime)s] %(levelname)s in %(name)s: %(message)s')
    if os.getenv('APP_ENV') == 'production':
        raise RuntimeError('生产环境请运行 serve_production.py')
    config = AppConfig.from_env()
    application = create_app(config)
    services = application.extensions['xinyu']
    start_ollama_warmup(config, services.ollama, application.logger)
    print(format_startup_banner(config, services.predictor, config.host, config.port), flush=True)
    application.run(host=config.host, port=config.port, debug=False)


if __name__ == '__main__':
    main()
