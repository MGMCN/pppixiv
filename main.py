from app.app import App
from app.config import Config


def main() -> None:
    config_loader = Config()
    config_loader.load_dotenv()
    config = config_loader.get_config()

    app = App(__name__)
    app.init(config)

    app.logger.info("=====================================================================================")
    success, msg = app.run_services()
    if success:
        app.logger.info("Pixiv token authentication complete.")
    else:
        app.logger.warning("%s", msg)
        app.logger.warning("Open http://127.0.0.1:%s/dashboard to configure PIXIV_REFRESH_TOKEN.", config["port"])
    app.logger.info("=====================================================================================")
    app.run(host="0.0.0.0", port=int(config["port"]), threaded=True)


if __name__ == "__main__":
    main()
