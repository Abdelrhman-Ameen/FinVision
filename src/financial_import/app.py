from dataclasses import asdict
import json
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .readers import ImportProblem, MAX_UPLOAD, preview_sheet
from .statements import FIELDS, ReviewedStatement, prepare_statement
from .preparation import analyze_workbook, confirm_workbook as confirm_dataframe


WEB = Path(__file__).with_name("web")
app = FastAPI(title="Financial statement import")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
app.mount("/financial-import-assets", StaticFiles(directory=WEB), name="financial-import-assets")


@app.middleware("http")
async def avoid_caching_private_responses(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method == "POST" and origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        return PlainTextResponse("Open the local import page.", status_code=403)
    response = await call_next(request)
    if request.url.path.startswith("/api/financial-statements/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def upload_page():
    return FileResponse(WEB / "index.html")


@app.get("/api/financial-statements/fields")
def supported_fields():
    return {name: asdict(field) for name, field in FIELDS.items()}


@app.get("/api/financial-statements/template.csv")
def download_template():
    return PlainTextResponse(
        "\ufeffitem,amount\r\n" + "".join(f"{name},\r\n" for name in FIELDS),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="financial-statements-template.csv"'},
    )


async def read_limited(request: Request, maximum: int) -> bytes:
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > maximum:
            raise HTTPException(413, "The file or request data exceeds the allowed size.")
        payload.extend(chunk)
    return bytes(payload)


@app.post("/api/financial-statements/preview")
async def preview(request: Request, format: Literal["csv", "xlsx"], separator: Literal["comma", "semicolon", "tab"] | None = None):
    payload = await read_limited(request, MAX_UPLOAD)
    delimiter = {"comma": ",", "semicolon": ";", "tab": "\t"}.get(separator)
    try:
        return await run_in_threadpool(preview_sheet, payload, format, delimiter)
    except ImportProblem as exc:
        raise HTTPException(422, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, "The file contains unreadable data. Save a new copy and try again.") from exc


@app.post("/api/financial-statements/prepare")
async def prepare_workbook(
    request: Request,
    format: Literal["csv", "xlsx"],
    filename: str = "financial_statements.xlsx",
    separator: Literal["comma", "semicolon", "tab"] | None = None,
):
    payload = await read_limited(request, MAX_UPLOAD)
    delimiter = {"comma": ",", "semicolon": ";", "tab": "\t"}.get(separator)
    try:
        preview = await run_in_threadpool(preview_sheet, payload, format, delimiter)
        return await run_in_threadpool(analyze_workbook, preview["sheets"], Path(filename).name)
    except (ImportProblem, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/financial-statements/confirm-workbook")
async def confirm_prepared_workbook(request: Request):
    payload = await read_limited(request, 8 * 1024 * 1024)
    try:
        review = json.loads(payload)
        return await run_in_threadpool(confirm_dataframe, review)
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "Review data is not valid JSON. Analyze the file again.") from exc
    except (AttributeError, TypeError, KeyError, IndexError, ArithmeticError) as exc:
        raise HTTPException(422, "Review data is incomplete or invalid. Analyze the file again.") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/financial-statements/confirm")
async def confirm(request: Request):
    payload = await read_limited(request, 16 * 1024)
    try:
        review = ReviewedStatement.model_validate_json(payload)
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_context=False, include_url=False)[0]
        message = first["msg"].removeprefix("Value error, ")
        if message.isascii():
            message = "Check the period, currency, amounts, and unit for each statement."
        raise HTTPException(422, message) from exc
    return prepare_statement(review)
