import os

from app import main


@main.api.post("/__test/active")
async def establish_synthetic_connection():
    if not main.connected_socket_sessions:
        main.connected_socket_sessions["synthetic-socket"] = {"scope": "public"}
        main.metrics.observe_socket("accepted", 1)
    return {"pid": os.getpid()}


@main.api.get("/__test/process")
async def serving_process():
    return {"pid": os.getpid()}


app = main.app
