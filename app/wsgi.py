from app.app import App
from app.config import Config


def create_app() -> App:
    config_loader = Config()
    config_loader.load_dotenv()
    config = config_loader.get_config()

    application = App(__name__)
    application.init(config)
    application.run_services()
    return application
