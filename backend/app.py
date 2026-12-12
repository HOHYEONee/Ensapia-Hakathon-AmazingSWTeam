"""FastAPI entry point. Serves the JSON API and the static frontend from one process.

    python -m uvicorn backend.app:app --port 8000
"""
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from contracts import ContractError

from . import character
from .presets import preset_list
from .results import ResultRecorder
from .preferences import PreferenceSessions, COOKIE, TTL
from .service import AnalysisError, TradeService

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


def create_app(analyzer=None, recorder=None):
    app = FastAPI(title="Livly trade helper", version="1.0.0", docs_url="/api/docs", redoc_url=None)
    service = TradeService(analyzer)
    recorder = recorder or ResultRecorder()
    app.state.service, app.state.recorder = service, recorder
    preferences = PreferenceSessions(service)

    @app.exception_handler(ContractError)
    async def contract_error(_, exc):
        return JSONResponse(status_code=422, content={
            "error": "contract", "detail": str(exc),
            "message": "입력이 공통 계약 v1.1과 맞지 않아요. 입력을 다시 확인해 주세요."})

    @app.exception_handler(AnalysisError)
    async def analysis_error(_, exc):
        return JSONResponse(status_code=502, content={
            "error": "analysis", "detail": str(exc),
            "message": "분석 모듈이 응답하지 못했어요. 결과를 지어내지 않고 여기서 멈췄어요."})

    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": service.mode["kind"]}

    @app.get("/api/meta")
    def meta():
        return {**service.meta(), "personalization_connected": preferences.enabled or recorder.sink is not None,
                "explicit_preference_feedback": preferences.enabled}

    @app.get("/api/items")
    def items():
        return {"items": service.item_list()}

    @app.get("/api/presets")
    def presets():
        return {"presets": preset_list(), "note": "시연용 합성 프로필입니다. 아이템은 실제 데이터셋의 100종입니다."}

    @app.post("/api/analyze")
    def analyze(request: Request, response: Response, trade_request: dict = Body(...)):
        view = service.analyze(trade_request)
        if preferences.enabled:
            sid, personal = preferences.attach(request.cookies.get(COOKIE), view)
            response.set_cookie(COOKIE, sid, max_age=TTL, httponly=True, samesite="strict",
                                secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https")
            view["personalization"] = personal
        return view

    @app.post("/api/preferences")
    def preference_feedback(request: Request, payload: dict = Body(...)):
        try:
            return preferences.feedback(request.cookies.get(COOKIE), payload.get("token"), payload.get("decision"))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/results")
    def results(payload: dict = Body(...)):
        try:
            result, analysis = payload["trade_result"], payload["trade_analysis"]
        except (KeyError, TypeError):
            raise HTTPException(422, "trade_result and trade_analysis are required") from None
        service.validate_result(result, analysis)
        request = payload.get("trade_request")
        if request is not None:
            service.validator.validate("trade_request", request)
            if request["trade_id"] != result["trade_id"]:
                raise ContractError("trade_id: request must refer to the same trade")
        receipt = recorder.record(result, analysis, request)
        return {"trade_result": result, "receipt": receipt,
                "character": character.result_reaction(result["result"], analysis),
                "history": recorder.history(result["trade_id"])}

    @app.get("/")
    def index():
        return FileResponse(FRONTEND / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/", StaticFiles(directory=FRONTEND), name="frontend")
    return app


app = create_app()
