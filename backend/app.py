"""
Comic Generator Flask Application
Main entry point - registers all Blueprints
"""
import logging
import os
from flask import Flask

# Configure logging
logging.basicConfig(
    level=logging.WARNING if os.environ.get('COMIC_STORE') == '1' else
          logging.INFO if os.environ.get('APP_MODE') == 'cloud' else logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler()  # Output to console
    ]
)


def create_app(cloud_settings=None, object_store=None):
    app = Flask(__name__, static_folder=None)
    cloud_mode = cloud_settings is not None or os.environ.get('APP_MODE') == 'cloud'
    if cloud_mode:
        from cloud.web import install
        install(app, cloud_settings, object_store)
        for name in ('comic_generator', 'services', 'httpx', 'httpcore', 'authlib', 'google'):
            logging.getLogger(name).setLevel(logging.WARNING)
        from cloud.logging import PrivateLogFilter
        for handler in logging.getLogger().handlers:
            if not any(isinstance(item, PrivateLogFilter) for item in handler.filters):
                handler.addFilter(PrivateLogFilter())
    else:
        from flask_cors import CORS
        CORS(app)
    from store_consent import install_store_consent
    install_store_consent(app)

    @app.get('/static/images/<filename>')
    def generated_image(filename):
        if cloud_mode:
            from cloud.web import private_image
            return private_image(app, filename=filename)
        from flask import abort, send_file
        from runtime_paths import generated_image_path
        try:
            path = generated_image_path('/static/images/' + filename)
        except ValueError:
            abort(404)
        if not path.is_file():
            abort(404)
        return send_file(path)

    from controllers import comic_bp, image_bp, social_bp, prompt_bp, session_bp, comicbrain_bp
    from controllers.console_controller import console_bp
    for blueprint in (comic_bp, image_bp, social_bp, prompt_bp, session_bp, comicbrain_bp, console_bp):
        app.register_blueprint(blueprint)
    return app


app = create_app()


if __name__ == '__main__':
    if os.environ.get('APP_MODE') == 'cloud':
        raise SystemExit('Use gunicorn --config gunicorn.conf.py wsgi:app for cloud hosting')
    from runtime_paths import pin_workspace
    pin_workspace()
    import os
    port = int(os.environ.get('PORT', 5003))
    host = os.environ.get('HOST', '127.0.0.1')
    debug = os.environ.get('FLASK_DEBUG', '').lower() in {'1', 'true', 'yes', 'on'}
    app.run(host=host, port=port, debug=debug)
