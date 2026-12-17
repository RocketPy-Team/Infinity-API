from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from uvicorn.workers import UvicornWorker

from src.telemetry import configure_telemetry


def post_fork(server, worker):  # pylint: disable=unused-argument
    configure_telemetry(force=True)
    from src.api import (  # pylint: disable=import-outside-toplevel
        app as fastapi_server,
    )

    FastAPIInstrumentor.instrument_app(fastapi_server)


class UvloopUvicornWorker(UvicornWorker):
    CONFIG_KWARGS = {"loop": "uvloop"}
