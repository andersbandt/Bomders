from app.integrations.digikey.auth import DKAuth
from app.integrations.digikey.client import DKClient


def get_dk_auth() -> DKAuth:
    from app.config import INSTANCE_DIR
    import json

    config_path = INSTANCE_DIR / "dk_config.json"
    if not config_path.exists():
        raise RuntimeError(
            f"Digi-Key credentials not found. Create {config_path} with "
            '{"client_id": "...", "client_secret": "...", "sandbox": true}'
        )
    cfg = json.loads(config_path.read_text())
    return DKAuth(
        client_id=cfg["client_id"],
        client_secret=cfg["client_secret"],
        sandbox=cfg.get("sandbox", True),
        tokens_path=INSTANCE_DIR / "dk_tokens.json",
        account_id=cfg.get("account_id"),
    )


def get_dk_client() -> DKClient:
    return DKClient(get_dk_auth())
