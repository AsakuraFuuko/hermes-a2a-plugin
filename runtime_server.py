from __future__ import annotations

from . import _STATE, _build_agent_card, build_app as _build_app


def build_agent_card():
    return _build_agent_card()


def build_app():
    return _build_app(llm=_STATE.get("llm"))


def main():
    import uvicorn

    from . import _server_bind

    host, port = _server_bind()
    uvicorn.run(build_app(), host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
