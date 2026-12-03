"""Run behind the HTTPS reverse proxy; never expose this port publicly."""
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from waitress import serve

load_dotenv(Path(__file__).with_name('.env'))
if os.getenv('APP_ENV') != 'production':
    raise RuntimeError('请先设置 APP_ENV=production 并填写生产访问控制配置')

from backend.app import create_app, start_ollama_warmup
from backend.config import AppConfig


def main():
    logging.basicConfig(level=logging.INFO, format='[%(asctime)s] %(levelname)s in %(name)s: %(message)s')
    config = AppConfig.from_env(load_env=False)
    application = create_app(config)
    services = application.extensions['xinyu']
    start_ollama_warmup(config, services.ollama, application.logger)
    serve(
        application,
        host='127.0.0.1',
        port=config.port,
        threads=8,
        max_request_body_size=32 * 1024,
        clear_untrusted_proxy_headers=True,
    )


if __name__ == '__main__':
    main()
