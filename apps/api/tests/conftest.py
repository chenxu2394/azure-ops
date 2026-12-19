from app.settings import Settings

# Tests opt into temporary env files instead of reading developer credentials.
Settings.model_config["env_file"] = None
