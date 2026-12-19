DEFAULT_TIMEOUT = 10


def delivery_config(env):
    return {"timeout": int(env.get("WEBHOOK_TIMEOUT", DEFAULT_TIMEOUT))}
