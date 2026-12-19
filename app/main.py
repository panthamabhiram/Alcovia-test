"""FastAPI entrypoint for the Alcovia tool service."""

from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .auth import authenticate_caller
from .schemas import ErrorCode, ToolCallRequest, ToolError, error_response, ok_response
from .store import DataStore
from .tools import TOOL_DEFINITIONS, TOOL_HANDLERS

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
ACTIONS_LOG_PATH = BASE_DIR / "actions_log.jsonl"

ERROR_STATUS_MAP: dict[ErrorCode, int] = {
    "invalid_request": 400,
    "needs_clarification": 400,
    "forbidden": 403,
    "not_found": 404,
}


def create_app(data_dir: Path = DATA_DIR, log_path: Path = ACTIONS_LOG_PATH) -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(title="Alcovia Tool Service", version="1.0.0")
    store = DataStore(data_dir=data_dir, log_path=log_path)
    app.state.store = store

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content=error_response("invalid_request", f"Malformed request body: {exc.errors()}"),
        )

    @app.get("/tools")
    def get_tools() -> list[dict]:
        """Return all available tools with descriptions and argument JSON schemas."""
        return TOOL_DEFINITIONS

    @app.post("/reset")
    def reset_state() -> dict:
        """Restore the original dataset and clear actions_log.jsonl."""
        store.reset()
        return {"ok": True}

    @app.post("/tools/{tool_name}")
    def call_tool(tool_name: str, payload: ToolCallRequest) -> JSONResponse:
        """Execute a named tool on behalf of an authenticated caller."""
        handler = TOOL_HANDLERS.get(tool_name)
        if handler is None:
            return JSONResponse(
                status_code=404,
                content=error_response("not_found", f"Unknown tool '{tool_name}'."),
            )

        try:
            caller_id = authenticate_caller(store, payload.caller_id, payload.role)
            data = handler(store, caller_id, payload.role, payload.args)
            return JSONResponse(status_code=200, content=ok_response(data))
        except ToolError as err:
            status_code = ERROR_STATUS_MAP.get(err.code, 400)
            return JSONResponse(status_code=status_code, content=error_response(err.code, err.message))

    return app


app = create_app()
